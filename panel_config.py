import os
from dataclasses import dataclass
from typing import Optional, Tuple

SINGLE = "single"
RGB = "rgb"
BASEMAP = "basemap"
NULL = "null"

UNIT_INDEX = "index"
UNIT_WAVELENGTH = "wavelength"

# Default true-color RGB composite (red, green, blue), in nm; each resolves
# to the file's nearest band.
DEFAULT_RGB_WAVELENGTHS_NM = (641.0, 552.0, 462.0)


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

    `is_spectrum_source` is purely informational: it marks the one panel
    (set once at startup) whose file is the app's GeoDataset.cube_path --
    the file GPS hover/save-spectrum actually read from. Changing what a
    panel displays never changes what feeds hover/save-spectrum, since
    those are driven by GeoDataset independently of panel configs.
    """
    kind: str = NULL
    path: Optional[str] = None
    band_unit: str = UNIT_INDEX
    bands: Optional[Tuple[float, float, float]] = None
    single_band: Optional[float] = None
    is_spectrum_source: bool = False

    def display_name(self):
        if not self.path:
            return "(no file)"
        return os.path.basename(self.path)
