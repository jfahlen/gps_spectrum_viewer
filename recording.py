import csv
import os
from datetime import datetime, timezone


def _utc_timestamp():
    return datetime.now(timezone.utc).isoformat()


class GpsCsvLogger:
    """Appends one row per GPS fix to a per-session CSV, flushing immediately
    so field data survives a crash or an unplugged laptop."""

    FIELDNAMES = ["timestamp_utc", "lat", "lon", "x", "y", "row", "col"]

    def __init__(self, path):
        self.path = path
        self._file = open(self.path, "a", newline="")
        self._writer = csv.DictWriter(self._file, fieldnames=self.FIELDNAMES)
        if self._file.tell() == 0:
            self._writer.writeheader()
            self._file.flush()

    def log(self, lat, lon, x, y, row, col):
        self._writer.writerow({
            "timestamp_utc": _utc_timestamp(),
            "lat": lat,
            "lon": lon,
            "x": x,
            "y": y,
            "row": row,
            "col": col,
        })
        self._file.flush()

    def close(self):
        self._file.close()


class SpectrumCsvLogger:
    """Appends one wide row per saved spectrum capture: metadata columns
    followed by one reflectance column per wavelength band."""

    METADATA_FIELDNAMES = ["capture_number", "timestamp_utc", "lat", "lon", "row", "col", "notes"]

    def __init__(self, path, wavelength_nm):
        self.path = path
        self.wavelength_nm = wavelength_nm
        self._band_fieldnames = [f"{wl:.1f}" for wl in wavelength_nm]
        self._fieldnames = self.METADATA_FIELDNAMES + self._band_fieldnames
        self.next_capture_number = self._count_existing_captures(path) + 1
        self._file = open(self.path, "a", newline="")
        self._writer = csv.DictWriter(self._file, fieldnames=self._fieldnames)
        if self._file.tell() == 0:
            self._writer.writeheader()
            self._file.flush()

    @staticmethod
    def _count_existing_captures(path):
        """Resuming into an existing session's log should continue numbering
        rather than restart at 1, so count prior data rows (header excluded)."""
        if not os.path.exists(path):
            return 0
        with open(path, newline="") as f:
            row_count = sum(1 for _ in csv.reader(f))
        return max(row_count - 1, 0)

    def log(self, lat, lon, row, col, notes, spectrum):
        row_dict = {
            "capture_number": self.next_capture_number,
            "timestamp_utc": _utc_timestamp(),
            "lat": lat,
            "lon": lon,
            "row": row,
            "col": col,
            "notes": notes,
        }
        row_dict.update(zip(self._band_fieldnames, spectrum))
        self._writer.writerow(row_dict)
        self._file.flush()
        self.next_capture_number += 1

    def close(self):
        self._file.close()
