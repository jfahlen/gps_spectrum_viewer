import os

import numpy as np
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)

import image_source
from panel_config import BASEMAP, NULL, PanelConfig, RGB, SINGLE, UNIT_INDEX, UNIT_WAVELENGTH
from path_picker import DirectoryRow

# A folder is considered "previously used" (as a session output directory)
# if it already has either log file in it.
SESSION_LOG_FILENAMES = ("gps_log.csv", "spectrum_log.csv")

TYPE_LABELS = {
    "Single Image": SINGLE,
    "RGB": RGB,
    "Basemap": BASEMAP,
    "Null": NULL,
}
KIND_TO_LABEL = {kind: label for label, kind in TYPE_LABELS.items()}


class _PanelRow(QWidget):
    """One row of the Open Files dialog: a file picker, a type selector,
    and (RGB only) band pickers in either index or wavelength units."""

    def __init__(self, title, wavelength_nm, parent=None):
        super().__init__(parent)
        self.base_title = title
        self.wavelength_nm = wavelength_nm
        self.path = None
        self.is_spectrum_source = False

        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("(no file) -- type, paste, or Browse...")
        self.path_edit.editingFinished.connect(self._on_path_edited)

        self.browse_button = QPushButton("Browse...")
        self.browse_button.clicked.connect(self._on_browse)

        self.type_combo = QComboBox()
        self.type_combo.addItems(list(TYPE_LABELS.keys()))
        self.type_combo.currentTextChanged.connect(self._on_type_changed)

        self.unit_combo = QComboBox()
        self.unit_combo.addItems(["Index", "Wavelength (nm)"])
        self.unit_combo.currentTextChanged.connect(self._on_unit_changed)

        self.index_spins = [QSpinBox() for _ in range(3)]
        for spin, default in zip(self.index_spins, (1, 2, 3)):
            spin.setRange(1, 9999)
            spin.setValue(default)

        self.wavelength_spins = [QDoubleSpinBox() for _ in range(3)]
        self.resolved_labels = [QLabel() for _ in range(3)]
        wl_min, wl_max = self._wavelength_range()
        for spin in self.wavelength_spins:
            spin.setRange(wl_min, wl_max)
            spin.setDecimals(1)
            spin.setSuffix(" nm")
            spin.valueChanged.connect(self._update_resolved_labels)

        self.rgb_controls = QWidget()
        rgb_layout = QHBoxLayout(self.rgb_controls)
        rgb_layout.setContentsMargins(0, 0, 0, 0)
        rgb_layout.addWidget(QLabel("Units:"))
        rgb_layout.addWidget(self.unit_combo)
        for name, index_spin, wl_spin, resolved_label in zip(
                ("R", "G", "B"), self.index_spins, self.wavelength_spins, self.resolved_labels):
            rgb_layout.addWidget(QLabel(name + ":"))
            rgb_layout.addWidget(index_spin)
            rgb_layout.addWidget(wl_spin)
            rgb_layout.addWidget(resolved_label)

        # Single Image gets its own band selector (unit + one spinbox),
        # independent of the RGB controls above.
        self.single_unit_combo = QComboBox()
        self.single_unit_combo.addItems(["Index", "Wavelength (nm)"])
        self.single_unit_combo.currentTextChanged.connect(self._on_single_unit_changed)

        self.single_index_spin = QSpinBox()
        self.single_index_spin.setRange(1, 9999)
        self.single_index_spin.setValue(1)

        self.single_wavelength_spin = QDoubleSpinBox()
        self.single_wavelength_spin.setRange(wl_min, wl_max)
        self.single_wavelength_spin.setDecimals(1)
        self.single_wavelength_spin.setSuffix(" nm")
        self.single_wavelength_spin.valueChanged.connect(self._update_single_resolved_label)

        self.single_resolved_label = QLabel()

        self.single_controls = QWidget()
        single_layout = QHBoxLayout(self.single_controls)
        single_layout.setContentsMargins(0, 0, 0, 0)
        single_layout.addWidget(QLabel("Band:"))
        single_layout.addWidget(self.single_unit_combo)
        single_layout.addWidget(self.single_index_spin)
        single_layout.addWidget(self.single_wavelength_spin)
        single_layout.addWidget(self.single_resolved_label)

        self.title_label = QLabel(title)

        outer = QHBoxLayout(self)
        outer.addWidget(self.title_label)
        outer.addWidget(self.path_edit, 1)
        outer.addWidget(self.browse_button)
        outer.addWidget(self.type_combo)
        outer.addWidget(self.single_controls)
        outer.addWidget(self.rgb_controls)

        self._on_type_changed(self.type_combo.currentText())
        self._on_unit_changed(self.unit_combo.currentText())
        self._on_single_unit_changed(self.single_unit_combo.currentText())

    def _effective_wavelength_nm(self):
        """A file's own embedded wavelengths (e.g. a netCDF4 cube) take
        priority over the session-wide wavelength array passed to this
        dialog, since a row's file may be a different sensor/product."""
        if self.path:
            own = image_source.try_read_wavelengths(self.path)
            if own is not None:
                return own
        return self.wavelength_nm

    def _wavelength_range(self):
        wavelength_nm = self._effective_wavelength_nm()
        if wavelength_nm is not None and len(wavelength_nm):
            return float(wavelength_nm.min()), float(wavelength_nm.max())
        return 0.0, 10000.0

    def _on_browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select file")
        if not path:
            return
        self.path = path
        self.path_edit.setText(path)
        self._probe_band_count(path)

    def _on_path_edited(self):
        # Strip whitespace and matching surrounding quotes, since pasting a
        # path from some file managers / terminals includes them.
        path = self.path_edit.text().strip().strip('"').strip("'")
        self.path_edit.setText(path)
        self.path = path or None
        if self.path:
            self._probe_band_count(self.path)

    def _probe_band_count(self, path):
        try:
            count = image_source.probe_band_count(path)
        except Exception:
            return
        for spin in self.index_spins:
            spin.setRange(1, max(count, 1))
        self.single_index_spin.setRange(1, max(count, 1))

        # A newly chosen file may carry its own wavelengths (e.g. netCDF4)
        # that differ from the session-wide range -- refresh the wavelength
        # spinboxes' bounds and resolved-band previews to match.
        wl_min, wl_max = self._wavelength_range()
        for spin in self.wavelength_spins:
            spin.setRange(wl_min, wl_max)
        self.single_wavelength_spin.setRange(wl_min, wl_max)
        self._update_resolved_labels()
        self._update_single_resolved_label()

    def _on_type_changed(self, label):
        kind = TYPE_LABELS[label]
        needs_file = kind in (SINGLE, RGB)
        self.path_edit.setEnabled(needs_file)
        self.browse_button.setEnabled(needs_file)
        self.rgb_controls.setVisible(kind == RGB)
        self.single_controls.setVisible(kind == SINGLE)

    def _on_unit_changed(self, label):
        is_wavelength = label.startswith("Wavelength")
        for index_spin, wl_spin, resolved_label in zip(
                self.index_spins, self.wavelength_spins, self.resolved_labels):
            index_spin.setVisible(not is_wavelength)
            wl_spin.setVisible(is_wavelength)
            resolved_label.setVisible(is_wavelength)
        if is_wavelength:
            self._update_resolved_labels()

    def _on_single_unit_changed(self, label):
        is_wavelength = label.startswith("Wavelength")
        self.single_index_spin.setVisible(not is_wavelength)
        self.single_wavelength_spin.setVisible(is_wavelength)
        self.single_resolved_label.setVisible(is_wavelength)
        if is_wavelength:
            self._update_single_resolved_label()

    def _update_resolved_labels(self):
        wavelength_nm = self._effective_wavelength_nm()
        if wavelength_nm is None or len(wavelength_nm) == 0:
            return
        for wl_spin, resolved_label in zip(self.wavelength_spins, self.resolved_labels):
            band_index = image_source.resolve_band_index(
                wl_spin.value(), UNIT_WAVELENGTH, wavelength_nm)
            resolved_label.setText(f"(band {band_index})")

    def _update_single_resolved_label(self):
        wavelength_nm = self._effective_wavelength_nm()
        if wavelength_nm is None or len(wavelength_nm) == 0:
            return
        band_index = image_source.resolve_band_index(
            self.single_wavelength_spin.value(), UNIT_WAVELENGTH, wavelength_nm)
        self.single_resolved_label.setText(f"(band {band_index})")

    def _update_title_label(self):
        if self.is_spectrum_source:
            self.title_label.setText(f"{self.base_title} (spectral data cube — used for hover & save spectrum)")
            self.title_label.setStyleSheet("font-weight: bold;")
        else:
            self.title_label.setText(self.base_title)
            self.title_label.setStyleSheet("")

    def set_config(self, config):
        self.path = config.path
        self.is_spectrum_source = config.is_spectrum_source
        self._update_title_label()
        self.path_edit.setText(config.path or "")
        self.type_combo.setCurrentText(KIND_TO_LABEL.get(config.kind, "Null"))
        if config.path:
            self._probe_band_count(config.path)
        if config.kind == RGB and config.bands:
            self.unit_combo.setCurrentText(
                "Wavelength (nm)" if config.band_unit == UNIT_WAVELENGTH else "Index")
            spins = self.wavelength_spins if config.band_unit == UNIT_WAVELENGTH else self.index_spins
            for spin, value in zip(spins, config.bands):
                spin.setValue(value)
        if config.kind == SINGLE and config.single_band is not None:
            self.single_unit_combo.setCurrentText(
                "Wavelength (nm)" if config.band_unit == UNIT_WAVELENGTH else "Index")
            spin = (self.single_wavelength_spin if config.band_unit == UNIT_WAVELENGTH
                    else self.single_index_spin)
            spin.setValue(config.single_band)
        self._on_type_changed(self.type_combo.currentText())
        self._on_unit_changed(self.unit_combo.currentText())
        self._on_single_unit_changed(self.single_unit_combo.currentText())

    def validate(self):
        """Opens the chosen file (if any) and checks the resolved band
        selection(s) are actually in bounds. Returns an error message
        string, or None if the row is fine."""
        kind = TYPE_LABELS[self.type_combo.currentText()]
        if kind not in (SINGLE, RGB) or not self.path:
            return None

        try:
            count = image_source.probe_band_count(self.path)
        except Exception as e:
            return f"{os.path.basename(self.path)}: could not open file ({e})"

        if kind == SINGLE:
            unit = UNIT_WAVELENGTH if self.single_unit_combo.currentText().startswith("Wavelength") else UNIT_INDEX
            value = (self.single_wavelength_spin.value() if unit == UNIT_WAVELENGTH
                     else self.single_index_spin.value())
            band = image_source.resolve_band_index(value, unit, self._effective_wavelength_nm())
            if not (1 <= band <= count):
                return (f"{os.path.basename(self.path)}: band {band} is out of bounds "
                        f"(file has {count} band{'s' if count != 1 else ''}, valid range is 1-{count})")

        return None

    def get_config(self):
        kind = TYPE_LABELS[self.type_combo.currentText()]
        if kind in (SINGLE, RGB) and not self.path:
            kind = NULL  # "if no file is selected, show no image"

        if kind == RGB:
            is_wavelength = self.unit_combo.currentText().startswith("Wavelength")
            if is_wavelength:
                config = PanelConfig(
                    kind=RGB, path=self.path, band_unit=UNIT_WAVELENGTH,
                    bands=tuple(spin.value() for spin in self.wavelength_spins))
            else:
                config = PanelConfig(
                    kind=RGB, path=self.path, band_unit=UNIT_INDEX,
                    bands=tuple(spin.value() for spin in self.index_spins))
        elif kind == SINGLE:
            is_wavelength = self.single_unit_combo.currentText().startswith("Wavelength")
            if is_wavelength:
                config = PanelConfig(
                    kind=SINGLE, path=self.path, band_unit=UNIT_WAVELENGTH,
                    single_band=self.single_wavelength_spin.value())
            else:
                config = PanelConfig(
                    kind=SINGLE, path=self.path, band_unit=UNIT_INDEX,
                    single_band=self.single_index_spin.value())
        else:
            config = PanelConfig(kind=kind)

        config.is_spectrum_source = self.is_spectrum_source
        return config


def is_previously_used_output_dir(path):
    """True if `path` already has a gps_log.csv or spectrum_log.csv in it
    -- i.e. it's an existing session's output folder, not a fresh one."""
    return any(os.path.exists(os.path.join(path, name)) for name in SESSION_LOG_FILENAMES)


class OpenFilesDialog(QDialog):
    """Up to 4 rows letting the user pick a file + display type (Single
    Image / RGB / Basemap / Null) for each of the display panels, plus a
    row for changing the session's output directory (where gps_log.csv/
    spectrum_log.csv are written)."""

    def __init__(self, configs, wavelength_nm, current_output_dir=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Open Files")
        self._current_output_dir = current_output_dir

        layout = QVBoxLayout(self)
        self.rows = []
        for i in range(4):
            row = _PanelRow(f"Window {i + 1}:", wavelength_nm)
            if i < len(configs):
                row.set_config(configs[i])
            layout.addWidget(row)
            self.rows.append(row)

        self.output_dir_row = DirectoryRow(
            "Output directory:", "Where gps_log.csv and spectrum_log.csv are written")
        if current_output_dir:
            self.output_dir_row.set_path(current_output_dir)
        layout.addWidget(self.output_dir_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        # Open each chosen file and check the resolved band selection(s)
        # are in bounds before closing. On failure, show the error and stay
        # open (rather than closing with an invalid configuration) so the
        # user can fix the selection.
        for i, row in enumerate(self.rows):
            error = row.validate()
            if error is not None:
                QMessageBox.critical(self, "Invalid band selection", f"Window {i + 1}: {error}")
                return

        output_dir = self.output_dir_row.path
        output_dir_changed = output_dir and os.path.abspath(output_dir) != (
            os.path.abspath(self._current_output_dir) if self._current_output_dir else None)
        if output_dir_changed and is_previously_used_output_dir(output_dir):
            answer = QMessageBox.warning(
                self, "Output directory already used",
                f"{output_dir!r} already contains session logs "
                f"(gps_log.csv / spectrum_log.csv).\n\n"
                f"Continuing will append to those existing logs. Continue?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return

        super().accept()

    def get_configs(self):
        return [row.get_config() for row in self.rows]

    def get_output_dir(self):
        return self.output_dir_row.path
