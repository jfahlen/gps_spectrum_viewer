import numpy as np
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
        self.line = None
        # The line is 'animated' (excluded from normal draws) and blitted on
        # top of this cached snapshot of the axes/ticks/labels, so hover
        # updates don't re-render the whole figure. Refreshed by _on_draw.
        self._blit_background = None
        self.canvas.mpl_connect('draw_event', self._on_draw)
        self._wrap_savefig_to_include_line()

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
        # Updates the existing line in place rather than ax.clear() +
        # re-plotting: clearing rebuilds ticks/labels and resets the view,
        # which is far too slow to keep up with mouse-hover updates. This
        # also preserves the user's current pan/zoom across updates.
        if self.line is not None and np.array_equal(self.line.get_xdata(), wavelength_nm):
            self.line.set_ydata(spectrum)
            self.line.set_visible(True)
            self._blit_line()
            return

        if self.line is not None:
            self.line.remove()
        first_plot = not self._has_plotted
        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()
        self.line, = self.ax.plot(wavelength_nm, spectrum, color=self.color, animated=True)
        if first_plot:
            # Let the x-axis fit the wavelength range on the first plot.
            self.ax.relim()
            self.ax.autoscale_view(scaley=False)
        else:
            self.ax.set_xlim(xlim)
        self.ax.set_ylim(ylim)
        self._has_plotted = True

        self.canvas.draw_idle()

    def clear(self):
        # Hides the line rather than ax.clear(), so the user's pan/zoom
        # survives leaving and re-entering the hover area.
        if self.line is not None and self.line.get_visible():
            self.line.set_visible(False)
            self._blit_line()
        if self.ax.get_title() != self.title:
            self.ax.set_title(self.title)
            self.canvas.draw_idle()

    def _wrap_savefig_to_include_line(self):
        """matplotlib leaves animated artists out of savefig, so the
        toolbar's save button would otherwise export an empty plot."""
        original_savefig = self.figure.savefig

        def savefig(*args, **kwargs):
            if self.line is None:
                return original_savefig(*args, **kwargs)
            self.line.set_animated(False)
            try:
                return original_savefig(*args, **kwargs)
            finally:
                self.line.set_animated(True)
                self.canvas.draw_idle()

        self.figure.savefig = savefig

    def _on_draw(self, event):
        """After every full draw, snapshot the canvas (which excludes the
        animated line) for _blit_line to restore, then paint the line on
        top so it survives the redraw."""
        self._blit_background = self.canvas.copy_from_bbox(self.figure.bbox)
        self._draw_line()

    def _draw_line(self):
        if self.line is not None and self.line.get_visible():
            self.ax.draw_artist(self.line)

    def _blit_line(self):
        if self._blit_background is None:
            self.canvas.draw_idle()
            return
        self.canvas.restore_region(self._blit_background)
        self._draw_line()
        self.canvas.blit(self.figure.bbox)
