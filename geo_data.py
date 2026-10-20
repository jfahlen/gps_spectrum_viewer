import rasterio
import numpy as np
from pyproj import Transformer


class GeoDataset:
    """
    The fixed source of truth for GPS tracking, hovering, and spectrum
    capture: the AVIRIS reflectance cube + wavelength array, plus the
    match-filter GeoTIFF's georeferencing (CRS/transform/extent), which is
    assumed to share the same pixel grid as the reflectance cube.

    This is deliberately decoupled from what's actually displayed on
    screen -- see map_widget.py/image_source.py, which load whatever files
    the user configures via "Open Files" independently of this class.
    """

    def __init__(self, geotiff_path, wavelength_filename, rfl_path):
        self.filepath = geotiff_path
        self.rfl_path = rfl_path

        self.wavelength_nm = np.load(wavelength_filename)

        with rasterio.open(self.filepath) as src:
            self.crs = src.crs
            self.epsg = src.crs.to_string()  # e.g., "EPSG:32611"
            self.transform = src.transform

            # rasterio bounds are (left, bottom, right, top)
            # matplotlib extent wants (left, right, bottom, top)
            bounds = src.bounds
            self.extent = [bounds.left, bounds.right, bounds.bottom, bounds.top]

        with rasterio.open(self.rfl_path) as src:
            self.rfl = np.ascontiguousarray(src.read().transpose([1, 2, 0]))

        self._latlon_to_native = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)

    @property
    def shape(self):
        return self.rfl.shape[:2]

    def native_xy_from_latlon(self, lat, lon):
        """Project a WGS84 lat/lon into this dataset's native CRS (x, y)."""
        x, y = self._latlon_to_native.transform(lon, lat)
        return x, y

    def pixel_from_native_xy(self, x, y):
        """Native CRS (x, y) -> (row, col) pixel indices."""
        return rasterio.transform.rowcol(self.transform, x, y)

    def pixel_from_latlon(self, lat, lon):
        """WGS84 lat/lon -> (row, col) pixel indices, plus the native x/y used."""
        x, y = self.native_xy_from_latlon(lat, lon)
        row, col = self.pixel_from_native_xy(x, y)
        return row, col, x, y

    def in_bounds(self, row, col):
        num_rows, num_cols = self.shape
        return 0 <= row < num_rows and 0 <= col < num_cols

    def spectrum_at(self, row, col):
        return self.rfl[row, col, :]
