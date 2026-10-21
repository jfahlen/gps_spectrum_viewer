import numpy as np
import matplotlib.ticker as ticker
import skimage
from PySide6.QtCore import QSize

# Matplotlib's NavigationToolbar2QT defaults to 24px icons. Shrinking them
# frees up horizontal space for the toolbar's cursor-position label (which
# has an Expanding size policy and absorbs whatever width the buttons no
# longer need), so that label has enough room to show a few extra digits
# without the toolbar reflowing/resizing -- that reflow is what made the
# surrounding dock widget visibly wiggle as the cursor moved.
TOOLBAR_ICON_SIZE = QSize(18, 18)


def shrink_toolbar_icons(toolbar):
    toolbar.setIconSize(TOOLBAR_ICON_SIZE)


class OffsetLocator(ticker.MaxNLocator):
    """
    Forces Matplotlib to choose 'nice' tick locations (like 0, 100, 250)
    relative to a center point, but places them correctly in absolute map coordinates.
    """
    def __init__(self, offset, **kwargs):
        self.offset = offset
        super().__init__(**kwargs)

    def tick_values(self, vmin, vmax):
        # Calculate nice ticks centered around 0
        ticks_rel = super().tick_values(vmin - self.offset, vmax - self.offset)
        # Shift them back to the absolute coordinate space
        return ticks_rel + self.offset


def scale_for_rgb(d_in):
    # NaN holes are expected here: GLT-based orthorectification (netCDF
    # sources) and CRS reprojection both leave NaN where there's no data,
    # and skimage's histogram equalization can't tolerate NaN at all, so
    # each band's valid pixels are processed separately and NaN is
    # preserved in the output (rendering as transparent/background).
    d = np.where(d_in < -9990, np.nan, d_in)
    d_out = np.full_like(d, np.nan)
    for i in np.arange(d.shape[-1]):
        band = d[:, :, i]
        valid = ~np.isnan(band)
        if not np.any(valid):
            continue

        mi, ma = np.nanpercentile(band, [.5, 99.5])
        di = skimage.exposure.rescale_intensity(band[valid], in_range=(mi, ma))
        di = skimage.exposure.equalize_hist(di)
        d_out[:, :, i][valid] = skimage.exposure.rescale_intensity(
            di, in_range=(di.min(), di.max()))

    return d_out
