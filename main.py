import argparse
import os
import sys

import matplotlib
matplotlib.use("QtAgg")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog

from auto_gps import AutoGpsListener
from geo_data import GeoDataset
from bluetooth_gps import BluetoothGpsListener
from gps_listener import UdpGpsListener
from main_window import MainWindow
from serial_gps import DEFAULT_BAUDRATE, SerialGpsListener
from panel_config import (
    BASEMAP, DEFAULT_RGB_WAVELENGTHS_NM, NULL, PanelConfig, RGB, SINGLE, UNIT_WAVELENGTH,
)
from recording import GpsCsvLogger, SpectrumCsvLogger, is_previously_used_output_dir
from startup_dialog import StartupDialog, confirm_output_dir, new_session_dir_name

UDP_IP = "127.0.0.1"
UDP_PORT = 5005

MAX_PANELS = 4


def build_initial_panel_configs(cube_filename, extra_filenames):
    """Slot 0 is always the spectral cube (shown as RGB by default, marked
    is_spectrum_source); one Single Image panel per extra file; a trailing
    Basemap panel if there's room; the rest padded with Null."""
    configs = [
        PanelConfig(kind=RGB, path=cube_filename, band_unit=UNIT_WAVELENGTH,
                    bands=DEFAULT_RGB_WAVELENGTHS_NM, is_spectrum_source=True)
    ]
    for extra_filename in extra_filenames[:MAX_PANELS - 1]:
        configs.append(PanelConfig(kind=SINGLE, path=extra_filename))
    if len(configs) < MAX_PANELS:
        configs.append(PanelConfig(kind=BASEMAP))
    while len(configs) < MAX_PANELS:
        configs.append(PanelConfig(kind=NULL))
    return configs


def build_gps_listener(args):
    if args.gps_source == "udp":
        return UdpGpsListener(UDP_IP, UDP_PORT)
    if args.gps_source == "serial":
        return SerialGpsListener(args.gps_port, args.gps_baudrate)
    if args.gps_source == "bluetooth":
        return BluetoothGpsListener()
    return AutoGpsListener(args.gps_port, args.gps_baudrate)


def main():
    parser = argparse.ArgumentParser(description="GPS-linked spectrum viewer.")
    parser.add_argument(
        "spectral_cube_filename", nargs="?", default=None,
        help="Path to the hyperspectral/multispectral cube (GeoTIFF, or an "
             "AVIRIS/EMIT-DAAC netCDF4 file) used for GPS hover and "
             "spectrum capture. If omitted, a file-selection dialog is "
             "shown on startup.")
    parser.add_argument(
        "--extra-filename", action="append", default=[], dest="extra_filenames",
        help="Path to an additional display-only file (e.g. a single-band "
             "image). May be given multiple times, up to the remaining "
             "panel budget.")
    parser.add_argument(
        "--wavelength-filename", default=None,
        help="Path to a wavelength (.npy) file. Optional if "
             "spectral_cube_filename is a netCDF4 file with embedded "
             "wavelengths; required otherwise.")
    parser.add_argument(
        "--output-dir", default=None,
        help="Directory for this session's gps_log.csv and spectrum_log.csv "
             "(default: ./session_<timestamp>/)")
    parser.add_argument(
        "--gps-source", choices=("auto", "bluetooth", "serial", "udp"), default="auto",
        help="Where GPS fixes come from: 'auto' (default) uses a USB/serial "
             "NMEA receiver such as the BU-353N when one is plugged in and "
             "the TestGPS iPhone app over Bluetooth Low Energy otherwise; "
             "'bluetooth' or 'serial' forces one of those; 'udp' reads "
             f"'Lat: <lat> | Lon: <lon>' packets on {UDP_IP}:{UDP_PORT}.")
    parser.add_argument(
        "--gps-port", default=None,
        help="Serial port for the USB GPS receiver (e.g. "
             "/dev/cu.PL2303G-USBtoUART210). Auto-detected if omitted.")
    parser.add_argument(
        "--gps-baudrate", type=int, default=DEFAULT_BAUDRATE,
        help=f"Baud rate for the USB GPS receiver (default {DEFAULT_BAUDRATE}).")
    args = parser.parse_args()

    app = QApplication(sys.argv)

    if args.spectral_cube_filename is None:
        dialog = StartupDialog()
        if dialog.exec() != QDialog.Accepted:
            sys.exit(0)
        args.spectral_cube_filename = dialog.cube_filename()
        args.wavelength_filename = dialog.wavelength_filename()
        extra_filename = dialog.extra_filename()
        args.extra_filenames = [extra_filename] if extra_filename else []
        args.output_dir = dialog.output_dir() or args.output_dir

    output_dir = args.output_dir or new_session_dir_name()
    # Checked before the loggers below create (empty) logs in the folder,
    # which would otherwise make every folder look previously used.
    output_dir_was_used = is_previously_used_output_dir(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    geo = GeoDataset(args.spectral_cube_filename, args.wavelength_filename)
    gps_logger = GpsCsvLogger(os.path.join(output_dir, "gps_log.csv"))
    spectrum_logger = SpectrumCsvLogger(
        os.path.join(output_dir, "spectrum_log.csv"), geo.wavelength_nm, geo.cube_path)

    initial_panel_configs = build_initial_panel_configs(
        args.spectral_cube_filename, args.extra_filenames)

    gps_listener = build_gps_listener(args)
    window = MainWindow(geo, initial_panel_configs, gps_listener, gps_logger, spectrum_logger)
    window.show()

    def confirm_output_dir_then_start_gps():
        # Asked once the main window is up (rather than before the slow
        # data load), and before GPS starts so no fixes land in a previous
        # session's logs while the user is deciding.
        if output_dir_was_used:
            chosen_dir = confirm_output_dir(output_dir, parent=window)
            if chosen_dir is None:
                window.close()
                return
            if os.path.abspath(chosen_dir) != os.path.abspath(output_dir):
                window.switch_output_dir(chosen_dir)
        gps_listener.start()

    QTimer.singleShot(0, confirm_output_dir_then_start_gps)

    exit_code = app.exec()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
