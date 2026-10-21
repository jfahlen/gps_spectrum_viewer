from PySide6.QtWidgets import QDialogButtonBox, QMessageBox, QVBoxLayout, QDialog

from path_picker import DirectoryRow, FileRow


class StartupDialog(QDialog):
    """Shown when the app is launched with no CLI arguments: collects the
    one required spectral data cube (used for GPS hover and spectrum
    capture) plus optional georeferencing/wavelength/extra-display/
    output-dir files, so GeoDataset has something to work from before the
    main window appears."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("GPS Spectrum Viewer -- Select Files")

        self.cube_row = FileRow(
            "Spectral data cube (required, used for hover & save spectrum):",
            "GeoTIFF or AVIRIS/EMIT-DAAC netCDF4 file", bold=True)
        self.georef_row = FileRow(
            "Georeferencing file (optional):",
            "Only needed if a different file should define the map grid "
            "(defaults to the cube's own georeferencing)")
        self.wavelength_row = FileRow(
            "Wavelength file (optional):",
            "(.npy) -- only needed if the spectral cube has no embedded wavelengths")
        self.extra_row = FileRow(
            "Additional display file (optional):",
            "e.g. a single-band image to show alongside the cube")
        self.output_dir_row = DirectoryRow(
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
