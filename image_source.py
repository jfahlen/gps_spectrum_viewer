import numpy as np
import rasterio

from panel_config import UNIT_WAVELENGTH
from plot_utils import scale_for_rgb


def _extent_from_bounds(bounds):
    # rasterio bounds are (left, bottom, right, top); matplotlib extent
    # wants (left, right, bottom, top).
    return [bounds.left, bounds.right, bounds.bottom, bounds.top]


def _check_crs(src, dst_crs, path):
    if src.crs is None or src.crs.to_string() != dst_crs.to_string():
        raise ValueError(
            f"CRS mismatch: {path!r} is {src.crs}, expected {dst_crs} "
            f"(reprojecting mismatched files isn't supported)")


def probe_band_count(path):
    with rasterio.open(path) as src:
        return src.count


def resolve_band_index(value, unit, wavelength_nm):
    """Converts a raw band-selection value into a 1-based rasterio band
    number: the value itself for "index", or the nearest match in
    `wavelength_nm` for "wavelength"."""
    if unit == UNIT_WAVELENGTH:
        return int(np.argmin(np.abs(wavelength_nm - value))) + 1
    return int(value)


def _check_band_in_bounds(band, count, path):
    if not (1 <= band <= count):
        raise ValueError(
            f"Band {band} is out of bounds for {path!r} (file has {count} band"
            f"{'s' if count != 1 else ''}, valid range is 1-{count})")


def load_single_band(path, dst_crs, band=1):
    with rasterio.open(path) as src:
        _check_crs(src, dst_crs, path)
        _check_band_in_bounds(band, src.count, path)
        data = src.read(band).astype('float64')
        if src.nodata is not None:
            data = np.where(data == src.nodata, np.nan, data)
        extent = _extent_from_bounds(src.bounds)
    return data, extent


def load_rgb_bands(path, bands, dst_crs):
    with rasterio.open(path) as src:
        _check_crs(src, dst_crs, path)
        for band in bands:
            _check_band_in_bounds(band, src.count, path)
        stacked = np.stack([src.read(b) for b in bands], axis=-1).astype('float64')
        extent = _extent_from_bounds(src.bounds)
    rgb = scale_for_rgb(stacked)
    return rgb, extent
