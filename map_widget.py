import contextily as cx
import matplotlib.ticker as ticker
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QToolTip, QVBoxLayout, QWidget

import image_source
from basemap_fetcher import BASEMAP_ATTRIBUTION, BasemapFetcher
from panel_config import BASEMAP, NULL, PanelConfig, RGB, SINGLE
from plot_utils import OffsetLocator, shrink_toolbar_icons

# Subplot grid for however many of the 4 possible windows are active.
GRID_SHAPES = {1: (1, 1), 2: (1, 2), 3: (1, 3), 4: (1, 4)}

# When the GPS fix gets within this fraction of the view's half-width/
# half-height from the edge, recenter the view on it.
RECENTER_EDGE_MARGIN_FRACTION = 0.15


class _Panel:
    """One active display panel: its axes, its configuration, and the
    marker/attribution artists that belong to it."""

    def __init__(self, ax, config):
        self.ax = ax
        self.config = config
        self.image_artist = None
        self.colorbar = None
        self.fix_marker = None
        self.hover_marker = None
        self.attribution_artist = None
        self.load_succeeded = False
        self.load_error = None
        self.fetch_request_id = 0


class MapPanel(QWidget):
    """
    Up to 4 synchronized panels, each independently showing a single-band
    image, an RGB composite, a satellite basemap, or nothing -- configured
    via MainWindow's "Open Files" dialog (see open_files_dialog.py). Markers
    track the current GPS fix and the hovered pixel on every active panel.

    GPS tracking / hovering / spectrum capture are driven entirely by
    `geo_dataset` (the fixed CLI-provided mf/rfl/wavelength files), not by
    whatever these panels happen to be displaying.
    """

    hover_pixel_changed = Signal(int, int)
    hover_cleared = Signal()
    collection_marker_clicked = Signal(object)

    def __init__(self, geo_dataset, initial_configs, parent=None):
        super().__init__(parent)
        self.geo = geo_dataset
        self.xlim = None
        self.ylim = None
        self._tick_anchor_xy = None
        self._last_fix_xy = None
        self._generation = 0
        self._grid_shape = None
        self._active_basemap_fetchers = []
        self._basemap_panels = []
        self.panels = []
        self._hover_markers = {}
        # Hover markers are 'animated' (excluded from normal draws) and
        # blitted on top of this cached snapshot of the rest of the figure,
        # so moving them doesn't re-render every image panel. Refreshed on
        # every full draw by _on_draw.
        self._blit_background = None
        # Last pixel emitted via hover_pixel_changed, so mouse motion within
        # the same pixel doesn't re-plot an identical spectrum.
        self._last_hover_pixel = None

        # Re-fetching a basemap on every intermediate pan/zoom frame would
        # flood the network; debounce so only the final view after the user
        # pauses actually triggers a fetch at that resolution.
        self._basemap_refresh_timer = QTimer(self)
        self._basemap_refresh_timer.setSingleShot(True)
        self._basemap_refresh_timer.setInterval(400)
        self._basemap_refresh_timer.timeout.connect(self._refresh_basemaps)
        # Guards against our own programmatic xlim/ylim restores (after a
        # basemap image lands) from being mistaken for user-driven pan/zoom
        # and re-triggering another fetch -- which would otherwise loop
        # forever, since matplotlib fires xlim_changed/ylim_changed even
        # when restoring the same value.
        self._suppress_view_change_handling = False

        self._collection_mode = False
        self._collection_gps_track = []
        self._collection_spectrum_points = []
        self._collection_artists = []

        # 'compressed' layout is matplotlib's mode for a row of fixed-aspect
        # images: it squeezes out the dead space a normal layout leaves
        # around each equal-aspect subplot instead of just padding the figure.
        self.figure = Figure(figsize=(20, 7), layout='compressed')
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.toolbar = NavigationToolbar2QT(self.canvas, self)
        shrink_toolbar_icons(self.toolbar)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.canvas)

        self.canvas.mpl_connect('axes_leave_event', self.on_leave)
        self.canvas.mpl_connect('motion_notify_event', self.on_hover)
        self.canvas.mpl_connect('button_press_event', self.on_click)
        self.canvas.mpl_connect('draw_event', self._on_draw)

        self.reconfigure(initial_configs)

    def showEvent(self, event):
        """The panel grid is built in reconfigure() while the window is
        still unshown, against whatever placeholder size the canvas has
        before the real window geometry is applied. A mouse-move arriving
        before the first real draw after show() would hit-test against
        that stale axes geometry -- resolving to the wrong pixel (or
        nothing) until some other draw (e.g. the first GPS fix) happened to
        fix it up. Force a synchronous draw now, once the canvas has its
        final on-screen size, so hovering works correctly from the start."""
        super().showEvent(event)
        self.canvas.draw()

    def current_configs(self):
        """The 4 panel-slot configs in display order, padded with Null."""
        configs = [p.config for p in self.panels]
        while len(configs) < 4:
            configs.append(PanelConfig(kind=NULL))
        return configs

    def reconfigure(self, configs):
        """Rebuilds the panel grid from a list of up to 4 PanelConfigs.
        Keeps the Figure/Canvas/toolbar alive (only their contents are
        rebuilt), so existing event connections and the surrounding Qt
        layout don't need to be redone."""
        prior_xlim = prior_ylim = None
        if self.panels:
            prior_xlim = self.panels[0].ax.get_xlim()
            prior_ylim = self.panels[0].ax.get_ylim()

        self.figure.clear()
        self._blit_background = None
        self._generation += 1
        generation = self._generation
        self.panels = []

        active_configs = [c for c in configs if c.kind != NULL]
        n = len(active_configs)
        self._grid_shape = GRID_SHAPES.get(n)

        if n == 0:
            self._hover_markers = {}
            self._basemap_panels = []
            self.canvas.draw_idle()
            return

        axes = np.atleast_1d(
            self.figure.subplots(*self._grid_shape, sharex=True, sharey=True)
        ).ravel()[:n]

        self._basemap_panels = []
        any_image_loaded = False
        for ax, config in zip(axes, active_configs):
            ax.set_aspect('equal', adjustable='box')
            panel = _Panel(ax, config)
            self.panels.append(panel)
            self._add_panel_markers(panel)

            if config.kind == BASEMAP:
                ax.set_title("Satellite (loading...)")
                self._basemap_panels.append(panel)
                continue

            self._load_image_content(panel)
            any_image_loaded = any_image_loaded or panel.load_succeeded

        if prior_xlim is not None:
            self.panels[0].ax.set_xlim(prior_xlim)
            self.panels[0].ax.set_ylim(prior_ylim)
        elif not any_image_loaded:
            # No single/RGB panel to establish a sane initial extent (e.g.
            # all-basemap, or every image failed to load) -- fall back to
            # the known-good extent from the CLI's georeferenced mf file,
            # so a basemap fetch never starts from a nonsensical 0-1 range.
            x0, x1, y0, y1 = self.geo.extent
            self.panels[0].ax.set_xlim(x0, x1)
            self.panels[0].ax.set_ylim(y0, y1)

        if self._tick_anchor_xy is not None:
            self._apply_tick_formatting(self.panels[0].ax, *self._tick_anchor_xy)

        if self._last_fix_xy is not None:
            self._set_fix_markers(*self._last_fix_xy)

        # Basemap fetches are kicked off last, once the shared view extent
        # is finalized above.
        for panel in self._basemap_panels:
            self._fetch_basemap(panel, generation)

        # Re-fetch at an appropriate resolution whenever the shared view
        # changes (pan/zoom), instead of just stretching the one image
        # fetched at panel-creation time to fill whatever zoom level the
        # user ends up at.
        self.panels[0].ax.callbacks.connect('xlim_changed', self._on_view_changed)
        self.panels[0].ax.callbacks.connect('ylim_changed', self._on_view_changed)

        self._hover_markers = {p.ax: p.hover_marker for p in self.panels}

        if self._collection_mode:
            self._draw_collection_overlay()

        self.canvas.draw_idle()

    def _add_panel_markers(self, panel):
        panel.fix_marker, = panel.ax.plot(
            [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False,
            animated=True)
        panel.hover_marker, = panel.ax.plot(
            [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False, color='red',
            animated=True)

    def _wavelength_nm_for(self, config):
        """A file's own embedded wavelengths (e.g. a netCDF4 cube) take
        priority over the session-wide CLI wavelength array, since a panel
        can show a different sensor/file than the one driving GPS tracking."""
        own_wavelength_nm = image_source.try_read_wavelengths(config.path)
        return own_wavelength_nm if own_wavelength_nm is not None else self.geo.wavelength_nm

    def _resolve_rgb_bands(self, config):
        """Converts a config's raw R/G/B values into 1-based band numbers,
        resolving nearest-wavelength matches when the config is in
        wavelength units."""
        wavelength_nm = self._wavelength_nm_for(config)
        return tuple(
            image_source.resolve_band_index(v, config.band_unit, wavelength_nm)
            for v in config.bands)

    def _resolve_single_band(self, config):
        value = config.single_band if config.single_band is not None else 1
        wavelength_nm = self._wavelength_nm_for(config)
        return image_source.resolve_band_index(value, config.band_unit, wavelength_nm)

    def _load_image_content(self, panel):
        config = panel.config
        try:
            if config.kind == SINGLE:
                band = self._resolve_single_band(config)
                data, extent = image_source.load_single_band(config.path, self.geo.crs, band=band)
                panel.image_artist = panel.ax.imshow(
                    data, extent=extent, origin='upper', cmap='viridis', interpolation='nearest')
                panel.ax.set_title(f"{config.display_name()} (band {band})")
                panel.load_succeeded = True
                self._add_colorbar(panel)
            elif config.kind == RGB:
                band_indices = self._resolve_rgb_bands(config)
                data, extent = image_source.load_rgb_bands(config.path, band_indices, self.geo.crs)
                panel.ax.imshow(data, extent=extent, origin='upper')
                panel.ax.set_title(f"{config.display_name()} RGB {band_indices}")
                panel.load_succeeded = True
        except Exception as e:
            panel.load_error = str(e)
            panel.ax.set_title(f"{config.display_name()}: {e}")

    def _add_colorbar(self, panel):
        """Adds a horizontal colorbar below a Single Image panel, letting
        the user rescale the image's displayed value range by using the
        toolbar's zoom tool directly on the colorbar: zooming the colorbar
        axes changes its xlim, which _on_colorbar_zoom applies as the
        image's clim. Carved out of the panel's own axes (ax=panel.ax)
        rather than a separately reserved row, so panels keep their
        original (non-fixed) aspect-driven sizing -- same as before
        colorbars existed -- instead of a uniform layout applied to every
        panel regardless of whether it has one."""
        panel.colorbar = self.figure.colorbar(
            panel.image_artist, ax=panel.ax, orientation='horizontal', location='bottom')
        panel.colorbar.ax.callbacks.connect(
            'xlim_changed', lambda _ax: self._on_colorbar_zoom(panel))

    def _on_colorbar_zoom(self, panel):
        vmin, vmax = panel.colorbar.ax.get_xlim()
        panel.image_artist.set_clim(vmin, vmax)
        self.canvas.draw_idle()

    def _fetch_basemap(self, panel, generation):
        """Fetches satellite tiles for this panel's current extent on a
        background thread (see basemap_fetcher.py) so it can never block
        the GUI or hang the app offline. contextily picks tile resolution
        ('zoom') from the extent passed in, so re-fetching at the current
        view (see _on_view_changed/_refresh_basemaps) is what keeps the
        basemap's resolution appropriate as the user pans/zooms, instead of
        just stretching one fixed-resolution image fetched at panel-
        creation time."""
        xlim = panel.ax.get_xlim()
        ylim = panel.ax.get_ylim()

        panel.fetch_request_id += 1
        request_id = panel.fetch_request_id

        fetcher = BasemapFetcher(request_id, xlim, ylim, self.geo.epsg, parent=self)
        self._active_basemap_fetchers.append(fetcher)
        fetcher.fetch_succeeded.connect(
            lambda rid, image, extent: self._on_basemap_fetch_succeeded(panel, generation, rid, image, extent))
        fetcher.fetch_failed.connect(
            lambda rid, message: self._on_basemap_fetch_failed(panel, generation, rid, message))
        fetcher.finished.connect(lambda: self._cleanup_basemap_fetcher(fetcher))
        fetcher.start()

    def _cleanup_basemap_fetcher(self, fetcher):
        if fetcher in self._active_basemap_fetchers:
            self._active_basemap_fetchers.remove(fetcher)
        fetcher.deleteLater()

    def _on_basemap_fetch_succeeded(self, panel, generation, request_id, image, extent):
        if generation != self._generation or request_id != panel.fetch_request_id:
            return  # torn down by a later reconfigure, or superseded by a newer pan/zoom

        # imshow() autoscales the axes to the new image's extent; since the
        # view is shared across panels, restore the view that was current
        # right before this fetch started so a (possibly already-superseded)
        # fetch landing doesn't snap the whole shared view back. Suppressed
        # so this programmatic restore isn't mistaken for a user pan/zoom
        # and doesn't re-trigger another fetch.
        xlim = panel.ax.get_xlim()
        ylim = panel.ax.get_ylim()

        while panel.ax.images:
            panel.ax.images[0].remove()
        panel.ax.imshow(image, extent=extent, origin='upper')

        self._suppress_view_change_handling = True
        try:
            panel.ax.set_xlim(xlim)
            panel.ax.set_ylim(ylim)
        finally:
            self._suppress_view_change_handling = False

        panel.ax.set_title("Satellite (Esri World Imagery)")
        panel.attribution_artist = cx.add_attribution(panel.ax, BASEMAP_ATTRIBUTION)
        self.canvas.draw_idle()

    def _on_basemap_fetch_failed(self, panel, generation, request_id, message):
        if generation != self._generation or request_id != panel.fetch_request_id:
            return
        print(f"Warning: Could not fetch satellite imagery. ({message})")
        panel.ax.set_title("Satellite (unavailable)")
        self.canvas.draw_idle()

    def _on_view_changed(self, _ax):
        if self._basemap_panels and not self._suppress_view_change_handling:
            self._basemap_refresh_timer.start()

    def _refresh_basemaps(self):
        """Re-fetches every basemap panel at the view's current extent, so
        resolution stays appropriate after a pan/zoom instead of showing a
        stretched/blurry image fetched at a different zoom level."""
        generation = self._generation
        for panel in self._basemap_panels:
            panel.ax.set_title("Satellite (loading...)")
            self._fetch_basemap(panel, generation)
        self.canvas.draw_idle()

    def _panel_aspect_ratio(self):
        """Approximate width/height ratio of one panel in the current grid,
        from the canvas's current rendered size. Used so the initial zoom
        window matches the panel's actual shape instead of being forced
        square (which would letterbox under equal-aspect scaling)."""
        canvas_width = self.canvas.width()
        canvas_height = self.canvas.height()
        if canvas_width <= 0 or canvas_height <= 0 or not self._grid_shape:
            return 1.0
        rows, cols = self._grid_shape
        return (canvas_width / cols) / (canvas_height / rows)

    def _apply_tick_formatting(self, ax, x, y):
        ax.xaxis.set_major_locator(OffsetLocator(offset=x, nbins=5))
        ax.yaxis.set_major_locator(OffsetLocator(offset=y, nbins=5))
        ax.xaxis.set_major_formatter(
            ticker.FuncFormatter(lambda val, pos: f"{val - x:.0f}"))
        ax.yaxis.set_major_formatter(
            ticker.FuncFormatter(lambda val, pos: f"{val - y:.0f}"))

    def _set_fix_markers(self, x, y):
        for panel in self.panels:
            panel.fix_marker.set_data([x], [y])
            panel.fix_marker.set_visible(True)

    def update_location(self, row, col, x, y):
        """Move the current-fix markers to (x, y) on every active panel; on
        the first fix, center the view on it with a window matching the
        panel's own aspect ratio, and relabel ticks relative to it. On
        later fixes, recenter the (shared) view on the fix, keeping the
        current zoom level, once it nears the edge of the visible area."""
        self._last_fix_xy = (x, y)
        self._set_fix_markers(x, y)

        if not self.panels:
            self.canvas.draw_idle()
            return

        ref_ax = self.panels[0].ax
        recentered = False

        if self.xlim is None:
            half_height = 500  # meters of vertical padding around the fix
            half_width = half_height * self._panel_aspect_ratio()
            self._recenter_view(ref_ax, x, y, half_width, half_height)
            recentered = True
        else:
            xlim = ref_ax.get_xlim()
            ylim = ref_ax.get_ylim()
            half_width = (xlim[1] - xlim[0]) / 2
            half_height = (ylim[1] - ylim[0]) / 2
            margin_x = half_width * RECENTER_EDGE_MARGIN_FRACTION
            margin_y = half_height * RECENTER_EDGE_MARGIN_FRACTION

            near_edge = (
                x <= xlim[0] + margin_x or x >= xlim[1] - margin_x or
                y <= ylim[0] + margin_y or y >= ylim[1] - margin_y
            )
            if near_edge:
                self._recenter_view(ref_ax, x, y, half_width, half_height)
                recentered = True

        if recentered:
            self.canvas.draw_idle()
        else:
            # Only the animated markers moved; skip the full figure redraw.
            self._blit_hover_markers()

    def _recenter_view(self, ref_ax, x, y, half_width, half_height):
        """Centers the shared view on (x, y), keeping the given half-width/
        half-height (i.e. the current zoom level), and relabels ticks
        relative to the new center."""
        ref_ax.set_xlim([x - half_width, x + half_width])
        ref_ax.set_ylim([y - half_height, y + half_height])

        self.xlim = ref_ax.get_xlim()
        self.ylim = ref_ax.get_ylim()
        self._tick_anchor_xy = (x, y)
        self._apply_tick_formatting(ref_ax, x, y)

    def on_hover(self, event):
        """Translates geographic mouse coordinates back to GeoTIFF array
        indices. Works no matter which active panel the cursor is over, and
        marks the hovered location with a red dot on the other panels.

        In collection-display mode, live hovering is paused -- instead this
        shows a tooltip with a nearby logged spectrum's metadata."""
        if self.canvas.toolbar is not None and self.canvas.toolbar.mode != '':
            return

        if self._collection_mode:
            self._handle_collection_hover(event)
            return

        if event.inaxes not in self._hover_markers:
            return

        row, col = self.geo.pixel_from_native_xy(event.xdata, event.ydata)
        if not self.geo.in_bounds(row, col):
            self._clear_hover()
            return

        for ax, marker in self._hover_markers.items():
            if ax is event.inaxes:
                marker.set_visible(False)
            else:
                marker.set_data([event.xdata], [event.ydata])
                marker.set_visible(True)
        self._blit_hover_markers()

        if (row, col) != self._last_hover_pixel:
            self._last_hover_pixel = (row, col)
            self.hover_pixel_changed.emit(row, col)

    def on_leave(self, event):
        """Hides the hover marker when the cursor leaves the plotting area."""
        if self._collection_mode:
            QToolTip.hideText()
            return
        self._clear_hover()

    def on_click(self, event):
        """In collection-display mode, clicking near a logged spectrum
        marker emits it for display; otherwise a no-op."""
        if not self._collection_mode:
            return
        if self.canvas.toolbar is not None and self.canvas.toolbar.mode != '':
            return
        if event.inaxes not in {p.ax for p in self.panels}:
            return

        point = self._nearest_collection_point(event.inaxes, event.x, event.y)
        if point is not None:
            self.collection_marker_clicked.emit(point)

    def _nearest_collection_point(self, ax, event_x, event_y, threshold_px=10):
        """Finds the logged spectrum point nearest the given screen
        position (in display/pixel coordinates, as matplotlib events
        report them) on `ax`, within `threshold_px`. Returns None if
        nothing is close enough."""
        best_point = None
        best_dist = threshold_px
        for point in self._collection_spectrum_points:
            px, py = ax.transData.transform((point["x"], point["y"]))
            dist = ((px - event_x) ** 2 + (py - event_y) ** 2) ** 0.5
            if dist <= best_dist:
                best_dist = dist
                best_point = point
        return best_point

    def _handle_collection_hover(self, event):
        if event.inaxes not in {p.ax for p in self.panels}:
            QToolTip.hideText()
            return

        point = self._nearest_collection_point(event.inaxes, event.x, event.y)
        if point is None:
            QToolTip.hideText()
            return

        text = (
            f"Capture #{point['capture_number']}\n"
            f"{point['timestamp_utc']}\n"
            f"lat={point['lat']:.6f}, lon={point['lon']:.6f}\n"
            f"row={point['row']}, col={point['col']}\n"
            f"notes: {point['notes']}"
        )
        QToolTip.showText(QCursor.pos(), text, self.canvas)

    def set_collection_mode(self, active, gps_track=None, spectrum_points=None):
        """Toggles collection-display review mode: when active, pauses live
        hover/GPS-fix interactions and overlays a GPS track line + per-
        capture markers (from logged CSV data) on every active panel."""
        self._collection_mode = active
        self._hide_hover_markers()
        self._last_hover_pixel = None
        QToolTip.hideText()

        if active:
            self._collection_gps_track = gps_track or []
            self._collection_spectrum_points = spectrum_points or []
            self._draw_collection_overlay()
        else:
            self._clear_collection_overlay()
            self._collection_gps_track = []
            self._collection_spectrum_points = []

        self.canvas.draw_idle()

    def _clear_collection_overlay(self):
        # Artists may already be gone if the figure was torn down by
        # reconfigure()'s figure.clear() since they were drawn (that call
        # destroys the old axes and everything on them).
        for artist in self._collection_artists:
            try:
                artist.remove()
            except NotImplementedError:
                pass
        self._collection_artists = []

    def _draw_collection_overlay(self):
        """Draws the GPS track line + spectrum-capture markers on every
        active panel. Called both when collection mode is first turned on
        and after a reconfigure() while already in collection mode (so
        swapping files via Open Files doesn't lose the overlay)."""
        self._clear_collection_overlay()

        track_x = [x for x, _y in self._collection_gps_track]
        track_y = [y for _x, y in self._collection_gps_track]
        point_x = [p["x"] for p in self._collection_spectrum_points]
        point_y = [p["y"] for p in self._collection_spectrum_points]

        for panel in self.panels:
            if track_x:
                line, = panel.ax.plot(track_x, track_y, '-', color='yellow', zorder=11)
                self._collection_artists.append(line)
            if point_x:
                scatter = panel.ax.scatter(
                    point_x, point_y, marker='^', color='magenta', edgecolor='black',
                    zorder=12, picker=False)
                self._collection_artists.append(scatter)

    def _clear_hover(self):
        self._hide_hover_markers()
        self._last_hover_pixel = None
        self.hover_cleared.emit()

    def _hide_hover_markers(self):
        markers = self._hover_markers.values()
        if any(marker.get_visible() for marker in markers):
            for marker in markers:
                marker.set_visible(False)
            self._blit_hover_markers()

    def _on_draw(self, event):
        """After every full draw, snapshot the figure (which excludes the
        animated hover markers) for _blit_hover_markers to restore, then
        paint the markers on top so they survive the redraw."""
        self._blit_background = self.canvas.copy_from_bbox(self.figure.bbox)
        self._draw_hover_markers()

    def _draw_hover_markers(self):
        markers = list(self._hover_markers.values())
        markers += [panel.fix_marker for panel in self.panels]
        for marker in markers:
            if marker.get_visible():
                marker.axes.draw_artist(marker)

    def _blit_hover_markers(self):
        if self._blit_background is None:
            self.canvas.draw_idle()
            return
        self.canvas.restore_region(self._blit_background)
        self._draw_hover_markers()
        self.canvas.blit(self.figure.bbox)

    def shutdown(self):
        """Waits for any in-flight basemap fetch threads before the app exits."""
        for fetcher in list(self._active_basemap_fetchers):
            fetcher.wait()
