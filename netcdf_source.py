import os
from contextlib import contextmanager

import numpy as np
import rasterio
import xarray as xr
from rasterio.transform import Affine, array_bounds

NETCDF_EXTENSIONS = (".nc", ".nc4", ".netcdf")

GLT_NODATA_VALUE = 0
FILL_VALUE = np.nan

# Two product layouts are supported:
#  - EMIT/AVIRIS-DAAC raw-grid products: reflectance (bands last) lives in
#    the root group, per-band wavelengths in "sensor_band_parameters", and
#    the GLT (geolocation lookup table) used to orthorectify the raw sensor
#    grid in "location", with a "geotransform" global attribute.
#  - Already-orthorectified products (e.g. AVIRIS-5 "_RFL_ORT"): reflectance
#    (bands first) and its wavelength coordinate live in a "reflectance"
#    group, georeferenced by a CF grid-mapping variable in the root group.
REFLECTANCE_VAR_CANDIDATES = ("reflectance",)
REFLECTANCE_GROUP = "reflectance"
WAVELENGTH_GROUPS = ("sensor_band_parameters", REFLECTANCE_GROUP)
WAVELENGTH_VAR_CANDIDATES = ("wavelengths", "wavelength")
BAND_DIM_CANDIDATES = ("bands", "band", "wavelengths", "wavelength")
LOCATION_GROUP = "location"


def is_netcdf_path(path):
    return os.path.splitext(path)[1].lower() in NETCDF_EXTENSIONS


def _open_root(path):
    return xr.open_dataset(path, engine="h5netcdf")


def _find_reflectance_var_or_none(ds):
    for name in REFLECTANCE_VAR_CANDIDATES:
        if name in ds.data_vars:
            return ds[name]

    three_d = [name for name, var in ds.data_vars.items() if var.ndim == 3]
    if len(three_d) == 1:
        return ds[three_d[0]]
    return None


@contextmanager
def _open_reflectance(path):
    """Yields the reflectance variable, from the root group or else the
    "reflectance" group, keeping its dataset open for the duration."""
    with _open_root(path) as ds:
        var = _find_reflectance_var_or_none(ds)
        if var is not None:
            yield var
            return
        available = list(ds.data_vars.keys())

    try:
        group_ds = xr.open_dataset(path, engine="h5netcdf", group=REFLECTANCE_GROUP)
    except (OSError, KeyError, ValueError):
        group_ds = None
    if group_ds is not None:
        with group_ds:
            var = _find_reflectance_var_or_none(group_ds)
            if var is not None:
                yield var
                return

    raise ValueError(
        f"Could not find a reflectance variable in {path!r} "
        f"(looked for {REFLECTANCE_VAR_CANDIDATES!r} in the root and "
        f"{REFLECTANCE_GROUP!r} groups; root variables: {available})")


def _band_dim(var):
    for dim in var.dims:
        if dim in BAND_DIM_CANDIDATES:
            return dim
    return var.dims[-1]


def _bands_last(raw, var):
    """Moves the band axis of `raw` (read from `var`) to the end, without
    copying."""
    return np.moveaxis(raw, var.dims.index(_band_dim(var)), -1)


def probe_band_count(path):
    with _open_reflectance(path) as var:
        return var.sizes[_band_dim(var)]


def read_wavelengths(path):
    """Reads per-band wavelengths (nm) from the sensor_band_parameters or
    reflectance group. Returns None if neither has them."""
    for group in WAVELENGTH_GROUPS:
        try:
            with xr.open_dataset(path, engine="h5netcdf", group=group) as ds:
                for name in WAVELENGTH_VAR_CANDIDATES:
                    if name in ds.variables:
                        return np.asarray(ds[name].values, dtype="float64")
        except (OSError, KeyError, ValueError):
            pass
    return None


def _geotransform_and_crs(ds, path):
    geotransform = ds.attrs.get("geotransform")
    if geotransform is None:
        raise ValueError(
            f"{path!r} has no 'geotransform' global attribute (not a "
            f"recognized EMIT/AVIRIS-DAAC netCDF4 product)")
    transform = Affine.from_gdal(*[float(v) for v in geotransform])

    wkt = ds.attrs.get("spatial_ref") or ds.attrs.get("crs_wkt")
    if wkt:
        crs = rasterio.crs.CRS.from_wkt(wkt)
    else:
        # Documented EMIT/AVIRIS-DAAC default when no explicit CRS attribute
        # is present: the orthorectified grid is in geographic coordinates.
        crs = rasterio.crs.CRS.from_epsg(4326)
    return transform, crs


def _grid_mapping_transform_and_crs(ds, path):
    """Georeferencing for an already-orthorectified product, from the CF
    grid-mapping variable in the root group: its WKT, and its GDAL-style
    GeoTransform attribute or else the projection x/y coordinates."""
    grid_mapping = next(
        (var for var in ds.variables.values() if "grid_mapping_name" in var.attrs), None)
    if grid_mapping is None:
        raise ValueError(
            f"{path!r} has no 'geotransform' global attribute or CF grid-mapping "
            f"variable (not a recognized EMIT/AVIRIS netCDF4 product)")

    wkt = grid_mapping.attrs.get("crs_wkt") or grid_mapping.attrs.get("spatial_ref")
    crs = rasterio.crs.CRS.from_wkt(wkt) if wkt else rasterio.crs.CRS.from_cf(grid_mapping.attrs)

    geotransform = grid_mapping.attrs.get("GeoTransform")
    if geotransform is not None:
        if isinstance(geotransform, str):
            geotransform = geotransform.split()
        return Affine.from_gdal(*[float(v) for v in geotransform]), crs

    x_name = next((n for n, v in ds.coords.items()
                   if v.attrs.get("standard_name") == "projection_x_coordinate"), None)
    y_name = next((n for n, v in ds.coords.items()
                   if v.attrs.get("standard_name") == "projection_y_coordinate"), None)
    if x_name is None or y_name is None:
        raise ValueError(f"{path!r} has no GeoTransform or projection x/y coordinates")
    # Coordinates are pixel centers; the transform's origin is a corner.
    x, y = ds[x_name].values, ds[y_name].values
    dx, dy = x[1] - x[0], y[1] - y[0]
    return Affine(dx, 0, x[0] - dx / 2, 0, dy, y[0] - dy / 2), crs


def _read_glt_and_georef(path):
    """Returns (glt_x, glt_y, transform, crs). glt_x/glt_y are None for an
    already-orthorectified product."""
    with _open_root(path) as ds:
        if "geotransform" not in ds.attrs:
            transform, crs = _grid_mapping_transform_and_crs(ds, path)
            return None, None, transform, crs
        transform, crs = _geotransform_and_crs(ds, path)

    with xr.open_dataset(path, engine="h5netcdf", group=LOCATION_GROUP) as loc:
        glt_x = np.asarray(loc["glt_x"].values)
        glt_y = np.asarray(loc["glt_y"].values)

    return glt_x, glt_y, transform, crs


def _mask_fill(raw, var):
    fill = var.attrs.get("_FillValue", var.attrs.get("missing_value"))
    if fill is None:
        return raw
    return np.where(raw == fill, np.nan, raw)


def _orthorectify(raw_cube, glt_x, glt_y):
    """Gathers values from the raw sensor grid onto the GLT's ortho grid.
    glt_x/glt_y are 1-based pixel coordinates into the raw grid; a value of
    GLT_NODATA_VALUE (0) in either marks a fill (no-data) ortho pixel."""
    # xarray decodes the GLT's 0 fill value to NaN; turn it back into 0
    # before the integer cast (NaN -> int is platform-dependent).
    glt = np.nan_to_num(np.stack([glt_x, glt_y], axis=-1), nan=GLT_NODATA_VALUE).astype(np.int64)
    valid = np.all(glt != GLT_NODATA_VALUE, axis=-1)
    glt = glt - 1  # 1-based -> 0-based; invalid entries are discarded below

    if raw_cube.ndim == 2:
        out = np.full(glt.shape[:2], FILL_VALUE, dtype="float64")
        out[valid] = raw_cube[glt[valid, 1], glt[valid, 0]]
    else:
        out = np.full(glt.shape[:2] + (raw_cube.shape[-1],), FILL_VALUE, dtype="float64")
        out[valid, :] = raw_cube[glt[valid, 1], glt[valid, 0], :]
    return out


def _extent_from_transform(transform, height, width):
    bounds = array_bounds(height, width, transform)
    left, bottom, right, top = bounds
    return [left, right, bottom, top]


def load_bands(path, bands):
    """Reads + orthorectifies the given 1-based band numbers. Returns
    (data, extent, crs); `data` is (rows, cols) for a single band or
    (rows, cols, len(bands)) otherwise."""
    glt_x, glt_y, transform, crs = _read_glt_and_georef(path)

    with _open_reflectance(path) as var:
        zero_based = [b - 1 for b in bands]
        raw = var.isel({_band_dim(var): zero_based}).values.astype("float64")
        raw = _bands_last(_mask_fill(raw, var), var)
        if len(bands) == 1:
            raw = raw[..., 0]

    if glt_x is None:
        return raw, _extent_from_transform(transform, *raw.shape[:2]), crs
    ortho = _orthorectify(raw, glt_x, glt_y)
    extent = _extent_from_transform(transform, glt_x.shape[0], glt_x.shape[1])
    return ortho, extent, crs


def load_full_cube(path):
    """Reads + orthorectifies every band, plus wavelengths if present.
    Returns (data, extent, crs, wavelength_nm_or_None)."""
    glt_x, glt_y, transform, crs = _read_glt_and_georef(path)
    wavelength_nm = read_wavelengths(path)

    with _open_reflectance(path) as var:
        if glt_x is None:
            # Already orthorectified: keep the stored dtype (float32 for
            # AVIRIS-5) rather than doubling a multi-GB cube's memory.
            raw = _bands_last(_mask_fill(var.values, var), var)
            return raw, _extent_from_transform(transform, *raw.shape[:2]), crs, wavelength_nm
        raw = var.values.astype("float64")
        raw = _bands_last(_mask_fill(raw, var), var)

    ortho = _orthorectify(raw, glt_x, glt_y)
    extent = _extent_from_transform(transform, glt_x.shape[0], glt_x.shape[1])
    return ortho, extent, crs, wavelength_nm
