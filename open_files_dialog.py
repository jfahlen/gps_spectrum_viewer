import os

from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

import image_source
from panel_config import (
    BASEMAP, DEFAULT_RGB_WAVELENGTHS_NM, NULL, PanelConfig, RGB, SINGLE, UNIT_INDEX,
    UNIT_WAVELENGTH,
)
from path_picker import DirectoryRow
from recording import is_previously_used_output_dir

TYPE_LABELS = {
    "Empty": NULL,
    "RGB composite": RGB,
    "Single band": SINGLE,
    "Satellite basemap": BASEMAP,
}
KIND_TO_LABEL = {kind: label for label, kind in TYPE_LABELS.items()}

UNIT_LABELS = {"Band #": UNIT_INDEX, "Wavelength": UNIT_WAVELENGTH}
UNIT_TO_LABEL = {unit: label for label, unit in UNIT_LABELS.items()}

# Shown in place of the file picker for panel types that don't take a file.
NO_FILE_NOTES = {
    BASEMAP: "Satellite imagery, downloaded automatically for the current view",
    NULL: "Panel not shown",
}

GRID_COLUMNS = ("Panel", "Show", "File", "", "Bands by")
BAND_COLUMN = 4


def _retain_size_when_hidden(widget):
    """Keeps a hidden widget's space reserved in its layout, so showing/
    hiding controls never shifts or resizes anything else."""
    policy = widget.sizePolicy()
    policy.setRetainSizeWhenHidden(True)
    widget.setSizePolicy(policy)
    return widget


class _BandSlot(QWidget):
    """One band selector: an optional R/G/B letter, a band-number and a
    wavelength spinbox stacked in the same spot (only the current unit's is
    shown), and a gray note with what the selection resolves to in the
    other unit. Every part has a fixed size, so switching units or changing
    values never moves anything."""

    def __init__(self, letter, default_band, default_wavelength, parent=None):
        super().__init__(parent)

        self.index_spin = QSpinBox()
        self.index_spin.setRange(1, 9999)
        self.index_spin.setValue(default_band)

        self.wavelength_spin = QDoubleSpinBox()
        self.wavelength_spin.setDecimals(1)
        self.wavelength_spin.setSuffix(" nm")
        # Set before the value, or QDoubleSpinBox's 0-99.99 default range
        # would clamp it; set_file_info narrows this per file.
        self.wavelength_spin.setRange(0.0, 10000.0)
        if default_wavelength is not None:
            self.wavelength_spin.setValue(default_wavelength)

        # A QStackedWidget sizes itself to its largest page, so both
        # spinboxes occupy exactly the same space.
        self.stack = QStackedWidget()
        self.stack.addWidget(self.index_spin)
        self.stack.addWidget(self.wavelength_spin)
        self.stack.setFixedWidth(max(
            self.index_spin.sizeHint().width(), self.wavelength_spin.sizeHint().width()))

        letter_label = QLabel(letter)
        letter_label.setStyleSheet("font-weight: bold;")
        metrics = QFontMetrics(letter_label.font())
        letter_label.setFixedWidth(metrics.horizontalAdvance("W"))

        self.resolved_label = QLabel()
        self.resolved_label.setStyleSheet("color: gray;")
        self.resolved_label.setFixedWidth(max(
            metrics.horizontalAdvance(text) for text in ("(9999.9 nm)", "(band 9999)", "(out of range)")))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(letter_label)
        layout.addWidget(self.stack)
        layout.addWidget(self.resolved_label)


class _BandPicker:
    """One unit selector (band number or wavelength) shared by one or more
    _BandSlots (1 for Single band, R/G/B for RGB). Each slot shows what the
    other unit resolves to -- the band's wavelength when picking by number,
    or the nearest band's number when picking by wavelength. Placed directly
    into the dialog's grid (unit column, then one column per slot), so every
    row's band controls line up."""

    def __init__(self, slot_letters, default_bands, default_wavelengths_nm=None):
        self._wavelength_nm = None
        # The unit the spinboxes were last showing, so a unit switch knows
        # which set of values to convert from.
        self._shown_unit = None

        self.unit_combo = _retain_size_when_hidden(QComboBox())
        self.unit_combo.addItems(list(UNIT_LABELS.keys()))
        self.unit_combo.setToolTip(
            "Pick bands by 1-based band number, or by wavelength (the nearest "
            "band is used)")
        self.unit_combo.currentTextChanged.connect(self._on_unit_changed)

        default_wavelengths_nm = default_wavelengths_nm or [None] * len(slot_letters)
        self.slots = [
            _retain_size_when_hidden(_BandSlot(letter, band, wavelength))
            for letter, band, wavelength in zip(slot_letters, default_bands, default_wavelengths_nm)]
        for slot in self.slots:
            slot.index_spin.valueChanged.connect(self._update_resolved_labels)
            slot.wavelength_spin.valueChanged.connect(self._update_resolved_labels)
        self.index_spins = [slot.index_spin for slot in self.slots]
        self.wavelength_spins = [slot.wavelength_spin for slot in self.slots]
        self.resolved_labels = [slot.resolved_label for slot in self.slots]

        if default_wavelengths_nm[0] is not None:
            self.unit_combo.setCurrentText(UNIT_TO_LABEL[UNIT_WAVELENGTH])
        self._on_unit_changed(self.unit_combo.currentText())

    def add_to_grid(self, grid, row, first_column):
        grid.addWidget(self.unit_combo, row, first_column)
        for i, slot in enumerate(self.slots):
            grid.addWidget(slot, row, first_column + 1 + i)

    def setVisible(self, visible):
        self.unit_combo.setVisible(visible)
        for slot in self.slots:
            slot.setVisible(visible)

    def unit(self):
        return UNIT_LABELS[self.unit_combo.currentText()]

    def values(self):
        spins = self.wavelength_spins if self.unit() == UNIT_WAVELENGTH else self.index_spins
        return tuple(spin.value() for spin in spins)

    def set_values(self, unit, values):
        self.unit_combo.setCurrentText(UNIT_TO_LABEL[unit])
        spins = self.wavelength_spins if unit == UNIT_WAVELENGTH else self.index_spins
        for spin, value in zip(spins, values):
            spin.setValue(value)

    def set_file_info(self, band_count, wavelength_nm):
        """Bounds the spinboxes to what the chosen file actually has."""
        self._wavelength_nm = wavelength_nm if wavelength_nm is not None and len(wavelength_nm) else None
        for spin in self.index_spins:
            spin.setRange(1, max(band_count or 9999, 1))
        if self._wavelength_nm is not None:
            wl_min, wl_max = float(self._wavelength_nm.min()), float(self._wavelength_nm.max())
        else:
            wl_min, wl_max = 0.0, 10000.0
        for spin in self.wavelength_spins:
            spin.setRange(wl_min, wl_max)
        # Wavelength picking is meaningless without a wavelength array.
        self.unit_combo.model().item(1).setEnabled(self._wavelength_nm is not None)
        if self._wavelength_nm is None and self.unit() == UNIT_WAVELENGTH:
            self.unit_combo.setCurrentText(UNIT_TO_LABEL[UNIT_INDEX])
        self._update_resolved_labels()

    def resolved_bands(self):
        return [image_source.resolve_band_index(value, self.unit(), self._wavelength_nm)
                for value in self.values()]

    def _on_unit_changed(self, _label):
        self._convert_from(self._shown_unit)
        self._shown_unit = self.unit()
        page = 1 if self.unit() == UNIT_WAVELENGTH else 0
        for slot in self.slots:
            slot.stack.setCurrentIndex(page)
        self._update_resolved_labels()

    def _convert_from(self, old_unit):
        """Carries the current selection over to the newly chosen unit, so
        e.g. switching 641 nm to Band # shows the band nearest 641 nm rather
        than whatever band number was last entered."""
        new_unit = self.unit()
        if old_unit is None or old_unit == new_unit or self._wavelength_nm is None:
            return
        for index_spin, wavelength_spin in zip(self.index_spins, self.wavelength_spins):
            if new_unit == UNIT_INDEX:
                index_spin.setValue(image_source.resolve_band_index(
                    wavelength_spin.value(), UNIT_WAVELENGTH, self._wavelength_nm))
            elif index_spin.value() <= len(self._wavelength_nm):
                wavelength_spin.setValue(float(self._wavelength_nm[index_spin.value() - 1]))

    def _update_resolved_labels(self):
        is_wavelength = self.unit() == UNIT_WAVELENGTH
        for index_spin, wavelength_spin, label in zip(
                self.index_spins, self.wavelength_spins, self.resolved_labels):
            if self._wavelength_nm is None:
                label.setText("")
            elif is_wavelength:
                band = image_source.resolve_band_index(
                    wavelength_spin.value(), UNIT_WAVELENGTH, self._wavelength_nm)
                label.setText(f"(band {band})")
            elif index_spin.value() <= len(self._wavelength_nm):
                label.setText(f"({self._wavelength_nm[index_spin.value() - 1]:.1f} nm)")
            else:
                label.setText("(out of range)")


class _PanelRow:
    """One row of the Open Files grid: what the panel shows, the file it
    reads (for image types), and its band selection."""

    def __init__(self, number, wavelength_nm):
        self.number = number
        self.wavelength_nm = wavelength_nm
        self.path = None
        self.is_spectrum_source = False

        self.title_label = QLabel(f"Panel {number}")

        self.type_combo = QComboBox()
        self.type_combo.addItems(list(TYPE_LABELS.keys()))
        self.type_combo.currentTextChanged.connect(self._on_type_changed)

        self.path_edit = _retain_size_when_hidden(QLineEdit())
        self.path_edit.setPlaceholderText("Type or paste a path, or click Browse...")
        self.path_edit.setMinimumWidth(320)
        self.path_edit.editingFinished.connect(self._on_path_edited)

        self.browse_button = _retain_size_when_hidden(QPushButton("Browse..."))
        self.browse_button.clicked.connect(self._on_browse)

        self.no_file_note = _retain_size_when_hidden(QLabel())
        self.no_file_note.setStyleSheet("color: gray; font-style: italic;")

        # Single band reuses the R column's position, so all rows' first band
        # selectors line up.
        self.single_picker = _BandPicker([""], [1])
        self.rgb_picker = _BandPicker(["R", "G", "B"], [1, 2, 3], DEFAULT_RGB_WAVELENGTHS_NM)

        self._refresh_file_info()
        self._on_type_changed(self.type_combo.currentText())

    def add_to_grid(self, grid, row):
        grid.addWidget(self.title_label, row, 0)
        grid.addWidget(self.type_combo, row, 1)
        grid.addWidget(self.path_edit, row, 2)
        grid.addWidget(self.browse_button, row, 3)
        grid.addWidget(self.no_file_note, row, 2, 1, 2)
        self.single_picker.add_to_grid(grid, row, BAND_COLUMN)
        self.rgb_picker.add_to_grid(grid, row, BAND_COLUMN)

    def kind(self):
        return TYPE_LABELS[self.type_combo.currentText()]

    def _effective_wavelength_nm(self):
        """A file's own embedded wavelengths (e.g. a netCDF4 cube) take
        priority over the session-wide wavelength array passed to this
        dialog, since a row's file may be a different sensor/product."""
        if self.path:
            own = image_source.try_read_wavelengths(self.path)
            if own is not None:
                return own
        return self.wavelength_nm

    def _on_browse(self):
        start_dir = os.path.dirname(self.path) if self.path else ""
        path, _ = QFileDialog.getOpenFileName(
            self.browse_button, f"Select file for Panel {self.number}", start_dir,
            "Images (*.tif *.tiff *.nc *.nc4 *.netcdf *.img *.dat);;All files (*)")
        if path:
            self._set_path(path)

    def _on_path_edited(self):
        # Strip whitespace and matching surrounding quotes, since pasting a
        # path from some file managers / terminals includes them.
        path = self.path_edit.text().strip().strip('"').strip("'")
        if (path or None) != self.path:
            self._set_path(path or None)
        else:
            self.path_edit.setText(path)

    def _set_path(self, path):
        self.path = path
        self.path_edit.setText(path or "")
        self._refresh_file_info()

    def _refresh_file_info(self):
        band_count = None
        if self.path:
            try:
                band_count = image_source.probe_band_count(self.path)
            except Exception:
                pass
        wavelength_nm = self._effective_wavelength_nm()
        self.single_picker.set_file_info(band_count, wavelength_nm)
        self.rgb_picker.set_file_info(band_count, wavelength_nm)
        self.path_edit.setToolTip(
            f"{band_count} band{'s' if band_count != 1 else ''}" if band_count else "")

    def _on_type_changed(self, _label):
        kind = self.kind()
        needs_file = kind in (SINGLE, RGB)
        self.path_edit.setVisible(needs_file)
        self.browse_button.setVisible(needs_file)
        self.no_file_note.setVisible(not needs_file)
        self.no_file_note.setText(NO_FILE_NOTES.get(kind, ""))
        self.single_picker.setVisible(kind == SINGLE)
        self.rgb_picker.setVisible(kind == RGB)
        self.title_label.setEnabled(kind != NULL)

    def _update_title_label(self):
        if self.is_spectrum_source:
            self.title_label.setText(f"Panel {self.number} \N{BLACK STAR}")
            self.title_label.setToolTip(
                "Loaded with the spectral data cube at startup -- the file used "
                "for hover and Save Spectrum")
        else:
            self.title_label.setText(f"Panel {self.number}")
            self.title_label.setToolTip("")

    def set_config(self, config):
        self.is_spectrum_source = config.is_spectrum_source
        self._update_title_label()
        self.type_combo.setCurrentText(KIND_TO_LABEL.get(config.kind, KIND_TO_LABEL[NULL]))
        self._set_path(config.path)
        if config.kind == RGB and config.bands:
            self.rgb_picker.set_values(config.band_unit, config.bands)
        if config.kind == SINGLE and config.single_band is not None:
            self.single_picker.set_values(config.band_unit, [config.single_band])

    def validate(self):
        """Opens the chosen file (if any) and checks the resolved band
        selection(s) are actually in bounds. Returns an error message
        string, or None if the row is fine."""
        kind = self.kind()
        if kind not in (SINGLE, RGB) or not self.path:
            return None

        try:
            count = image_source.probe_band_count(self.path)
        except Exception as e:
            return f"{os.path.basename(self.path)}: could not open file ({e})"

        picker = self.single_picker if kind == SINGLE else self.rgb_picker
        for band in picker.resolved_bands():
            if not (1 <= band <= count):
                return (f"{os.path.basename(self.path)}: band {band} is out of bounds "
                        f"(file has {count} band{'s' if count != 1 else ''}, valid range is 1-{count})")

        return None

    def get_config(self):
        kind = self.kind()
        if kind in (SINGLE, RGB) and not self.path:
            kind = NULL  # "if no file is selected, show no image"

        if kind == RGB:
            config = PanelConfig(
                kind=RGB, path=self.path, band_unit=self.rgb_picker.unit(),
                bands=self.rgb_picker.values())
        elif kind == SINGLE:
            config = PanelConfig(
                kind=SINGLE, path=self.path, band_unit=self.single_picker.unit(),
                single_band=self.single_picker.values()[0])
        else:
            config = PanelConfig(kind=kind)

        config.is_spectrum_source = self.is_spectrum_source
        return config


class OpenFilesDialog(QDialog):
    """A grid of up to 4 display panels (shown left to right in the main
    window), each picking what to show (RGB composite / Single band /
    Satellite basemap / Empty) plus its file and bands, and a separate
    section for the session's output directory (where gps_log.csv/
    spectrum_log.csv are written)."""

    def __init__(self, configs, wavelength_nm, current_output_dir=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Open Files")
        self._current_output_dir = current_output_dir

        panels_box = QGroupBox("Display panels (left to right)")
        panels_layout = QVBoxLayout(panels_box)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(2, 1)
        for column, heading in enumerate(GRID_COLUMNS):
            header = QLabel(heading)
            header.setStyleSheet("font-weight: bold;")
            grid.addWidget(header, 0, column)

        self.rows = []
        for i in range(4):
            row = _PanelRow(i + 1, wavelength_nm)
            if i < len(configs):
                row.set_config(configs[i])
            row.add_to_grid(grid, i + 1)
            self.rows.append(row)
        panels_layout.addLayout(grid)

        if any(row.is_spectrum_source for row in self.rows):
            note = QLabel(
                "\N{BLACK STAR} Opened at startup as the spectral data cube. Hover and "
                "Save Spectrum always read from that cube, whatever the panels show.")
            note.setWordWrap(True)
            note.setStyleSheet("color: gray;")
            panels_layout.addWidget(note)

        output_box = QGroupBox("Session output (where this session's data is recorded)")
        output_layout = QVBoxLayout(output_box)
        output_note = QLabel(
            "Every GPS fix is logged to gps_log.csv, and every Save Spectrum "
            "capture to spectrum_log.csv, in this folder. Changing it switches "
            "recording to the new folder from now on (data already recorded "
            "stays where it is). A folder that already has these logs is "
            "appended to, not overwritten. Collection Display shows the data "
            "in this folder.")
        output_note.setWordWrap(True)
        output_note.setStyleSheet("color: gray;")
        self.output_dir_row = DirectoryRow(
            "Output folder:", "Folder for gps_log.csv and spectrum_log.csv")
        self.output_dir_row.layout().setContentsMargins(0, 0, 0, 0)
        if current_output_dir:
            self.output_dir_row.set_path(os.path.abspath(current_output_dir))
        output_layout.addWidget(output_note)
        output_layout.addWidget(self.output_dir_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(panels_box)
        layout.addWidget(output_box)
        layout.addWidget(buttons)

    def accept(self):
        # Open each chosen file and check the resolved band selection(s)
        # are in bounds before closing. On failure, show the error and stay
        # open (rather than closing with an invalid configuration) so the
        # user can fix the selection.
        for i, row in enumerate(self.rows):
            error = row.validate()
            if error is not None:
                QMessageBox.critical(self, "Invalid band selection", f"Panel {i + 1}: {error}")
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
