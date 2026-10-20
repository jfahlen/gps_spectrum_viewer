import numpy as np
import rasterio
from rasterio.warp import Resampling, calculate_default_transform, reproject

import netcdf_source
from panel_config import UNIT_WAVELENGTH
from plot_utils import scale_for_rgb


def _extent_from_bounds(bounds):
    # rasterio bounds are (left, bottom, right, top); matplotlib extent
    # wants (left, right, bottom, top).
    return [bounds.left, bounds.right, bounds.bottom, bounds.top]


def extent_to_transform(extent, height, width):
    left, right, bottom, top = extent
    return rasterio.transform.from_bounds(left, bottom, right, top, width, height)


def _reproject_bands(bands, src_transform, src_crs, dst_transform, dst_crs, dst_width, dst_height):
    out_bands = []
    for band in bands:
        dst = np.full((dst_height, dst_width), np.nan, dtype="float64")
        reproject(
            source=band, destination=dst,
            src_transform=src_transform, src_crs=src_crs,
            dst_transform=dst_transform, dst_crs=dst_crs,
            src_nodata=np.nan, dst_nodata=np.nan,
            resampling=Resampling.nearest,
        )
        out_bands.append(dst)
    return out_bands


def reproject_to_crs(data, extent, src_crs, dst_crs):
    """Resamples `data` (2D, or 3D bands-last) from src_crs into dst_crs,
    auto-computing an appropriately-sized destination grid. No-op if the
    CRSes already match (or either is None)."""
    if src_crs is None or dst_crs is None or src_crs == dst_crs:
        return data, extent

    is_2d = data.ndim == 2
    bands = [data] if is_2d else [data[..., i] for i in range(data.shape[-1])]
    height, width = bands[0].shape
    src_transform = extent_to_transform(extent, height, width)

    left, right, bottom, top = extent
    dst_transform, dst_width, dst_height = calculate_default_transform(
        src_crs, dst_crs, width, height, left=left, bottom=bottom, right=right, top=top)

    out_bands = _reproject_bands(
        bands, src_transform, src_crs, dst_transform, dst_crs, dst_width, dst_height)

    new_bounds = rasterio.transform.array_bounds(dst_height, dst_width, dst_transform)
    new_extent = [new_bounds[0], new_bounds[2], new_bounds[1], new_bounds[3]]
    new_data = out_bands[0] if is_2d else np.stack(out_bands, axis=-1)
    return new_data, new_extent


def reproject_to_grid(data, extent, src_crs, dst_crs, dst_transform, dst_width, dst_height):
    """Like reproject_to_crs, but resamples onto an exact, caller-specified
    destination grid instead of an auto-computed one -- used to pin a
    second raster (the reflectance cube) onto a reference raster's (the
    match-filter file's) pixel grid, so pixel indices stay valid across
    both after independent-format reprojection."""
    if src_crs is None or dst_crs is None:
        return data, extent

    is_2d = data.ndim == 2
    bands = [data] if is_2d else [data[..., i] for i in range(data.shape[-1])]
    height, width = bands[0].shape
    src_transform = extent_to_transform(extent, height, width)

    if src_crs == dst_crs and src_transform == dst_transform and (height, width) == (dst_height, dst_width):
        return data, extent

    out_bands = _reproject_bands(
        bands, src_transform, src_crs, dst_transform, dst_crs, dst_width, dst_height)

    new_bounds = rasterio.transform.array_bounds(dst_height, dst_width, dst_transform)
    new_extent = [new_bounds[0], new_bounds[2], new_bounds[1], new_bounds[3]]
    new_data = out_bands[0] if is_2d else np.stack(out_bands, axis=-1)
    return new_data, new_extent


def probe_band_count(path):
    if netcdf_source.is_netcdf_path(path):
        return netcdf_source.probe_band_count(path)
    with rasterio.open(path) as src:
        return src.count


def try_read_wavelengths(path):
    """Returns the file's own embedded wavelengths (nm), or None if the
    format/file doesn't carry any (e.g. a plain GeoTIFF)."""
    if netcdf_source.is_netcdf_path(path):
        return netcdf_source.read_wavelengths(path)
    return None


def resolve_band_index(value, unit, wavelength_nm):
    """Converts a raw band-selection value into a 1-based band number: the
    value itself for "index", or the nearest match in `wavelength_nm` for
    "wavelength"."""
    if unit == UNIT_WAVELENGTH:
        return int(np.argmin(np.abs(wavelength_nm - value))) + 1
    return int(value)


def _check_band_in_bounds(band, count, path):
    if not (1 <= band <= count):
        raise ValueError(
            f"Band {band} is out of bounds for {path!r} (file has {count} band"
            f"{'s' if count != 1 else ''}, valid range is 1-{count})")


def read_single_band_raw(path, band=1):
    """Reads one band at its native resolution/CRS, with no reprojection.
    Returns (data, extent, crs)."""
    if netcdf_source.is_netcdf_path(path):
        _check_band_in_bounds(band, netcdf_source.probe_band_count(path), path)
        return netcdf_source.load_bands(path, [band])

    with rasterio.open(path) as src:
        _check_band_in_bounds(band, src.count, path)
        data = src.read(band).astype('float64')
        if src.nodata is not None:
            data = np.where(data == src.nodata, np.nan, data)
        extent = _extent_from_bounds(src.bounds)
        return data, extent, src.crs


def load_single_band(path, dst_crs, band=1):
    data, extent, src_crs = read_single_band_raw(path, band=band)
    return reproject_to_crs(data, extent, src_crs, dst_crs)


def load_rgb_bands(path, bands, dst_crs):
    if netcdf_source.is_netcdf_path(path):
        count = netcdf_source.probe_band_count(path)
        for band in bands:
            _check_band_in_bounds(band, count, path)
        stacked, extent, src_crs = netcdf_source.load_bands(path, list(bands))
    else:
        with rasterio.open(path) as src:
            for band in bands:
                _check_band_in_bounds(band, src.count, path)
            stacked = np.stack([src.read(b) for b in bands], axis=-1).astype('float64')
            extent = _extent_from_bounds(src.bounds)
            src_crs = src.crs

    stacked, extent = reproject_to_crs(stacked, extent, src_crs, dst_crs)
    rgb = scale_for_rgb(stacked)
    return rgb, extent


def read_full_cube_raw(path):
    """Reads every band of `path` at its native resolution/CRS, with no
    reprojection. Returns (data, extent, crs, wavelength_nm): `wavelength_nm`
    is the file's own embedded wavelengths if present (netCDF4), else None."""
    if netcdf_source.is_netcdf_path(path):
        return netcdf_source.load_full_cube(path)

    with rasterio.open(path) as src:
        data = np.ascontiguousarray(src.read().transpose([1, 2, 0])).astype('float64')
        if src.nodata is not None:
            data = np.where(data == src.nodata, np.nan, data)
        extent = _extent_from_bounds(src.bounds)
        crs = src.crs

    return data, extent, crs, None
