import contextily as cx
import matplotlib.ticker as ticker
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from basemap_fetcher import BASEMAP_ATTRIBUTION, BasemapFetcher
from plot_utils import OffsetLocator


class MapPanel(QWidget):
    """
    Three synchronized panels: match-filter GeoTIFF, AVIRIS RGB, and an Esri
    satellite basemap, with markers tracking the current GPS fix and the
    hovered pixel.
    """

    hover_pixel_changed = Signal(int, int)
    hover_cleared = Signal()

    def __init__(self, geo_dataset, parent=None):
        super().__init__(parent)
        self.geo = geo_dataset
        self.xlim = None
        self.ylim = None
        self._basemap_extent = None
        self._basemap_request_id = 0
        self._active_basemap_fetchers = []
        self._attribution_artist = None

        # 'compressed' layout is matplotlib's mode for a row of fixed-aspect
        # images: it squeezes out the dead space a normal layout leaves
        # around each equal-aspect subplot instead of just padding the figure.
        self.figure = Figure(figsize=(20, 7), layout='compressed')
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.ax_data, self.ax_rgb, self.ax_sat = self.figure.subplots(
            1, 3, sharex=True, sharey=True)
        for ax in (self.ax_data, self.ax_rgb, self.ax_sat):
            ax.set_aspect('equal', adjustable='box')

        self.data_im = self.ax_data.imshow(
            self.geo.data,
            extent=self.geo.extent,
            origin='upper',
            cmap='viridis',
            interpolation='nearest',
        )
        self.ax_data.set_title(f"GeoTIFF ({self.geo.epsg})")

        self.rgb_im = self.ax_rgb.imshow(
            self.geo.rgb,
            extent=self.geo.extent,
            origin='upper',
        )
        self.ax_rgb.set_title("AV RGB")

        self.ax_sat.set_title("Satellite (Esri World Imagery)")

        self.data_marker, = self.ax_data.plot(
            [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False)
        self.rgb_marker, = self.ax_rgb.plot(
            [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False)
        self.sat_marker, = self.ax_sat.plot(
            [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False)

        self.h_data_marker, = self.ax_data.plot(
            [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False, color='red')
        self.h_rgb_marker, = self.ax_rgb.plot(
            [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False, color='red')
        self.h_sat_marker, = self.ax_sat.plot(
            [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False, color='red')
        self._hover_markers = {
            self.ax_data: self.h_data_marker,
            self.ax_rgb: self.h_rgb_marker,
            self.ax_sat: self.h_sat_marker,
        }

        self.toolbar = NavigationToolbar2QT(self.canvas, self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas)

        self.canvas.mpl_connect('axes_leave_event', self.on_leave)
        self.canvas.mpl_connect('motion_notify_event', self.on_hover)

        self.update_basemap()

    def update_basemap(self):
        """Kicks off an async fetch of satellite tiles for the current zoom
        extent. Fetching happens on a background thread with a short network
        timeout, so a slow or absent connection (e.g. no wifi in the field)
        never blocks the GUI or crashes the app."""
        extent = (self.ax_data.get_xlim(), self.ax_data.get_ylim())
        if extent == self._basemap_extent:
            return
        self._basemap_extent = extent

        self._basemap_request_id += 1
        request_id = self._basemap_request_id
        xlim, ylim = extent

        self.ax_sat.set_title("Satellite (loading...)")
        self.canvas.draw_idle()

        fetcher = BasemapFetcher(request_id, xlim, ylim, self.geo.epsg, parent=self)
        self._active_basemap_fetchers.append(fetcher)
        fetcher.fetch_succeeded.connect(self._on_basemap_fetch_succeeded)
        fetcher.fetch_failed.connect(self._on_basemap_fetch_failed)
        fetcher.finished.connect(lambda: self._cleanup_basemap_fetcher(fetcher))
        fetcher.start()

    def _cleanup_basemap_fetcher(self, fetcher):
        if fetcher in self._active_basemap_fetchers:
            self._active_basemap_fetchers.remove(fetcher)
        fetcher.deleteLater()

    def _on_basemap_fetch_succeeded(self, request_id, image, extent):
        if request_id != self._basemap_request_id:
            return  # superseded by a more recent pan/zoom
        while self.ax_sat.images:
            self.ax_sat.images[0].remove()
        self.ax_sat.imshow(image, extent=extent, origin='upper')
        self.ax_sat.set_xlim(self.ax_data.get_xlim())
        self.ax_sat.set_ylim(self.ax_data.get_ylim())
        self.ax_sat.set_title("Satellite (Esri World Imagery)")

        # Re-added here (on the GUI thread) rather than inside add_basemap()
        # on the background thread, since contextily renders attribution via
        # a call to the global pyplot.draw(), which is only safe on the main
        # thread.
        if self._attribution_artist is not None:
            self._attribution_artist.remove()
        self._attribution_artist = cx.add_attribution(self.ax_sat, BASEMAP_ATTRIBUTION)

        self.canvas.draw_idle()

    def _on_basemap_fetch_failed(self, request_id, message):
        if request_id != self._basemap_request_id:
            return
        print(f"Warning: Could not fetch satellite imagery. ({message})")
        self.ax_sat.set_title("Satellite (unavailable)")
        self.canvas.draw_idle()

    def _panel_aspect_ratio(self):
        """Approximate width/height ratio of one of the three side-by-side
        panels, from the canvas's current rendered size. Used so the initial
        zoom window matches the panel's actual shape instead of being forced
        square (which would letterbox under equal-aspect scaling)."""
        canvas_width = self.canvas.width()
        canvas_height = self.canvas.height()
        if canvas_width <= 0 or canvas_height <= 0:
            return 1.0
        num_panels = 3
        return (canvas_width / num_panels) / canvas_height

    def update_location(self, row, col, x, y):
        """Move the current-fix markers to (x, y); on the first fix, center
        the view on it with a window matching the panel's own aspect ratio,
        and relabel ticks relative to it."""
        self.data_marker.set_data([x], [y])
        self.data_marker.set_visible(True)
        self.rgb_marker.set_data([x], [y])
        self.rgb_marker.set_visible(True)
        self.sat_marker.set_data([x], [y])
        self.sat_marker.set_visible(True)

        if self.xlim is None:
            half_height = 500  # meters of vertical padding around the fix
            half_width = half_height * self._panel_aspect_ratio()
            self.ax_data.set_xlim([x - half_width, x + half_width])
            self.ax_data.set_ylim([y - half_height, y + half_height])

            self.xlim = self.ax_data.get_xlim()
            self.ylim = self.ax_data.get_ylim()

            self.ax_data.xaxis.set_major_locator(OffsetLocator(offset=x, nbins=5))
            self.ax_data.yaxis.set_major_locator(OffsetLocator(offset=y, nbins=5))

            self.ax_data.xaxis.set_major_formatter(
                ticker.FuncFormatter(lambda val, pos: f"{val - x:.0f}"))
            self.ax_data.yaxis.set_major_formatter(
                ticker.FuncFormatter(lambda val, pos: f"{val - y:.0f}"))

        self.canvas.draw_idle()

    def on_hover(self, event):
        """Translates geographic mouse coordinates back to GeoTIFF array
        indices. Works no matter which of the three (shared-axes) panels the
        cursor is over, and marks the hovered location with a red dot on the
        other two panels."""
        if self.canvas.toolbar is not None and self.canvas.toolbar.mode != '':
            return

        if event.inaxes not in self._hover_markers:
            return

        row, col = self.geo.pixel_from_native_xy(event.xdata, event.ydata)
        if not self.geo.in_bounds(row, col):
            self._hide_hover_markers()
            self.hover_cleared.emit()
            return

        for ax, marker in self._hover_markers.items():
            if ax is event.inaxes:
                marker.set_visible(False)
            else:
                marker.set_data([event.xdata], [event.ydata])
                marker.set_visible(True)
        self.canvas.draw_idle()

        self.hover_pixel_changed.emit(row, col)

    def on_leave(self, event):
        """Hides the hover marker when the cursor leaves the plotting area."""
        self._hide_hover_markers()
        self.hover_cleared.emit()

    def _hide_hover_markers(self):
        markers = self._hover_markers.values()
        if any(marker.get_visible() for marker in markers):
            for marker in markers:
                marker.set_visible(False)
            self.canvas.draw_idle()

    def shutdown(self):
        """Waits for any in-flight basemap fetch threads before the app exits."""
        for fetcher in list(self._active_basemap_fetchers):
            fetcher.wait()
