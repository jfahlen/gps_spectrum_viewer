import rasterio
import numpy as np
import matplotlib.pyplot as plt
import contextily as cx
import pyproj
from pyproj import Transformer
import pdb
import socket
import re
import argparse
import matplotlib.ticker as ticker
import skimage

#import discriminators

UDP_IP = "127.0.0.1"
UDP_PORT = 5005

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
    d_out = np.zeros_like(d) #.astype(int)
    for i in np.arange(d.shape[-1]):
        mi, ma = np.nanpercentile(d[:,:,i], [.5,99.5])
        #mi, ma = np.nanmin(d[:,:,i]), np.nanmax(d[:,:,i])
        di = skimage.exposure.rescale_intensity(d_in[:,:,i], in_range = (mi,ma))
        di = skimage.exposure.equalize_hist(di)
        d_out[:,:,i] = skimage.exposure.rescale_intensity(di, in_range = (di.min(), di.max()))

        #d_out[:,:,i] = skimage.exposure.equalize_hist(di)

    return d_out

class GeoTiffViewer:
    def __init__(self, geotiff_path, wavelength_filename, rfl_path):
        """
        An interactive viewer linking a GeoTIFF to satellite imagery.
        
        Parameters:
        - geotiff_path: Path to the .tif file.
        - hover_callback: Function to run on hover -> func(row, col, x, y, value)
        """
        self.filepath = geotiff_path
        self.rfl_path = rfl_path

        self.wavelength_nm = np.load(wavelength_filename)
        
        # 1. Read the GeoTIFF using rasterio
        with rasterio.open(self.filepath) as src:
            self.data = src.read(1)  # Read the first band
            self.crs = src.crs
            self.epsg = src.crs.to_string()  # e.g., "EPSG:32611"
            self.transform = src.transform   # Affine matrix for precise pixel lookups
            
            # Handle NoData values so they don't skew the colormap
            if src.nodata is not None:
                self.data = np.where(self.data == src.nodata, np.nan, self.data)
                
            # rasterio bounds are (left, bottom, right, top)
            # matplotlib extent wants (left, right, bottom, top)
            bounds = src.bounds
            self.extent = [bounds.left, bounds.right, bounds.bottom, bounds.top]
        
        with rasterio.open(self.rfl_path) as src:
            self.rfl = np.ascontiguousarray(src.read().transpose([1,2,0]))  # Read the first band
            
            
        # 2. Create subplots with synchronized panning/zooming
        self.fig, (self.ax_data, self.ax_rgb, self.ax_sat) = plt.subplots(
            1, 3, figsize=(20, 7), sharex=True, sharey=True)
        self.ax_data.set_aspect('equal', adjustable='box')
        self.ax_rgb.set_aspect('equal', adjustable='box')
        self.ax_sat.set_aspect('equal', adjustable='box') 

        self.line_fig, self.line_ax = plt.subplots(1,1)
        self.hover_fig, self.hover_ax = plt.subplots(1,1)

        # Plot the GeoTIFF data
        self.data_im = self.ax_data.imshow(
            self.data, 
            extent=self.extent, 
            origin='upper', 
            cmap='viridis',
            interpolation='nearest'
        )
        self.ax_data.set_title(f"GeoTIFF ({self.epsg})")

        self.rgb = gis_utils.scale_for_rgb(self.rfl[:,:,[220,227,235]])
        self.rgb_im = self.ax_rgb.imshow(
            self.rgb, 
            extent=self.extent, 
            origin='upper')
        self.ax_rgb.set_title("AV RGB")
        
        # Setup the Satellite axis
        self.ax_sat.set_title("Satellite (Esri World Imagery)")
        #self.ax_sat.set_axis_off()

        self.data_marker, = self.ax_data.plot([], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False)
        #self.data_line, = self.ax_data.plot([], [], '-', zorder=10, visible=False)
        self.rgb_marker, = self.ax_rgb.plot([], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False)
        self.sat_marker, = self.ax_sat.plot([], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False)

        #self.h_data_marker, = self.ax_data.plot( [], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False, color='red')
        self.h_rgb_marker, = self.ax_rgb.plot([], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False, color='red')
        self.h_sat_marker, = self.ax_sat.plot([], [], 'o', markersize=6, markeredgecolor='white', zorder=10, visible=False, color='red')

        
        
        # State tracker to prevent redundant downloads during a single zoom
        self.xlim = None
        self.ylim = None
        #self.coords = [(391500, 3.7855e6), (391500+50, 3.7855e6+50), (391500+100, 3.7855e6+100), (391500+50, 3.7855e6+50)]
        
        # Fetch the initial basemap
        self.update_basemap()

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((UDP_IP, UDP_PORT))
        # A 0.1 second timeout prevents the socket from freezing the graphical interface
        self.sock.settimeout(0.1) 

        self.regex = re.compile(r"Lat:\s*([0-9.-]+)\s*\|\s*Lon:\s*([0-9.-]+)")

        
        # Connect events
        self.fig.canvas.mpl_connect('axes_leave_event', self.on_leave)
        self.fig.canvas.mpl_connect('motion_notify_event', self.on_hover)
        #self.ax_data.callbacks.connect('xlim_changed', self.on_zoom)
        #self.ax_data.callbacks.connect('ylim_changed', self.on_zoom)

        self.update_on_location()

    def update_basemap(self):
        """Downloads and overlays satellite tiles for the current zoom extent."""
        try:
            xlim = self.ax_data.get_xlim()
            ylim = self.ax_data.get_ylim()

            if xlim == self.xlim and ylim == self.ylim:
                print('xlim and y_lim did not change')
                return
            
            #self.ax_sat.clear()
            while self.ax_sat.images:
                self.ax_sat.images[0].remove()
            self.ax_sat.set_xlim(xlim)
            self.ax_sat.set_ylim(ylim)
            self.ax_sat.set_title("Satellite (Esri World Imagery)")

            #transformer = pyproj.Transformer.from_crs(self.epsg, "EPSG:3857", always_xy=True)
            #x_wm, y_wm = transformer.transform([xlim[0], xlim[1]], [ylim[0], ylim[1]])
            #w, e = min(x_wm), max(x_wm)
            #s, n = min(y_wm), max(y_wm)
            #auto_zoom = cx.tile._calculate_zoom(w, s, e, n)
            #max_zoom = 18 
            #safe_zoom = min(auto_zoom, max_zoom)
            
            # Contextily uses the axis limits and the GeoTIFF's EPSG to fetch aligned tiles
            cx.add_basemap(
                self.ax_sat, 
                crs=self.epsg, 
                source=cx.providers.Esri.WorldImagery,
                zoom='auto'
            )
            
            self.fig.canvas.draw_idle()
            
        except Exception as e:
            print(f"Warning: Could not fetch satellite imagery. ({e})")

    def get_pixel_from_latlon(self, lat, lon):
        with rasterio.open(self.filepath) as src:
            # 1. Create a transformer from Lat/Lon (EPSG:4326) to the GeoTIFF's native CRS
            transformer = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            
            # 2. Convert coordinates. 
            # Note: always_xy=True requires inputs in (Longitude, Latitude) order!
            x, y = transformer.transform(lon, lat)
            
            # 3. Get the pixel row and column using rasterio's built-in index function
            row, col = src.index(x, y)
            
            # 4. (Optional) Verify the calculated pixel is actually inside the image
            #if 0 <= row < src.height and 0 <= col < src.width:
            #    return row, col
            #else:
            #    raise ValueError(f"Lat/Lon ({lat}, {lon}) is outside the bounds of this GeoTIFF.")
            return row, col

    def update_on_location(self):
        try:
            while True:
                try:
                    # 1. Listen for new data
                    data, addr = self.sock.recvfrom(1024)
                    message = data.decode('utf-8')
                    print(f"📍 Received: {message}")
                    
                    # 2. Parse the coordinates from the string
                    match = self.regex.search(message)
                    if match:
                        lat = float(match.group(1))
                        lon = float(match.group(2))
                        
                        # 3. Convert GPS Lat/Lon to Contextily's X/Y map projection
                        row, col = self.get_pixel_from_latlon(lat, lon)
                        transformer = Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)
                        x, y = transformer.transform(lon, lat)
                        
                        # 5. Update the line with all saved locations
                        self.data_marker.set_data([x], [y])
                        self.data_marker.set_visible(True)
                        self.rgb_marker.set_data([x], [y])
                        self.rgb_marker.set_visible(True)
                        self.sat_marker.set_data([x], [y])
                        self.sat_marker.set_visible(True)

                        if self.xlim is None:
                            # 6. Dynamically adjust the camera/zoom to fit all points
                            #padding = 500 # 500 meters of padding around the edges
                            #self.ax_data.set_xlim([x - padding, x + padding])
                            #self.ax_data.set_ylim([y - padding, y + padding])

                            # Save the first point as our origin
                            #self.xc = x
                            #self.yc = y
                            
                            # 6. Dynamically adjust the camera/zoom to fit all points
                            padding = 500 # 500 meters of padding around the edges
                            self.ax_data.set_xlim([x - padding, x + padding])
                            self.ax_data.set_ylim([y - padding, y + padding])
                            
                            # Save state so we don't endlessly re-center on future updates
                            self.xlim = self.ax_data.get_xlim()
                            self.ylim = self.ax_data.get_ylim()

                            locator_x = OffsetLocator(offset=x, nbins=5)
                            locator_y = OffsetLocator(offset=y, nbins=5)
                            
                            self.ax_data.xaxis.set_major_locator(locator_x)
                            self.ax_data.yaxis.set_major_locator(locator_y)

                            # 7. Shift the axis tick labels to display from -padding to +padding
                            def format_x(val, pos):
                                return f"{val - x:.0f}"
                            def format_y(val, pos):
                                return f"{val - y:.0f}"
                                
                            formatter_x = ticker.FuncFormatter(format_x)
                            formatter_y = ticker.FuncFormatter(format_y)
                            
                            # Apply the formatter to the axes (since sharex/sharey are True, 
                            # applying it to ax_data applies it across all synced plots)
                            self.ax_data.xaxis.set_major_formatter(ticker.FuncFormatter(format_x))
                            self.ax_data.yaxis.set_major_formatter(ticker.FuncFormatter(format_y))

                        self.fig.canvas.draw_idle()


                        #self.update_basemap()
                        self.plot_spectrum_at_x_y(row, col, self.line_fig, self.line_ax)
                        
                            
                except socket.timeout:
                    # If no data arrives in this 0.1s window, just pass and keep updating the GUI
                    pass
                    
                # 8. Force the window to render the new frame
                plt.pause(0.05)

        except KeyboardInterrupt:
            print("\n🛑 Listener stopped.")
            plt.ioff() # Turn off interactive mode
            plt.show() # Keep the final map open until the user closes it manually


    def plot_spectrum_at_x_y(self, row, col, fig, ax):
        num_rows, num_cols = self.data.shape
        
        # Only fire the callback if the mouse is actually over the data bounds
        if 0 <= row < num_rows and 0 <= col < num_cols:
            ax.clear()
            #discriminators.get_topaz_score(self.wavelength_nm, self.rfl[row, col, :], do_plot=True, ax=ax)
            ax.plot(self.wavelength_nm, self.rfl[row, col, :])
            print(row, col)
            fig.canvas.draw_idle()

    def on_hover(self, event):
        """Translates geographic mouse coordinates back to GeoTIFF array indices."""
        # Disable hover if the user is currently panning or zooming
        if self.fig.canvas.toolbar is not None and self.fig.canvas.toolbar.mode != '':
            return
            
        if event.inaxes == self.ax_data:
            self.h_rgb_marker.set_data([event.xdata], [event.ydata])
            self.h_rgb_marker.set_visible(True)
            self.h_sat_marker.set_data([event.xdata], [event.ydata])
            self.h_sat_marker.set_visible(True)
            self.fig.canvas.draw_idle() 

            # Use rasterio's affine transform to safely and accurately get the row/col
            row, col = rasterio.transform.rowcol(self.transform, event.xdata, event.ydata)
            num_rows, num_cols = self.data.shape
            
            # Only fire the callback if the mouse is actually over the data bounds
            if 0 <= row < num_rows and 0 <= col < num_cols:
                val = self.data[row, col]
                self.hover_ax.clear()
                self.hover_ax.plot(self.wavelength_nm, self.rfl[row, col,:], color = 'red')
                #discriminators.get_topaz_score(self.wavelength_nm, self.rfl[row, col, :], do_plot=True, ax=self.hover_ax)
                self.hover_fig.canvas.draw_idle()
            else:
                # Hide the marker if the mouse moves onto the right plot or toolbar
                if self.sat_marker.get_visible():
                    self.rgb_marker.set_visible(False)
                    self.sat_marker.set_visible(False)
                    self.fig.canvas.draw_idle()

    def on_leave(self, event):
        """Hides the marker when the cursor leaves the plotting area."""
        if self.h_sat_marker.get_visible():
            self.h_rgb_marker.set_visible(False)
            self.h_sat_marker.set_visible(False)
            self.fig.canvas.draw_idle()
        self.hover_ax.clear()


    def on_zoom(self, ax):
        """Triggered automatically when the user pans or zooms."""
        xlim = self.ax_data.get_xlim()
        ylim = self.ax_data.get_ylim()
        
        if xlim == self.prev_xlim and ylim == self.prev_ylim:
            return
            
        self.prev_xlim = xlim
        self.prev_ylim = ylim
        self.update_basemap()

def main():
    parser = argparse.ArgumentParser(description="Process three input files.")
    
    # Define the three required filename arguments
    parser.add_argument("mf_filename", help="Path to the MF file")
    parser.add_argument("wavelength_filename", help="Path to the wavelength file")
    parser.add_argument("rfl_filename", help="Path to the rfl file")
    
    args = parser.parse_args()
    
    # Pass the parsed filenames to the target function
    v = GeoTiffViewer(args.mf_filename, args.wavelength_filename, args.rfl_filename)

if __name__ == "__main__":
    main()