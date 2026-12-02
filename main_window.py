import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QDockWidget, QLabel, QMainWindow, QMessageBox, QToolBar

import collection_loader
from map_widget import MapPanel
from open_files_dialog import OpenFilesDialog
from recording import GpsCsvLogger, SpectrumCsvLogger
from save_spectrum_dialog import SaveSpectrumDialog
from spectrum_widget import SpectrumPanel


class MainWindow(QMainWindow):
    def __init__(self, geo_dataset, initial_panel_configs, gps_listener, gps_logger,
                 spectrum_logger, parent=None):
        super().__init__(parent)
        self.geo = geo_dataset
        self.gps_listener = gps_listener
        self.gps_logger = gps_logger
        self.spectrum_logger = spectrum_logger
        self.last_fix = None  # (lat, lon, row, col)
        self.collection_display_active = False
        self._display_stale = False  # live display missed a fix while paused

        self.setWindowTitle("GPS Spectrum Viewer")

        self.map_panel = MapPanel(self.geo, initial_panel_configs, self)
        self.setCentralWidget(self.map_panel)

        self.live_spectrum_panel = SpectrumPanel("Live (GPS) Spectrum", parent=self)
        live_dock = QDockWidget("Live Spectrum", self)
        live_dock.setWidget(self.live_spectrum_panel)
        self.addDockWidget(Qt.RightDockWidgetArea, live_dock)

        self.hover_spectrum_panel = SpectrumPanel(
            "Hover Spectrum", color="red", parent=self)
        hover_dock = QDockWidget("Hover Spectrum", self)
        hover_dock.setWidget(self.hover_spectrum_panel)
        self.addDockWidget(Qt.RightDockWidgetArea, hover_dock)

        # Panning/zooming either spectrum plot's x-axis (wavelength) should
        # move the other's too, but each keeps its own independent y-axis.
        self.hover_spectrum_panel.ax.sharex(self.live_spectrum_panel.ax)

        self._build_toolbar()

        self.map_panel.hover_pixel_changed.connect(self.on_hover_pixel_changed)
        self.map_panel.hover_cleared.connect(self.hover_spectrum_panel.clear)
        self.map_panel.collection_marker_clicked.connect(self.on_collection_marker_clicked)
        self.gps_listener.fix_received.connect(self.on_fix_received)
        self.gps_listener.status_changed.connect(self.status_label.setText)

        self._center_on_screen(1600, 900)

    def _build_toolbar(self):
        toolbar = QToolBar("Main", self)
        self.addToolBar(toolbar)

        toolbar_font = toolbar.font()
        toolbar_font.setPointSize(toolbar_font.pointSize() + 2)
        toolbar.setFont(toolbar_font)

        self.status_label = QLabel("No GPS fix yet")
        toolbar.addWidget(self.status_label)
        toolbar.addSeparator()

        self.save_spectrum_action = QAction("Save Spectrum + Notes", self)
        self.save_spectrum_action.setShortcut(QKeySequence("Ctrl+S"))
        self.save_spectrum_action.setEnabled(False)
        self.save_spectrum_action.triggered.connect(self.on_save_spectrum)
        toolbar.addAction(self.save_spectrum_action)

        toolbar.addSeparator()

        self.open_files_action = QAction("Open Files", self)
        self.open_files_action.triggered.connect(self.on_open_files)
        toolbar.addAction(self.open_files_action)

        toolbar.addSeparator()

        self.collection_display_action = QAction("Collection Display", self)
        self.collection_display_action.setCheckable(True)
        self.collection_display_action.toggled.connect(self.on_collection_display_toggled)
        toolbar.addAction(self.collection_display_action)

    def _center_on_screen(self, width, height):
        self.resize(width, height)
        screen_geometry = self.screen().availableGeometry() if self.screen() else None
        if screen_geometry is not None:
            self.move(screen_geometry.center() - self.rect().center())

    def on_fix_received(self, lat, lon, raw_message):
        row, col, x, y = self.geo.pixel_from_latlon(lat, lon)
        if not self.geo.in_bounds(row, col):
            if not self.collection_display_active:
                self.status_label.setText(
                    f"Fix outside dataset bounds: lat={lat:.6f}, lon={lon:.6f}")
            return

        # GPS logging and save-spectrum eligibility never pause, even while
        # Collection Display is reviewing past data -- only the live map/
        # spectrum/status display freezes.
        self.gps_logger.log(lat, lon, x, y, row, col)
        previous_fix = self.last_fix
        self.last_fix = (lat, lon, row, col)
        self.save_spectrum_action.setEnabled(True)

        if self.collection_display_active:
            self._display_stale = True
            return

        # The phone repeats fixes (and may expose the service twice); skip
        # redrawing when nothing visible changed.
        if previous_fix == self.last_fix and not self._display_stale:
            return
        self._display_stale = False

        self.map_panel.update_location(row, col, x, y)
        self.live_spectrum_panel.plot(self.geo.wavelength_nm, self.geo.spectrum_at(row, col))
        self.status_label.setText(f"Last fix: lat={lat:.6f}, lon={lon:.6f} (row={row}, col={col})")

    def on_hover_pixel_changed(self, row, col):
        self.hover_spectrum_panel.plot(self.geo.wavelength_nm, self.geo.spectrum_at(row, col))

    def on_save_spectrum(self):
        if self.last_fix is None:
            return
        lat, lon, row, col = self.last_fix

        capture_number = self.spectrum_logger.next_capture_number
        dialog = SaveSpectrumDialog(capture_number, lat, lon, row, col, parent=self)
        if dialog.exec() == SaveSpectrumDialog.Accepted:
            spectrum = self.geo.spectrum_at(row, col)
            self.spectrum_logger.log(lat, lon, row, col, dialog.notes(), spectrum)
            self.status_label.setText(f"Saved spectrum #{capture_number} at row={row}, col={col}")

    def on_open_files(self):
        current_output_dir = os.path.dirname(self.gps_logger.path)
        dialog = OpenFilesDialog(
            self.map_panel.current_configs(), self.geo.wavelength_nm,
            current_output_dir=current_output_dir, parent=self)
        if dialog.exec() == OpenFilesDialog.Accepted:
            self.map_panel.reconfigure(dialog.get_configs())

            new_output_dir = dialog.get_output_dir()
            if new_output_dir and os.path.abspath(new_output_dir) != os.path.abspath(current_output_dir):
                self.switch_output_dir(new_output_dir)

    def switch_output_dir(self, output_dir):
        """Closes the current session's log files and opens/creates
        gps_log.csv + spectrum_log.csv in `output_dir` instead. If that
        folder already has logs, GpsCsvLogger/SpectrumCsvLogger append to
        them and SpectrumCsvLogger resumes capture numbering from there --
        the same behavior as pointing --output-dir at an existing session."""
        try:
            os.makedirs(output_dir, exist_ok=True)
            new_gps_logger = GpsCsvLogger(os.path.join(output_dir, "gps_log.csv"))
            new_spectrum_logger = SpectrumCsvLogger(
                os.path.join(output_dir, "spectrum_log.csv"), self.geo.wavelength_nm,
                self.geo.cube_path)
        except OSError as e:
            QMessageBox.critical(self, "Could not switch output directory", str(e))
            return

        self.gps_logger.close()
        self.spectrum_logger.close()
        self.gps_logger = new_gps_logger
        self.spectrum_logger = new_spectrum_logger
        self.status_label.setText(f"Output directory: {output_dir}")

    def on_collection_display_toggled(self, checked):
        self.collection_display_active = checked

        if checked:
            track = collection_loader.load_gps_track(self.gps_logger.path)
            points = collection_loader.load_spectrum_points(
                self.spectrum_logger.path, self.geo)
            self.map_panel.set_collection_mode(True, track, points)
            self.status_label.setText(
                f"Collection Display: {len(track)} GPS points, {len(points)} spectra")
        else:
            self.map_panel.set_collection_mode(False)
            self.hover_spectrum_panel.clear()
            self.status_label.setText("Collection Display off")

    def on_collection_marker_clicked(self, point):
        self.hover_spectrum_panel.plot(point["wavelength_nm"], point["spectrum"])
        self.hover_spectrum_panel.ax.set_title(
            f"Capture #{point['capture_number']} ({point['timestamp_utc']})")
        self.hover_spectrum_panel.canvas.draw_idle()

    def closeEvent(self, event):
        self.gps_listener.stop()
        self.map_panel.shutdown()
        self.gps_logger.close()
        self.spectrum_logger.close()
        super().closeEvent(event)
