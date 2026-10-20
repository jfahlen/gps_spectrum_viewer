import numpy as np
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

import image_source
from panel_config import BASEMAP, NULL, PanelConfig, RGB, SINGLE, UNIT_INDEX, UNIT_WAVELENGTH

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
        self.wavelength_nm = wavelength_nm
        self.path = None

        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlaceholderText("(no file)")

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

        outer = QHBoxLayout(self)
        outer.addWidget(QLabel(title))
        outer.addWidget(self.path_edit, 1)
        outer.addWidget(self.browse_button)
        outer.addWidget(self.type_combo)
        outer.addWidget(self.rgb_controls)

        self._on_type_changed(self.type_combo.currentText())
        self._on_unit_changed(self.unit_combo.currentText())

    def _wavelength_range(self):
        if self.wavelength_nm is not None and len(self.wavelength_nm):
            return float(self.wavelength_nm.min()), float(self.wavelength_nm.max())
        return 0.0, 10000.0

    def _on_browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select file")
        if not path:
            return
        self.path = path
        self.path_edit.setText(path)
        self._probe_band_count(path)

    def _probe_band_count(self, path):
        try:
            count = image_source.probe_band_count(path)
        except Exception:
            return
        for spin in self.index_spins:
            spin.setRange(1, max(count, 1))

    def _on_type_changed(self, label):
        kind = TYPE_LABELS[label]
        needs_file = kind in (SINGLE, RGB)
        self.path_edit.setEnabled(needs_file)
        self.browse_button.setEnabled(needs_file)
        self.rgb_controls.setVisible(kind == RGB)

    def _on_unit_changed(self, label):
        is_wavelength = label.startswith("Wavelength")
        for index_spin, wl_spin, resolved_label in zip(
                self.index_spins, self.wavelength_spins, self.resolved_labels):
            index_spin.setVisible(not is_wavelength)
            wl_spin.setVisible(is_wavelength)
            resolved_label.setVisible(is_wavelength)
        if is_wavelength:
            self._update_resolved_labels()

    def _update_resolved_labels(self):
        if self.wavelength_nm is None or len(self.wavelength_nm) == 0:
            return
        for wl_spin, resolved_label in zip(self.wavelength_spins, self.resolved_labels):
            band_index = int(np.argmin(np.abs(self.wavelength_nm - wl_spin.value()))) + 1
            resolved_label.setText(f"(band {band_index})")

    def set_config(self, config):
        self.path = config.path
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
        self._on_type_changed(self.type_combo.currentText())
        self._on_unit_changed(self.unit_combo.currentText())

    def get_config(self):
        kind = TYPE_LABELS[self.type_combo.currentText()]
        if kind in (SINGLE, RGB) and not self.path:
            kind = NULL  # "if no file is selected, show no image"

        if kind == RGB:
            is_wavelength = self.unit_combo.currentText().startswith("Wavelength")
            if is_wavelength:
                return PanelConfig(
                    kind=RGB, path=self.path, band_unit=UNIT_WAVELENGTH,
                    bands=tuple(spin.value() for spin in self.wavelength_spins))
            return PanelConfig(
                kind=RGB, path=self.path, band_unit=UNIT_INDEX,
                bands=tuple(spin.value() for spin in self.index_spins))

        if kind == SINGLE:
            return PanelConfig(kind=SINGLE, path=self.path)

        return PanelConfig(kind=kind)


class OpenFilesDialog(QDialog):
    """Up to 4 rows letting the user pick a file + display type (Single
    Image / RGB / Basemap / Null) for each of the display panels."""

    def __init__(self, configs, wavelength_nm, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Open Files")

        layout = QVBoxLayout(self)
        self.rows = []
        for i in range(4):
            row = _PanelRow(f"Window {i + 1}:", wavelength_nm)
            if i < len(configs):
                row.set_config(configs[i])
            layout.addWidget(row)
            self.rows.append(row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_configs(self):
        return [row.get_config() for row in self.rows]
