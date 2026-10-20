import os

import numpy as np
import rasterio
import xarray as xr
from rasterio.transform import Affine, array_bounds

NETCDF_EXTENSIONS = (".nc", ".nc4", ".netcdf")

GLT_NODATA_VALUE = 0
FILL_VALUE = np.nan

# EMIT/AVIRIS-DAAC convention: raw reflectance lives in the root group,
# per-band wavelengths in "sensor_band_parameters", and the GLT (geolocation
# lookup table) used to orthorectify the raw sensor grid in "location".
REFLECTANCE_VAR_CANDIDATES = ("reflectance",)
WAVELENGTH_GROUP = "sensor_band_parameters"
WAVELENGTH_VAR_CANDIDATES = ("wavelengths", "wavelength")
LOCATION_GROUP = "location"


def is_netcdf_path(path):
    return os.path.splitext(path)[1].lower() in NETCDF_EXTENSIONS


def _open_root(path):
    return xr.open_dataset(path, engine="h5netcdf")


def _find_reflectance_var(ds, path):
    for name in REFLECTANCE_VAR_CANDIDATES:
        if name in ds.data_vars:
            return ds[name]

    three_d = [name for name, var in ds.data_vars.items() if var.ndim == 3]
    if len(three_d) == 1:
        return ds[three_d[0]]

    available = list(ds.data_vars.keys())
    raise ValueError(
        f"Could not find a reflectance variable in {path!r} "
        f"(looked for {REFLECTANCE_VAR_CANDIDATES!r}; available variables: {available})")


def probe_band_count(path):
    with _open_root(path) as ds:
        var = _find_reflectance_var(ds, path)
        return var.shape[-1]


def read_wavelengths(path):
    """Reads per-band wavelengths (nm) from the sensor_band_parameters
    group. Returns None if the group/variable isn't present."""
    try:
        with xr.open_dataset(path, engine="h5netcdf", group=WAVELENGTH_GROUP) as ds:
            for name in WAVELENGTH_VAR_CANDIDATES:
                if name in ds.variables:
                    return np.asarray(ds[name].values, dtype="float64")
    except (OSError, KeyError):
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


def _read_glt_and_georef(path):
    with _open_root(path) as ds:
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
    glt = np.stack([glt_x, glt_y], axis=-1).astype(np.int64)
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

    with _open_root(path) as ds:
        var = _find_reflectance_var(ds, path)
        zero_based = [b - 1 for b in bands]
        raw = var.isel({var.dims[-1]: zero_based}).values.astype("float64")
        raw = _mask_fill(raw, var)
        if len(bands) == 1:
            raw = raw[..., 0]

    ortho = _orthorectify(raw, glt_x, glt_y)
    extent = _extent_from_transform(transform, glt_x.shape[0], glt_x.shape[1])
    return ortho, extent, crs


def load_full_cube(path):
    """Reads + orthorectifies every band, plus wavelengths if present.
    Returns (data, extent, crs, wavelength_nm_or_None)."""
    glt_x, glt_y, transform, crs = _read_glt_and_georef(path)

    with _open_root(path) as ds:
        var = _find_reflectance_var(ds, path)
        raw = var.values.astype("float64")
        raw = _mask_fill(raw, var)

    ortho = _orthorectify(raw, glt_x, glt_y)
    extent = _extent_from_transform(transform, glt_x.shape[0], glt_x.shape[1])
    wavelength_nm = read_wavelengths(path)
    return ortho, extent, crs, wavelength_nm
