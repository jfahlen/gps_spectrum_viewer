import contextily as cx
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QThread, Signal

BASEMAP_TIMEOUT_SECONDS = 5
BASEMAP_SOURCE = cx.providers.Esri.WorldImagery
BASEMAP_ATTRIBUTION = BASEMAP_SOURCE.get("attribution", "")


class BasemapFetcher(QThread):
    """
    Fetches satellite basemap tiles for a given extent on a background
    thread, so a slow or absent network connection (e.g. no wifi in the
    field) can never block the GUI thread or hang the app.

    Draws into a throwaway Figure/Axes explicitly pinned to the non-GUI Agg
    backend (never the live Qt canvas) so it's safe to touch from a
    background thread regardless of the app's active matplotlib backend,
    then hands back just the resulting image array + extent for the caller
    to apply to the real axes on the GUI thread.
    """

    fetch_succeeded = Signal(int, object, object)  # request_id, image, extent
    fetch_failed = Signal(int, str)  # request_id, error message

    def __init__(self, request_id, xlim, ylim, crs, parent=None):
        super().__init__(parent)
        self.request_id = request_id
        self.xlim = xlim
        self.ylim = ylim
        self.crs = crs

    def run(self):
        try:
            scratch_fig = Figure()
            FigureCanvasAgg(scratch_fig)  # pin to Agg so no GUI canvas is touched off-thread
            scratch_ax = scratch_fig.subplots()
            scratch_ax.set_xlim(self.xlim)
            scratch_ax.set_ylim(self.ylim)

            cx.add_basemap(
                scratch_ax,
                crs=self.crs,
                source=BASEMAP_SOURCE,
                zoom='auto',
                timeout=BASEMAP_TIMEOUT_SECONDS,
                # Attribution text is rendered via a call to the global
                # pyplot.draw(), which is unsafe off the main thread. We
                # only need the raw image/extent, so skip it entirely.
                attribution=False,
            )

            if not scratch_ax.images:
                raise RuntimeError("No basemap tiles returned")

            image_artist = scratch_ax.images[0]
            image = image_artist.get_array()
            extent = image_artist.get_extent()
        except Exception as e:
            self.fetch_failed.emit(self.request_id, str(e))
        else:
            self.fetch_succeeded.emit(self.request_id, image, extent)
