from pathlib import Path
import json
import threading

import numpy as np
import rasterio
from rasterio.windows import Window, subdivide, intersection, WindowError


def zorder(w):
    if w.width == 1 and w.height == 1:
        yield w
        return

    side = max(1, 1 << (int(max(w.width, w.height)).bit_length() - 2))
    split = subdivide(w, side, side)

    for x in split:
        yield from zorder(x)


def pad_window(window, padding) -> Window:
    return Window(
        col_off=window.col_off - padding,
        row_off=window.row_off - padding,
        width=window.width + 2 * padding,
        height=window.height + 2 * padding,
    )


def unpad_window(window, padding) -> Window:
    return pad_window(window, -1 * padding)


def half_window(w: Window) -> Window:
    return Window(
        col_off=w.col_off // 2,
        row_off=w.row_off // 2,
        width=w.width // 2,
        height=w.height // 2,
    )


def crop_window_and_pixels(
    window: Window,
    pixels: np.ndarray,
    whole: Window,
) -> tuple[Window, np.ndarray]:
    overlap = intersection(window, whole)

    col_start = int(overlap.col_off - window.col_off)
    row_start = int(overlap.row_off - window.row_off)
    col_stop = col_start + int(overlap.width)
    row_stop = row_start + int(overlap.height)

    cropped = pixels[..., row_start:row_stop, col_start:col_stop]
    return overlap, cropped


class C2OLI:
    """Wrap a Collection 2 L1 OLI/OLI2 bundle (folder of images and metadata):
    https://www.usgs.gov/landsat-missions/landsat-collection-2-level-1-data .
    Because the format is very standardized, we make a lot of strong assumptions
    that files will be where they’re supposed to be, etc.

    All reads are in float32 physical numbers, clipped to be positive
    (at least),
    except NaNs

    In order to be thread-safe, this class does not keep anything open.

    TODO: rename to Bundle?
    """

    def __init__(self, bundle_path: str) -> None:
        bundle = Path(bundle_path)

        if not bundle.exists():
            raise FileNotFoundError(f"{bundle} is missing")
        self.base: Path = bundle
        self.json: Path = bundle / Path(bundle.stem + "_MTL.json")
        if not self.json.exists():
            raise FileNotFoundError(f"{self.json} is missing")
        self.metadata = json.load(open(self.json, "r"))["LANDSAT_METADATA_FILE"]

        self._version_checks()

        self.pan_bounds = Window(
            col_off=0,
            width=int(self.metadata["PROJECTION_ATTRIBUTES"]["PANCHROMATIC_SAMPLES"]),
            row_off=0,
            height=int(self.metadata["PROJECTION_ATTRIBUTES"]["PANCHROMATIC_LINES"]),
        )

        self.mul_bounds = Window(
            col_off=0,
            width=int(self.metadata["PROJECTION_ATTRIBUTES"]["REFLECTIVE_SAMPLES"]),
            row_off=0,
            height=int(self.metadata["PROJECTION_ATTRIBUTES"]["REFLECTIVE_LINES"]),
        )

        with rasterio.open(self.tiff_of_band(8), "r") as src:
            self.pan_profile = src.profile.copy()
        with rasterio.open(self.tiff_of_band(1), "r") as src:
            self.mul_profile = src.profile.copy()

    def _version_checks(self) -> None:
        collection_number = self.metadata["PRODUCT_CONTENTS"]["COLLECTION_NUMBER"]
        if not collection_number == "02":
            raise ValueError(
                f"Expected collection number 02 but found {collection_number}"
            )

        processing_level = self.metadata["PRODUCT_CONTENTS"]["PROCESSING_LEVEL"]
        if not processing_level.startswith("L1"):
            raise ValueError(
                f"Expected processing level L1 but found {processing_level}"
            )

    def tiff_of_band(self, band: int) -> Path:
        return self.base / Path(
            self.metadata["PRODUCT_CONTENTS"][f"FILE_NAME_BAND_{band}"]
        )

    def dn_to_pn(self, pixels: np.ndarray, band: int) -> np.ndarray:
        nulls = pixels == 0
        mul_scale = float(
            self.metadata["LEVEL1_RADIOMETRIC_RESCALING"][f"RADIANCE_MULT_BAND_{band}"]
        )
        add_scale = float(
            self.metadata["LEVEL1_RADIOMETRIC_RESCALING"][f"RADIANCE_ADD_BAND_{band}"]
        )
        pn = (pixels.astype(np.float32) * mul_scale) + add_scale
        pn[nulls] = np.nan
        return pn

    def read(self, band: int, window: Window) -> np.ndarray:
        tiff = self.tiff_of_band(band)
        with rasterio.open(tiff, "r") as src:
            dn = src.read(1, window=window, boundless=True, fill_value=0)
        return self.dn_to_pn(dn, band)

    def windows(self, side: int) -> Tuple[Window, ...]:
        # To get blocks in reading order, this could be simply:
        # return subdivide(self.pan_bounds, side, side)
        # But I happen to
        blockwise = zorder(
            Window(
                col_off=0,
                height=self.pan_bounds.height // side + 1,
                row_off=0,
                width=self.pan_bounds.width // side + 1,
            )
        )

        return (
            Window(
                col_off=b.col_off * side,
                height=side,
                row_off=b.row_off * side,
                width=side,
            )
            for b in blockwise
        )
