import math

import rasterio
import numpy as np
from pyproj import Transformer

import image_source


def _utm_epsg_for_lon_lat(lon, lat):
    """Simple, well-known UTM zone formula from a centroid lon/lat."""
    zone = int(math.floor((lon + 180) / 6) + 1)
    return (32600 if lat >= 0 else 32700) + zone


def _working_crs_for(crs, extent):
    """Picks the session's working CRS: `crs` itself if already projected
    (meters), or a UTM zone computed from the data's centroid if `crs` is
    geographic (degrees) -- e.g. an EMIT/AVIRIS-DAAC netCDF4 ortho grid.
    This keeps all of the app's meters-based map math (padding, auto-
    recentering, tick formatting) correct without any changes there."""
    if not crs.is_geographic:
        return crs
    left, right, bottom, top = extent
    centroid_lon, centroid_lat = (left + right) / 2, (bottom + top) / 2
    return rasterio.crs.CRS.from_epsg(_utm_epsg_for_lon_lat(centroid_lon, centroid_lat))


class GeoDataset:
    """
    The fixed source of truth for GPS tracking, hovering, and spectrum
    capture: a single spectral data cube (`cube_path`) -- GeoTIFF or an
    AVIRIS/EMIT-DAAC netCDF4 file -- plus its wavelength array. The cube
    establishes its own georeferencing (CRS/transform/extent) by default.

    This is deliberately decoupled from what's actually displayed on
    screen -- see map_widget.py/image_source.py, which load whatever files
    the user configures via "Open Files" independently of this class.

    `wavelength_filename` is optional: if omitted, wavelengths must be
    embedded in `cube_path` (true for netCDF4 reflectance products).

    `georef_path` is an optional separate file (e.g. a match-filter
    GeoTIFF) to use for georeferencing instead of the cube's own grid --
    the cube is then resampled onto that file's exact pixel grid. If
    omitted (the common case), the cube defines its own grid.

    If the active georeferencing source's CRS is geographic (degrees)
    rather than projected (meters) -- the common case for netCDF4 ortho
    grids -- everything is reprojected into a computed UTM zone, so the
    app's meters-based map math stays correct regardless of input format.
    """

    def __init__(self, cube_path, wavelength_filename=None, georef_path=None):
        self.cube_path = cube_path
        self.georef_path = georef_path

        wavelength_hint = np.load(wavelength_filename) if wavelength_filename else None

        rfl_data, rfl_extent, rfl_crs, embedded_wavelength_nm = image_source.read_full_cube_raw(cube_path)

        # An explicit --wavelength-filename always wins over whatever the
        # cube embeds itself, so the user can override a mismatched/missing
        # embedded array; otherwise fall back to it.
        self.wavelength_nm = (
            wavelength_hint if wavelength_hint is not None else embedded_wavelength_nm)

        if self.wavelength_nm is None:
            raise ValueError(
                f"No wavelengths found: {cube_path!r} has no embedded wavelengths and "
                f"no --wavelength-filename was provided")

        if georef_path is not None:
            georef_data, georef_extent, georef_crs = image_source.read_single_band_raw(georef_path)
            self.crs = _working_crs_for(georef_crs, georef_extent)
            self.epsg = self.crs.to_string()  # e.g., "EPSG:32611"

            georef_data, georef_extent = image_source.reproject_to_crs(
                georef_data, georef_extent, georef_crs, self.crs)
            height, width = georef_data.shape
            self.transform = image_source.extent_to_transform(georef_extent, height, width)
            self.extent = list(georef_extent)

            # Resample the cube onto the georef file's exact pixel grid (not
            # just a matching CRS), so (row, col) indices from pixel_from_*
            # stay valid for both self.transform and self.rfl.
            self.rfl, _ = image_source.reproject_to_grid(
                rfl_data, rfl_extent, rfl_crs, self.crs, self.transform, width, height)
        else:
            # No separate georeferencing file: the cube defines its own grid.
            self.crs = _working_crs_for(rfl_crs, rfl_extent)
            self.epsg = self.crs.to_string()

            self.rfl, rfl_extent = image_source.reproject_to_crs(
                rfl_data, rfl_extent, rfl_crs, self.crs)
            height, width = self.rfl.shape[:2]
            self.transform = image_source.extent_to_transform(rfl_extent, height, width)
            self.extent = list(rfl_extent)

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
