import numpy as np
import rasterio
from pyproj import Transformer

from plot_utils import scale_for_rgb


class GeoDataset:
    """
    Loads and holds the GeoTIFF (match-filter) raster, the AVIRIS reflectance
    cube, and the wavelength array for a session, plus lat/lon -> pixel lookups.
    """

    def __init__(self, geotiff_path, wavelength_filename, rfl_path):
        self.filepath = geotiff_path
        self.rfl_path = rfl_path

        self.wavelength_nm = np.load(wavelength_filename)

        with rasterio.open(self.filepath) as src:
            self.data = src.read(1)
            self.crs = src.crs
            self.epsg = src.crs.to_string()  # e.g., "EPSG:32611"
            self.transform = src.transform

            if src.nodata is not None:
                self.data = np.where(self.data == src.nodata, np.nan, self.data)

            # rasterio bounds are (left, bottom, right, top)
            # matplotlib extent wants (left, right, bottom, top)
            bounds = src.bounds
            self.extent = [bounds.left, bounds.right, bounds.bottom, bounds.top]

        with rasterio.open(self.rfl_path) as src:
            self.rfl = np.ascontiguousarray(src.read().transpose([1, 2, 0]))

        self.rgb = scale_for_rgb(self.rfl[:, :, [220, 227, 235]])

        self._latlon_to_native = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)

    @property
    def shape(self):
        return self.data.shape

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
