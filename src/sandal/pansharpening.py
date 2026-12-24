import warnings

import numpy as np
from rasterio.errors import NotGeoreferencedWarning
from rasterio.warp import Resampling, reproject


def mhp_fuse(pan, pan_xf, mul, mul_xf, crs, n_threads):
    """Pansharpen with multiplicative high-passing.

    pan is pan band radiance; mul is oklab color (C, H, W).

    The method is a form of classic high-pass filtering. We start by downsampling the
    pan band to the resolution of the multispectral image. Then we upsample all our
    data back to panchromatic resolution. Now the round-tripped pan band is
    essentially a low-pass, and so we get the high-pass by subtracting it from the
    original. We paste this high-pass multiplicatively onto the L band of the
    upsampled color image.

    This is meant as a clear, unfacy, generally reliable approach.

    Notes:
    1. We clip at various places in this process, so we are _not_ safe for negative
       radiances. Use something else to try to see night lights!
    2. We assume the bands share a CRS.
    3. You might well ask: why are we using GDAL here at all, instead of more manual
       resampling? Mainly because it handles the grid offset for us. The pan band and
       the multispectral bands share pixel _centers_, not _corners_, and dealing with
       this by hand would mean a lot of fiddly indexing, ASCII art diagrams, etc.
    """
    downsampled_pan = np.empty((mul.shape[-2], mul.shape[-1]))

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=NotGeoreferencedWarning)
        reproject(
            pan,
            destination=downsampled_pan,
            src_transform=pan_xf,
            src_crs=crs,
            dst_transform=mul_xf,
            dst_crs=crs,
            resampling=Resampling.average,
            num_threads=n_threads,
        )

    small_images = np.concatenate([downsampled_pan[np.newaxis, :, :], mul])

    # This will hold our upsampled images.
    blurry = np.empty((mul.shape[0] + 1, pan.shape[-2], pan.shape[-1]))

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=NotGeoreferencedWarning)
        reproject(
            small_images,
            src_transform=mul_xf,
            src_crs=crs,
            destination=blurry,
            dst_transform=pan_xf,
            dst_crs=crs,
            resampling=Resampling.cubic,
            num_threads=n_threads,
        )

    # We’ll be dividing by this, so we have to guarantee it’s nonzero.
    blurry_pan = blurry[0].clip(1e-6, None)
    # This is the high-pass.
    pan_detail = (pan / blurry_pan).clip(1e-6, 1e6)

    multispectral = blurry[1:]
    # Paste in the detail, in cube-root space because oklab L is scaled that way
    # (analogous to taking the gamma off sRGB to work on it linearly).
    multispectral[0] = ((multispectral[0] ** 3) * pan_detail) ** (1 / 3)
    return multispectral
