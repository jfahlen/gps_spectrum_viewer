from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QTextEdit, QVBoxLayout,
)


class SaveSpectrumDialog(QDialog):
    """Prompts for free-text notes before saving the current spectrum capture."""

    def __init__(self, capture_number, lat, lon, row, col, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Save Spectrum")

        number_label = QLabel(f"Spectrum #{capture_number}")
        number_label.setStyleSheet("font-weight: bold;")

        context_form = QFormLayout()
        context_form.addRow("Lat:", QLabel(f"{lat:.6f}"))
        context_form.addRow("Lon:", QLabel(f"{lon:.6f}"))
        context_form.addRow("Pixel (row, col):", QLabel(f"{row}, {col}"))

        self.notes_edit = QTextEdit()
        self.notes_edit.setPlaceholderText("Notes about this spectrum...")

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(number_label)
        layout.addLayout(context_form)
        layout.addWidget(QLabel("Notes:"))
        layout.addWidget(self.notes_edit)
        layout.addWidget(buttons)

    def notes(self):
        return self.notes_edit.toPlainText()
