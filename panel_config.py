import os
from dataclasses import dataclass
from typing import Optional, Tuple

SINGLE = "single"
RGB = "rgb"
BASEMAP = "basemap"
NULL = "null"

UNIT_INDEX = "index"
UNIT_WAVELENGTH = "wavelength"


@dataclass
class PanelConfig:
    """
    Describes what one of the (up to 4) display panels should show.

    `band_unit` applies to whichever of `bands` (RGB) or `single_band`
    (Single Image) is relevant for `kind`: raw values are 1-based rasterio
    band numbers for "index", or wavelengths in nm for "wavelength".
    Resolving wavelengths to actual band numbers happens where the
    wavelength array is available (see image_source.resolve_band_index),
    not here. `single_band` of None means "band 1" (the default for a
    single-band file).
    """
    kind: str = NULL
    path: Optional[str] = None
    band_unit: str = UNIT_INDEX
    bands: Optional[Tuple[float, float, float]] = None
    single_band: Optional[float] = None

    def display_name(self):
        if not self.path:
            return "(no file)"
        return os.path.basename(self.path)
