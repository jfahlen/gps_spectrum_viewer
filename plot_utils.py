import numpy as np
import matplotlib.ticker as ticker
import skimage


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
    d = np.where(d_in < -9990, np.nan, d_in)
    d_out = np.zeros_like(d)
    for i in np.arange(d.shape[-1]):
        mi, ma = np.nanpercentile(d[:, :, i], [.5, 99.5])
        di = skimage.exposure.rescale_intensity(d_in[:, :, i], in_range=(mi, ma))
        di = skimage.exposure.equalize_hist(di)
        d_out[:, :, i] = skimage.exposure.rescale_intensity(di, in_range=(di.min(), di.max()))

    return d_out
