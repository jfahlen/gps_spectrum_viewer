from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtWidgets import QVBoxLayout, QWidget

from plot_utils import shrink_toolbar_icons


class SpectrumPanel(QWidget):
    """A single embedded spectrum plot (wavelength vs. reflectance), with its
    own pan/zoom toolbar."""

    def __init__(self, title, color=None, parent=None):
        super().__init__(parent)
        self.color = color

        self.title = title

        self.figure = Figure(figsize=(5, 4))
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.ax = self.figure.subplots(1, 1)
        self._reset_axes_labels()
        self._has_plotted = False

        self.toolbar = NavigationToolbar2QT(self.canvas, self)
        shrink_toolbar_icons(self.toolbar)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas)

    def _reset_axes_labels(self):
        self.ax.set_title(self.title)
        self.ax.set_xlabel("Wavelength (nm)")
        self.ax.set_ylabel("Reflectance")
        self.ax.set_ylim(0, 1)

    def plot(self, wavelength_nm, spectrum):
        # Preserve the user's current pan/zoom across live updates (e.g. a
        # new GPS fix) instead of snapping back to the full view every time.
        xlim = self.ax.get_xlim() if self._has_plotted else None
        ylim = self.ax.get_ylim() if self._has_plotted else None

        self.ax.clear()
        self.ax.plot(wavelength_nm, spectrum, color=self.color)
        self._reset_axes_labels()

        if xlim is not None:
            self.ax.set_xlim(xlim)
            self.ax.set_ylim(ylim)
        self._has_plotted = True

        self.canvas.draw_idle()

    def clear(self):
        # Preserve the user's pan/zoom (same as plot()) so leaving and
        # re-entering the hover area doesn't reset it back to the default
        # (0, 1) view that ax.clear() would otherwise leave behind.
        xlim = self.ax.get_xlim() if self._has_plotted else None
        ylim = self.ax.get_ylim() if self._has_plotted else None

        self.ax.clear()
        self._reset_axes_labels()

        if xlim is not None:
            self.ax.set_xlim(xlim)
            self.ax.set_ylim(ylim)

        self.canvas.draw_idle()
