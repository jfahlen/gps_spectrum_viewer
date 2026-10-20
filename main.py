import argparse
import os
import sys
from datetime import datetime

import matplotlib
matplotlib.use("QtAgg")

from PySide6.QtWidgets import QApplication

from geo_data import GeoDataset
from gps_listener import GpsListener
from main_window import MainWindow
from panel_config import BASEMAP, NULL, PanelConfig, RGB, SINGLE
from recording import GpsCsvLogger, SpectrumCsvLogger

UDP_IP = "127.0.0.1"
UDP_PORT = 5005


def main():
    parser = argparse.ArgumentParser(description="GPS-linked spectrum viewer.")
    parser.add_argument(
        "mf_filename",
        help="Path to the match-filter georeferencing file (GeoTIFF, or an "
             "AVIRIS/EMIT-DAAC netCDF4 file)")
    parser.add_argument(
        "rfl_filename",
        help="Path to the reflectance cube file (GeoTIFF, or an "
             "AVIRIS/EMIT-DAAC netCDF4 file)")
    parser.add_argument(
        "--wavelength-filename", default=None,
        help="Path to a wavelength (.npy) file. Optional if rfl_filename is "
             "a netCDF4 file with embedded wavelengths; required otherwise.")
    parser.add_argument(
        "--output-dir", default=None,
        help="Directory for this session's gps_log.csv and spectrum_log.csv "
             "(default: ./session_<timestamp>/)")
    args = parser.parse_args()

    output_dir = args.output_dir or f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    os.makedirs(output_dir, exist_ok=True)

    geo = GeoDataset(args.mf_filename, args.rfl_filename, args.wavelength_filename)
    gps_logger = GpsCsvLogger(os.path.join(output_dir, "gps_log.csv"))
    spectrum_logger = SpectrumCsvLogger(
        os.path.join(output_dir, "spectrum_log.csv"), geo.wavelength_nm)

    # Reproduces today's fixed 3-panel layout by default; the user can
    # change any of these via the "Open Files" button.
    initial_panel_configs = [
        PanelConfig(kind=SINGLE, path=args.mf_filename),
        PanelConfig(kind=RGB, path=args.rfl_filename, bands=(220, 227, 235)),
        PanelConfig(kind=BASEMAP),
        PanelConfig(kind=NULL),
    ]

    app = QApplication(sys.argv)

    gps_listener = GpsListener(UDP_IP, UDP_PORT)
    window = MainWindow(geo, initial_panel_configs, gps_listener, gps_logger, spectrum_logger)
    window.show()

    gps_listener.start()

    exit_code = app.exec()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
