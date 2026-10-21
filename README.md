# GPS Spectrum Viewer

A field tool for linking a live GPS feed to hyperspectral imagery: watch your
position move across an RGB composite, additional display panels, and a
satellite basemap in real time, inspect the reflectance spectrum under your
current location or cursor, and save spectra with notes for later analysis.

## Features

- **Live GPS tracking** — listens for GPS fixes over UDP and moves a marker
  across every active map panel as you move.
- **Up to 4 configurable display panels** — each panel independently shows a
  single-band image, an RGB composite (bands chosen by index or nearest
  wavelength), a satellite basemap, or nothing, via the **Open Files**
  dialog. Panels pan/zoom together and always lay out in a single row.
- **Live and hover spectrum plots** — one plot tracks the spectrum at your
  current GPS fix, the other tracks whatever pixel the cursor is over
  (works no matter which panel you're hovering).
- **Continuous GPS logging** — every fix is appended to `gps_log.csv` for
  the session, independent of whatever the display panels show.
- **Spectrum capture with notes** — save the spectrum at your current GPS
  location along with free-text notes to `spectrum_log.csv`, numbered in
  order.
- **Collection Display** — a toggle that freezes the live view (GPS logging
  keeps running in the background) and overlays the full GPS track plus
  markers for every saved spectrum capture. Hover a marker for its
  metadata, click it to view that spectrum.
- **Auto-recentering** — the map view recenters on your GPS fix once it
  nears the edge, preserving whatever zoom level you've set.
- **Offline-safe** — satellite basemap tiles are fetched on a background
  thread with a timeout, so missing wifi in the field never blocks or
  crashes the app.
- **AVIRIS/EMIT DAAC netCDF4 support** — reflectance products downloaded
  directly from the DAAC (raw sensor grid + GLT) are orthorectified and
  read transparently alongside plain GeoTIFFs, anywhere a file is loaded.
  Embedded per-band wavelengths are used automatically.

## Requirements

- Python 3.9+
- Dependencies in `requirements.txt`:

  ```
  pip install -r requirements.txt
  ```

  (`rasterio`, `numpy`, `matplotlib`, `contextily`, `pyproj`, `scikit-image`,
  `PySide6`, `xarray`, `h5netcdf`)

## Usage

```
python main.py <spectral_cube_filename> [--extra-filename FILE]... [--wavelength-filename FILE] [--output-dir DIR]
```

Only one file is required: a spectral data cube. Everything else is optional.
If no arguments are given at all, a startup dialog collects the same inputs
(plus an optional separate georeferencing file) before the main window opens.

| Argument | Description |
|---|---|
| `spectral_cube_filename` | Path to the hyperspectral/multispectral cube (GeoTIFF, or an AVIRIS/EMIT-DAAC netCDF4 file). GPS tracking, hovering, and spectrum capture always read from this file. It also establishes the session's georeferencing (CRS/transform/extent) by default. If its CRS is geographic (e.g. a netCDF4 ortho grid), the session automatically works in a computed UTM zone instead. |
| `--extra-filename` | Path to an additional display-only file (e.g. a single-band match-filter image). May be given multiple times, up to the remaining panel budget (4 panels total, including the cube itself). |
| `--wavelength-filename` | Path to a `.npy` file of per-band wavelengths (nm) matching the cube's band order. Optional if the cube is a netCDF4 file with embedded wavelengths; required otherwise. An explicit value here always overrides a file's own embedded wavelengths. |
| `--output-dir` | Directory for this session's `gps_log.csv` and `spectrum_log.csv`. Defaults to `./session_<timestamp>/`. |

On startup the default panels show the spectral cube (as an RGB composite)
plus a satellite basemap; use the **Open Files** toolbar button to change
any panel's file, type, or band selection at runtime -- any panel can
independently load a GeoTIFF or a netCDF4 file, in any mix. The panel
showing the spectral cube is labeled in both the startup dialog and Open
Files to make clear it's the one feeding hover/save-spectrum -- though
editing what any panel *displays* never changes what's used for those
features, since they always read from the original cube file.

### GPS input

The app listens for UDP packets on `127.0.0.1:5005` of the form:

```
Lat: <latitude> | Lon: <longitude>
```

Point your GPS feed (or a test script) at that address/port to drive the
live tracking.

### Output files

- **`gps_log.csv`** — one row per GPS fix: `timestamp_utc, lat, lon, x, y, row, col`.
- **`spectrum_log.csv`** — one row per saved capture: `capture_number, timestamp_utc, lat, lon, row, col, notes`, followed by one reflectance column per wavelength band.

## Controls

- **Save Spectrum + Notes** (toolbar / `Ctrl+S`) — save the spectrum at your
  current GPS fix with a notes prompt. Enabled after the first fix.
- **Open Files** — configure what each of the up to 4 display panels shows.
- **Collection Display** — toggle review mode: overlays the logged GPS track
  and spectrum captures from this session's CSVs on the map; toggle off to
  resume live tracking.
- Each plot panel has its own pan/zoom toolbar. The two spectrum plots share
  their x-axis (wavelength) but not their y-axis.
