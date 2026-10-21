from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)


class _FileRow(QWidget):
    """A labeled file picker: a read-only path field + Browse button,
    matching the pattern used in open_files_dialog.py."""

    def __init__(self, label, placeholder, parent=None, bold=False):
        super().__init__(parent)
        self.path = None

        label_widget = QLabel(label)
        if bold:
            label_widget.setStyleSheet("font-weight: bold;")

        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(placeholder)
        self.path_edit.editingFinished.connect(self._on_path_edited)

        browse_button = QPushButton("Browse...")
        browse_button.clicked.connect(self._on_browse)

        layout = QHBoxLayout(self)
        layout.addWidget(label_widget)
        layout.addWidget(self.path_edit, 1)
        layout.addWidget(browse_button)

    def _browse_dialog(self):
        return QFileDialog.getOpenFileName(self, "Select file")

    def _on_browse(self):
        path, _ = self._browse_dialog()
        if not path:
            return
        self.path = path
        self.path_edit.setText(path)

    def _on_path_edited(self):
        path = self.path_edit.text().strip().strip('"').strip("'")
        self.path_edit.setText(path)
        self.path = path or None


class _DirectoryRow(_FileRow):
    """Like _FileRow, but browses for a directory instead of a file."""

    def _browse_dialog(self):
        path = QFileDialog.getExistingDirectory(self, "Select directory")
        return path, None


class StartupDialog(QDialog):
    """Shown when the app is launched with no CLI arguments: collects the
    one required spectral data cube (used for GPS hover and spectrum
    capture) plus optional georeferencing/wavelength/extra-display/
    output-dir files, so GeoDataset has something to work from before the
    main window appears."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("GPS Spectrum Viewer -- Select Files")

        self.cube_row = _FileRow(
            "Spectral data cube (required, used for hover & save spectrum):",
            "GeoTIFF or AVIRIS/EMIT-DAAC netCDF4 file", bold=True)
        self.georef_row = _FileRow(
            "Georeferencing file (optional):",
            "Only needed if a different file should define the map grid "
            "(defaults to the cube's own georeferencing)")
        self.wavelength_row = _FileRow(
            "Wavelength file (optional):",
            "(.npy) -- only needed if the spectral cube has no embedded wavelengths")
        self.extra_row = _FileRow(
            "Additional display file (optional):",
            "e.g. a single-band image to show alongside the cube")
        self.output_dir_row = _DirectoryRow(
            "Output directory (optional):",
            "defaults to ./session_<timestamp>/")

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.cube_row)
        layout.addWidget(self.georef_row)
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

    def georef_filename(self):
        return self.georef_row.path

    def wavelength_filename(self):
        return self.wavelength_row.path

    def extra_filename(self):
        return self.extra_row.path

    def output_dir(self):
        return self.output_dir_row.path
