import concurrent.futures
import threading
import warnings
import os
from pathlib import Path

import click
import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning
from rasterio.windows import intersection, transform
from tqdm import tqdm

from sandal.bundle import (
    C2OLI,
    crop_window_and_pixels,
    half_window,
    pad_window,
)
from sandal.color import ColorConverter
from sandal.pansharpening import mhp_fuse

# process_cpu_count() only arrived in 3.13, and either function can return
# None, so we have to double-backstop here.
available_cpu_count = getattr(os, "process_cpu_count", os.cpu_count)()
if available_cpu_count is None:
    available_cpu_count = 3


@click.command()
@click.argument(
    "bundle_path",
    nargs=1,
    required=True,
    help=(
        "Path to a Collection 2, L1B Landsat 8/9 bundle. "
        "This is a directory with a long name starting LC0, for example "
        "LC08_L1TP_122064_20260914_20260924_02_T1."
    ),
)
@click.argument("dst_path", nargs=1, required=True, help="Destination TIFF path.")
@click.option(
    "-o",
    "--overwrite",
    is_flag=True,
    default=False,
    help="Allow overwriting an existing TIFF (default: don’t)",
)
@click.option(
    "-m",
    "--ccm",
    type=click.Choice(["lincup", "nominal"]),
    default="lincup",
    help=(
        "Camera color matrix (band-to-color conversion formula). "
        "Lincup (default): 4-band formula developed for sandal. "
        "Nominal: normal 3-band method, where red channel = red band, etc."
    ),
)
@click.option(
    "-s",
    "--colorspace",
    type=click.Choice(["sRGB", "DP3", "XYZ"]),
    default="sRGB",
    help=(
        "Output color space. sRGB (default, most compatible): normal screen color. "
        "DP3 (higher quality if supported): Display P3 wide-gamut color. "
        "XYZ (not for direct display): CIE XYZ[1][D65] in float32."
    ),
)
@click.option(
    "-c",
    "--curve",
    nargs=2,
    type=float,
    default=(3.0, 1.5),
    help=(
        "Two gamut clipping/grading parameters. Loosely, parameters are brightness and contrast. "
        "Default: 3, 1.5. Try 3.5, 1.25 for taiga and 2, 2 for deserts. "
        "Only affects sRGB and DP3 output."
    ),
)
@click.option(
    "-b",
    "--blocksize",
    type=click.INT,
    default=768,
    help=(
        "Size of image blocks to process. Default: 768. Depending on your hardware, "
        "the range that could realistically be optimal is perhaps 256..2048."
        "(This is output size; physical read size adds padding.)"
    ),
)
@click.option(
    "-p",
    "--padding",
    type=click.INT,
    default=4,
    help=(
        "Block aprons (in pixels), to stay inside reprojection edge effects. "
        "Default: 4. No need to adjust unless you’ve changed the reprojection code."
    ),
)
@click.option(
    "-w",
    "--workers",
    type=click.INT,
    default=max(3, available_cpu_count - 1),
    help=(
        "Number of concurrent workers. Since we do a mix of compute and i/o, it’s "
        "hard to guess the optimum. Based on this machine’s available CPU count "
        "(checked at runtime), here we default to "
        f"{max(3, available_cpu_count - 1)}. "
    ),
)
@click.option(
    "-r",
    "--reprojection-threads",
    type=click.INT,
    default=1,
    help=(
        "Threads to tell GDAL to use for each reprojection. We default to 1, "
        "favoring concurrency at the block level, but some i/o setups may "
        "benefit from fewer workers with a higher number here."
    ),
)
@click.option("-q", "--quiet", is_flag=True, help="Hide the progress bar.")
def cli(
    bundle_path,
    dst_path,
    overwrite,
    ccm,
    colorspace,
    curve,
    blocksize,
    padding,
    workers,
    reprojection_threads,
    quiet,
):
    bundle = C2OLI(bundle_path)
    profile = bundle.pan_profile
    profile.update(
        {
            "count": 3,
            "photometric": "RGB",
            "tiled": True,
            "compress": "zstd",
            "predictor": 2,
            "interleave": "pixel",
        }
    )

    color = ColorConverter()

    if colorspace == "DP3":
        profile.update({"SOURCE_ICC_PROFILE": color.p3_icc_profile_base64})
    elif colorspace == "XYZ":
        # I’ve seen arguments that XYZ should be stored as photometric=RGB with a
        # profile, but I think simpler is better for us.
        profile.update({"photometric": None, "dtype": np.float32, "nodata": np.nan})

    dst_path = Path(dst_path)
    if not dst_path.parent.exists():
        raise FileNotFoundError(f"Can’t see {dst_path.parent}")
    if (not overwrite) and dst_path.exists():
        raise FileExistsError(f"Will not replace {dst_path}!")

    with rasterio.open(dst_path, "w", **profile) as dst:
        # We give each input bands its own read lock.
        read_locks = {n: threading.Lock() for n in (1, 2, 3, 4, 8)}
        write_lock = threading.Lock()

        def work(window, reprojection_threads):
            """Everything that happens per-block."""

            # We play pretty fast and loose with windows because we know the bundle
            # format guarantees us some stuff about size ratios and so on. If you
            # adapt this to some other delivery format, you might want to calculate
            # the mul window spatially instead of pixel-wise, for example.
            padded_window = pad_window(window, padding)
            mul_padded_window = half_window(padded_window)

            mul_stack = np.empty((4, mul_padded_window.height, mul_padded_window.width))
            # We wastefully read band 1 even if we’re doing nominal color.
            for idx, band in enumerate((1, 2, 3, 4)):
                with read_locks[band]:
                    px = bundle.read(band, mul_padded_window)
                mul_stack[idx] = px

            with read_locks[8]:
                pan = bundle.read(8, padded_window)

            if np.sum(np.isfinite(mul_stack)) < 1:
                # We have only NaNs: we can skip this block. Because the destination
                # is implicitly prefilled with the nodata value (0), we don’t have to
                # write anything; we can go straight home. We only report out the size
                # of the block to keep the progress bar accurate.
                virtual_window = intersection(bundle.pan_bounds, window)
                return virtual_window.width * virtual_window.height

            if ccm == "lincup":
                xyz = color.oli_to_xyz(mul_stack)
                oklab = color.xyz_to_oklab(xyz)
            elif ccm == "nominal":
                # /550 is an arbitrary scaling from spectral radiance values to roughly
                # the expected brightness range.
                xyz = color.srgb_to_xyz(
                    color._unlinearize_lsrgb(mul_stack[[-1, -2, -3]] / 550.0)
                )
                oklab = color.xyz_to_oklab(xyz)

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=NotGeoreferencedWarning)
                pan_xf = transform(padded_window, bundle.pan_profile["transform"])
                mul_xf = transform(mul_padded_window, bundle.mul_profile["transform"])

            fused = mhp_fuse(
                pan,
                pan_xf,
                oklab,
                mul_xf,
                bundle.pan_profile["crs"],
                n_threads=reprojection_threads,
            )
            fused = fused[..., padding:-padding, padding:-padding]
            window, fused = crop_window_and_pixels(window, fused, bundle.pan_bounds)

            if colorspace == "XYZ":
                inner_block = color.oklab_to_xyz(fused)
            elif colorspace == "sRGB":
                inner_block = color.oklab_to_srgb(fused)
            elif colorspace == "DP3":
                inner_block = color.xyz_to_dp3(color.oklab_to_xyz(fused))

            if colorspace in ("sRGB", "DP3"):
                inner_block = np.nan_to_num(inner_block).clip(1e-6, None)
                inner_block = np.tanh(curve[0] * (inner_block ** curve[1]))
                inner_block = np.nan_to_num(inner_block)
                inner_block = (inner_block * 65_535).clip(0, 65_535).astype(np.uint16)

            with write_lock:
                dst.write(inner_block, window=window)

            return inner_block.shape[-1] * inner_block.shape[-2]

        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as tpe:
                futures = [
                    tpe.submit(work, w, reprojection_threads)
                    for w in bundle.windows(768)
                ]

                with tqdm(
                    total=bundle.pan_bounds.width * bundle.pan_bounds.height,
                    unit=" px",
                    unit_scale=True,
                    leave=True,
                    disable=quiet,
                ) as prog:
                    for future in concurrent.futures.as_completed(futures):
                        if (problem := future.exception(timeout=0)) is not None:
                            # Uh-oh! Wrap it up pronto.
                            for f in futures:
                                if not f.done():
                                    f.cancel()
                            tpe.shutdown(wait=False, cancel_futures=True)
                            raise problem

                        block_pixel_count = future.result()
                        prog.update(block_pixel_count)
        except (KeyboardInterrupt, Exception):
            for f in futures:
                if not f.done():
                    f.cancel()
            tpe.shutdown(wait=False, cancel_futures=True)
            raise


if __name__ == "__main__":
    cli()
