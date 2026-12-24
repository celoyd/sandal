from typing import Annotated, Literal, Any, Tuple

import numpy as np
from numpy.linalg import inv
import numpy.typing as npt
from einops import einsum

"""
Implementation notes:

- We assume D65, XYZ100, and unit-range sRGB whenever it’s in question.
- We are not particularly careful about numerical precision.
- We do not heavily optimize.
- All inputs and outputs are float32.
- Excessive type annotation is authorized FOR THIS FILE ONLY. Leakage
  will be dealt with harshly; all legal options will be considered.


     PhysicalNumbers
           |
           v
Oklab <-> XYZ <-> sRGB

Todo:
- clipping and gamut mapping
"""

PhysicalNumbers = Annotated[npt.NDArray[np.float32], Tuple[Literal[4], Any, Any]]
XYZ = Annotated[npt.NDArray[np.float32], Tuple[Literal[3], Any, Any]]
sRGB = Annotated[npt.NDArray[np.float32], Tuple[Literal[3], Any, Any]]
DisplayP3 = Annotated[npt.NDArray[np.float32], Tuple[Literal[3], Any, Any]]
Oklab = Annotated[npt.NDArray[np.float32], Tuple[Literal[3], Any, Any]]


class ColorConverter:
    def __init__(self) -> None:
        # See docs for how this matrix in particular is derived.
        self.oli_to_xyz_tx = (
            np.array(
                [
                    [+0.31, -0.05, +1.27],
                    [-0.06, +0.33, +0.50],
                    [+0.82, +1.18, +0.00],
                    [+0.60, +0.24, +0.00],
                ]
            ).T
            / 1_000
        )

        # The following are all standard coefficients (thus the
        # excessive and differing precision). The M{1,2} name
        # convention is used by oklab’s reference implementation
        # and kept here for clarity.
        self.xyz_to_oklab_m1 = np.array(
            [
                [0.8189330101, 0.3618667424, -0.1288597137],
                [0.0329845436, 0.9293118715, 0.0361456387],
                [0.0482003018, 0.2643662691, 0.6338517070],
            ]
        )
        self.xyz_to_oklab_m2 = np.array(
            [
                [0.2104542553, 0.7936177850, -0.0040720468],
                [1.9779984951, -2.4285922050, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.8086757660],
            ]
        )
        self.oklab_to_xyz_m1 = np.array(
            [
                [1, 0.3963377774, 0.2158037573],
                [1, -0.1055613458, -0.0638541728],
                [1, -0.0894841775, -1.2914855480],
            ]
        )
        self.oklab_to_xyz_m2 = np.array(
            [
                [4.0767416621, -3.3077115913, 0.2309699292],
                [-1.2684380046, 2.6097574011, -0.3413193965],
                [-0.0041960863, -0.7034186147, 1.7076147010],
            ]
        )
        self.xyz_to_srgb_tx = np.array(
            [
                [3.2404542, -1.5371385, -0.4985314],
                [-0.9692660, 1.8760108, 0.0415560],
                [0.0556434, -0.2040259, 1.0572252],
            ]
        )
        self.srgb_to_xyz_tx = np.array(
            [
                [0.4124564, 0.3575761, 0.1804375],
                [0.2126729, 0.7151522, 0.0721750],
                [0.0193339, 0.1191920, 0.9503041],
            ]
        )
        self.xyz_to_dp3_tx = np.array(
            [
                [2.493497, -0.931384, -0.402711],
                [-0.829489, 1.762664, 0.023625],
                [0.035846, -0.076172, 0.956885],
            ]
        )

        self.p3_icc_profile_base64 = (
            "AAACGGFwcGwEAAAAbW50clJHQiBYWVogB+YAAQABAAAAAAAAYWNzcEFQUEwAAAAA",
            "QVBQTAAAAAAAAAAAAAAAAAAAAAAAAPbWAAEAAAAA0y1hcHBs7P2jjjiFR8NttL1P",
            "etoYLwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAKZGVzYwAAAPwAAAAw",
            "Y3BydAAAASwAAABQd3RwdAAAAXwAAAAUclhZWgAAAZAAAAAUZ1hZWgAAAaQAAAAU",
            "YlhZWgAAAbgAAAAUclRSQwAAAcwAAAAgY2hhZAAAAewAAAAsYlRSQwAAAcwAAAAg",
            "Z1RSQwAAAcwAAAAgbWx1YwAAAAAAAAABAAAADGVuVVMAAAAUAAAAHABEAGkAcwBw",
            "AGwAYQB5ACAAUAAzbWx1YwAAAAAAAAABAAAADGVuVVMAAAA0AAAAHABDAG8AcAB5",
            "AHIAaQBnAGgAdAAgAEEAcABwAGwAZQAgAEkAbgBjAC4ALAAgADIAMAAyADJYWVog",
            "AAAAAAAA9tUAAQAAAADTLFhZWiAAAAAAAACD3wAAPb////+7WFlaIAAAAAAAAEq/",
            "AACxNwAACrlYWVogAAAAAAAAKDgAABELAADIuXBhcmEAAAAAAAMAAAACZmYAAPKn",
            "AAANWQAAE9AAAApbc2YzMgAAAAAAAQxCAAAF3v//8yYAAAeTAAD9kP//+6L///2j",
            "AAAD3AAAwG4=",
        )

    def _safe_pow(
        self, n: npt.NDArray[np.float32], p: float
    ) -> npt.NDArray[np.float32]:
        """Give the signed magnitude of negative^fractional"""
        return np.sign(n) * np.power(np.abs(n), p)

    def _linearize_srgb(self, srgb: sRGB) -> sRGB:
        """Remove sRGB gamma"""
        return np.where(
            srgb <= 0.04045, srgb / 12.92, self._safe_pow((srgb + 0.055) / 1.055, 2.4)
        )

    def _unlinearize_lsrgb(self, lsrgb: sRGB) -> sRGB:
        """Apply sRGB gamma"""
        return np.where(
            lsrgb <= 0.0031308,
            lsrgb * 12.92,
            1.055 * self._safe_pow(lsrgb, 1 / 2.4) - 0.055,
        )

    def _unlinearize_dp3(self, ldp3: DisplayP3) -> DisplayP3:
        """Apply Display P3 gamma: same as sRGB!"""
        return np.where(
            lsrgb <= 0.0031308,
            lsrgb * 12.92,
            1.055 * self._safe_pow(lsrgb, 1 / 2.4) - 0.055,
        )

    def oli_to_xyz(self, pn: PhysicalNumbers) -> XYZ:
        """First four OLI[2] bands to XYZ (for derivation, see docs)"""
        return einsum(pn, self.oli_to_xyz_tx, "band h w, xyz band -> xyz h w")

    def xyz_to_oklab(self, xyz: XYZ) -> Oklab:
        """Standard XYZ -> oklab"""
        lms = einsum(xyz, self.xyz_to_oklab_m1, "xyz h w, lms xyz -> lms h w")
        lms = self._safe_pow(lms, 1 / 3)
        oklab = einsum(lms, self.xyz_to_oklab_m2, "lms h w, oklab lms -> oklab h w")
        return oklab

    def oklab_to_xyz(self, oklab: Oklab) -> XYZ:
        """Standard oklab to XYZ"""
        lms = einsum(
            oklab, inv(self.xyz_to_oklab_m2), "oklab h w, lms oklab -> lms h w"
        )
        lms = self._safe_pow(lms, 3)
        xyz = einsum(lms, inv(self.xyz_to_oklab_m1), "lms h w, xyz lms -> xyz h w")
        return xyz

    def xyz_to_srgb(self, xyz: XYZ) -> sRGB:
        """Standard XYZ to sRGB"""
        lsrgb = einsum(xyz, self.xyz_to_srgb_tx, "xyz h w, rgb xyz -> rgb h w")
        srgb = self._unlinearize_lsrgb(lsrgb)
        return srgb

    def xyz_to_dp3(self, xyz: XYZ) -> DisplayP3:
        """Standard XYZ to Display P3 (P3[D65])"""
        lsrgb = einsum(xyz, self.xyz_to_dp3_tx, "xyz h w, rgb xyz -> rgb h w")
        srgb = self._unlinearize_lsrgb(lsrgb)
        return srgb

    def srgb_to_xyz(self, srgb: sRGB) -> XYZ:
        """Standard sRGB to XYZ"""
        lsrgb = self._linearize_srgb(srgb)
        xyz = einsum(lsrgb, self.srgb_to_xyz_tx, "rgb h w, xyz rgb -> xyz h w")
        return xyz

    def oklab_to_srgb(self, oklab: Oklab) -> sRGB:
        xyz = self.oklab_to_xyz(oklab)
        srgb = self.xyz_to_srgb(xyz)
        return srgb

    def srgb_to_oklab(self, srgb: sRGB) -> Oklab:
        xyz = self.srgb_to_xyz(srgb)
        oklab = self.xyz_to_oklab(xyz)
        return oklab
