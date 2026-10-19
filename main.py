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
from recording import GpsCsvLogger, SpectrumCsvLogger

UDP_IP = "127.0.0.1"
UDP_PORT = 5005


def main():
    parser = argparse.ArgumentParser(description="GPS-linked spectrum viewer.")
    parser.add_argument("mf_filename", help="Path to the match-filter GeoTIFF file")
    parser.add_argument("wavelength_filename", help="Path to the wavelength (.npy) file")
    parser.add_argument("rfl_filename", help="Path to the reflectance cube file")
    parser.add_argument(
        "--output-dir", default=None,
        help="Directory for this session's gps_log.csv and spectrum_log.csv "
             "(default: ./session_<timestamp>/)")
    args = parser.parse_args()

    output_dir = args.output_dir or f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    os.makedirs(output_dir, exist_ok=True)

    geo = GeoDataset(args.mf_filename, args.wavelength_filename, args.rfl_filename)
    gps_logger = GpsCsvLogger(os.path.join(output_dir, "gps_log.csv"))
    spectrum_logger = SpectrumCsvLogger(
        os.path.join(output_dir, "spectrum_log.csv"), geo.wavelength_nm)

    app = QApplication(sys.argv)

    gps_listener = GpsListener(UDP_IP, UDP_PORT)
    window = MainWindow(geo, gps_listener, gps_logger, spectrum_logger)
    window.show()

    gps_listener.start()

    exit_code = app.exec()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
