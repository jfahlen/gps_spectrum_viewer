import os
from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QVBoxLayout,
)

from path_picker import DirectoryRow, FileRow
from recording import describe_existing_logs, is_previously_used_output_dir


def new_session_dir_name():
    return f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def _keep_in_front(box, parent):
    """Makes sure `box` opens in front of `parent` and stays there. Without
    this, on macOS the main window can come to the front after the box has
    already opened (e.g. when the app is launched from a terminal and only
    becomes active once its window first appears), hiding the box behind it."""
    box.setWindowModality(Qt.ApplicationModal)
    box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    if parent is not None:
        parent.raise_()
        parent.activateWindow()
    # Runs once exec() has shown the box.
    QTimer.singleShot(0, lambda: (box.raise_(), box.activateWindow()))


def confirm_output_dir(output_dir, parent=None):
    """If `output_dir` already holds a previous session's logs, warns that
    this session would be appended to them and lets the user keep it or
    pick another folder. Repeats for any other already-used folder picked. Returns the folder to use,
    or None if the user chose to quit."""
    while is_previously_used_output_dir(output_dir):
        box = QMessageBox(QMessageBox.Warning, "Output folder already has session data",
                          f"The output folder\n\n    {os.path.abspath(output_dir)}\n\n"
                          "already contains logs from a previous session:\n\n    "
                          + "\n    ".join(describe_existing_logs(output_dir))
                          + "\n\nNew GPS fixes and saved spectra will be added to the end "
                          "of these files. Is that what you want?",
                          parent=parent)
        # All one role, so Qt keeps them in this order instead of
        # rearranging them per platform convention.
        append_button = box.addButton("Append to Existing Logs", QMessageBox.ActionRole)
        choose_button = box.addButton("Choose Another Folder...", QMessageBox.ActionRole)
        quit_button = box.addButton("Quit", QMessageBox.ActionRole)
        box.setDefaultButton(choose_button)
        box.setEscapeButton(quit_button)
        _keep_in_front(box, parent)
        box.exec()

        clicked = box.clickedButton()
        if clicked is append_button:
            return output_dir
        if clicked is choose_button:
            chosen = QFileDialog.getExistingDirectory(parent, "Select output folder")
            if chosen:
                output_dir = chosen
            continue
        return None  # Quit, or the dialog was closed
    return output_dir


class StartupDialog(QDialog):
    """Shown when the app is launched with no CLI arguments: collects the
    one required spectral data cube (used for GPS hover and spectrum
    capture) plus optional wavelength/extra-display files and the session
    output folder, so GeoDataset has something to work from before the
    main window appears."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("GPS Spectrum Viewer -- Select Files")

        self.cube_row = FileRow(
            "Spectral data cube (required, used for hover & save spectrum):",
            "GeoTIFF or AVIRIS/EMIT-DAAC netCDF4 file", bold=True)
        self.wavelength_row = FileRow(
            "Wavelength file (optional):",
            "(.npy) -- only needed if the spectral cube has no embedded wavelengths")
        self.extra_row = FileRow(
            "Additional display file (optional):",
            "e.g. a single-band image to show alongside the cube")
        self.output_dir_row = DirectoryRow(
            "Session output:",
            "Folder where GPS & spectrum logs are recorded")
        # Prefilled with the default, a new ./session_<timestamp>/, so the
        # user can see exactly where this session's data will go.
        self.output_dir_row.set_path(os.path.abspath(new_session_dir_name()))

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.cube_row)
        layout.addWidget(self.wavelength_row)
        layout.addWidget(self.extra_row)
        layout.addWidget(self.output_dir_row)
        layout.addWidget(buttons)

    def accept(self):
        if not self.cube_row.path:
            QMessageBox.critical(
                self, "Missing file",
                "A spectral data cube is required.")
            return
        super().accept()

    def cube_filename(self):
        return self.cube_row.path

    def wavelength_filename(self):
        return self.wavelength_row.path

    def extra_filename(self):
        return self.extra_row.path

    def output_dir(self):
        return self.output_dir_row.path
