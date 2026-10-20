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

    For kind == RGB, `bands` holds 3 raw values in whichever unit
    `band_unit` names -- 1-based rasterio band numbers for "index", or
    wavelengths in nm for "wavelength". Resolving wavelengths to actual
    band numbers happens where the wavelength array is available
    (MapPanel.reconfigure), not here.
    """
    kind: str = NULL
    path: Optional[str] = None
    band_unit: str = UNIT_INDEX
    bands: Optional[Tuple[float, float, float]] = None

    def display_name(self):
        if not self.path:
            return "(no file)"
        return os.path.basename(self.path)
