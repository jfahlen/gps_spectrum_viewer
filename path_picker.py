from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget


class FileRow(QWidget):
    """A labeled file picker: a path field + Browse button. Emits
    path_changed(path) whenever the path is set interactively (browse, or
    the user editing the text field) -- not when prefilled via set_path()
    during initial setup."""

    path_changed = Signal(object)  # str or None

    def __init__(self, label, placeholder, parent=None, bold=False):
        super().__init__(parent)
        self.path = None

        self.label_widget = QLabel(label)
        if bold:
            self.label_widget.setStyleSheet("font-weight: bold;")

        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(placeholder)
        self.path_edit.editingFinished.connect(self._on_path_edited)

        self.browse_button = QPushButton("Browse...")
        self.browse_button.clicked.connect(self._on_browse)

        layout = QHBoxLayout(self)
        layout.addWidget(self.label_widget)
        layout.addWidget(self.path_edit, 1)
        layout.addWidget(self.browse_button)

    def _browse_dialog(self):
        return QFileDialog.getOpenFileName(self, "Select file")

    def _on_browse(self):
        path, _ = self._browse_dialog()
        if not path:
            return
        self.set_path(path, emit=True)

    def _on_path_edited(self):
        path = self.path_edit.text().strip().strip('"').strip("'")
        self.set_path(path or None, emit=True)

    def set_path(self, path, emit=False):
        self.path = path
        self.path_edit.setText(path or "")
        if emit:
            self.path_changed.emit(path)


class DirectoryRow(FileRow):
    """Like FileRow, but browses for a directory instead of a file. The
    native folder-browse dialog already provides a "create new folder"
    option on all major platforms, so no separate control is needed for
    that."""

    def _browse_dialog(self):
        path = QFileDialog.getExistingDirectory(self, "Select directory")
        return path, None
