import csv
import os

import numpy as np

from recording import SpectrumCsvLogger


def load_gps_track(path):
    """Reads a gps_log.csv and returns its x/y columns, in file order
    (chronological, since the logger only appends), as a list of (x, y)
    tuples. Returns [] if the file doesn't exist or has no data rows."""
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        return [(float(row["x"]), float(row["y"])) for row in reader]


def load_spectrum_points(path, geo):
    """Reads a spectrum_log.csv and returns one dict per saved capture:
    x, y (projected from lat/lon via `geo`), the metadata columns, and the
    row's own wavelength/spectrum arrays (read from the file's band
    columns directly, rather than assuming they match `geo.wavelength_nm`).
    Returns [] if the file doesn't exist or has no data rows."""
    if not os.path.exists(path):
        return []

    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        band_fieldnames = [
            name for name in fieldnames if name not in SpectrumCsvLogger.METADATA_FIELDNAMES]
        wavelength_nm = np.array([float(name) for name in band_fieldnames])

        points = []
        for row in reader:
            lat = float(row["lat"])
            lon = float(row["lon"])
            x, y = geo.native_xy_from_latlon(lat, lon)
            points.append({
                "x": x,
                "y": y,
                "capture_number": int(row["capture_number"]),
                "timestamp_local": row.get("timestamp_local", ""),
                "timestamp_utc": row["timestamp_utc"],
                "lat": lat,
                "lon": lon,
                "row": int(row["row"]),
                "col": int(row["col"]),
                "notes": row["notes"],
                "source_file": row.get("source_file", ""),
                "wavelength_nm": wavelength_nm,
                "spectrum": np.array([float(row[name]) for name in band_fieldnames]),
            })
        return points
