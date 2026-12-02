import csv
import os
from datetime import datetime, timezone

GPS_LOG_FILENAME = "gps_log.csv"
SPECTRUM_LOG_FILENAME = "spectrum_log.csv"


def is_previously_used_output_dir(path):
    """True if `path` already has a gps_log.csv or spectrum_log.csv in it
    -- i.e. it's an existing session's output folder, not a fresh one."""
    return any(os.path.exists(os.path.join(path, name))
               for name in (GPS_LOG_FILENAME, SPECTRUM_LOG_FILENAME))


def describe_existing_logs(path):
    """One line per existing log file in `path`: its name, how many data
    rows it has, and when it was last written."""
    lines = []
    for name in (GPS_LOG_FILENAME, SPECTRUM_LOG_FILENAME):
        log_path = os.path.join(path, name)
        if not os.path.exists(log_path):
            continue
        with open(log_path, newline="") as f:
            row_count = max(sum(1 for _ in csv.reader(f)) - 1, 0)
        modified = datetime.fromtimestamp(os.path.getmtime(log_path))
        lines.append(f"{name}: {row_count} row{'s' if row_count != 1 else ''}, "
                     f"last written {modified:%Y-%m-%d %H:%M}")
    return lines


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

    METADATA_FIELDNAMES = [
        "capture_number", "timestamp_local", "timestamp_utc", "lat", "lon", "row", "col", "notes", "source_file"]

    def __init__(self, path, wavelength_nm, source_file):
        self.path = path
        self.wavelength_nm = wavelength_nm
        # Full path of the data cube every spectrum is read from.
        self.source_file = os.path.abspath(source_file)
        self._band_fieldnames = [f"{wl:.1f}" for wl in wavelength_nm]
        self._fieldnames = self.METADATA_FIELDNAMES + self._band_fieldnames
        self._add_missing_metadata_columns(path)
        self.next_capture_number = self._count_existing_captures(path) + 1
        self._file = open(self.path, "a", newline="")
        self._writer = csv.DictWriter(self._file, fieldnames=self._fieldnames)
        if self._file.tell() == 0:
            self._writer.writeheader()
            self._file.flush()

    @classmethod
    def _add_missing_metadata_columns(cls, path):
        """Logs written before a metadata column (e.g. source_file) existed
        would otherwise get new rows misaligned with their header, so
        rewrite them with each missing column inserted where it belongs
        (left blank for the old rows)."""
        if not os.path.exists(path):
            return
        with open(path, newline="") as f:
            rows = list(csv.reader(f))
        if not rows:
            return
        header = rows[0]
        missing = [name for name in cls.METADATA_FIELDNAMES if name not in header]
        if not missing:
            return
        for name in missing:
            previous = cls.METADATA_FIELDNAMES[cls.METADATA_FIELDNAMES.index(name) - 1]
            insert_at = header.index(previous) + 1 if previous in header else 0
            for row in rows:
                row.insert(insert_at, name if row is header else "")
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", newline="") as f:
            csv.writer(f).writerows(rows)
        os.replace(tmp_path, path)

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
        now = datetime.now(timezone.utc)
        row_dict = {
            "capture_number": self.next_capture_number,
            # Computer's local time zone, with its UTC offset.
            "timestamp_local": now.astimezone().isoformat(),
            "timestamp_utc": now.isoformat(),
            "lat": lat,
            "lon": lon,
            "row": row,
            "col": col,
            "notes": notes,
            "source_file": self.source_file,
        }
        row_dict.update(zip(self._band_fieldnames, spectrum))
        self._writer.writerow(row_dict)
        self._file.flush()
        self.next_capture_number += 1

    def close(self):
        self._file.close()
