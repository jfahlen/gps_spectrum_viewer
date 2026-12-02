# GPS Spectrum Viewer

A field tool for linking a live GPS feed to hyperspectral imagery: watch your
position move across an RGB composite, additional display panels, and a
satellite basemap in real time, inspect the reflectance spectrum under your
current location or cursor, and save spectra with notes for later analysis.

![GPS Spectrum Viewer main window, annotated: RGB and satellite panels with the GPS marker, live and hover spectrum plots, and the toolbar buttons](docs/images/main_window_annotated.jpg)

## Features

- **Live GPS tracking** — reads fixes from a USB GPS receiver or an iPhone over Bluetooth and moves a marker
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
  Already-orthorectified AVIRIS-3/AVIRIS-5 `_RFL_ORT.nc` products are read
  as-is.
  Embedded per-band wavelengths are used automatically.

## Install

Install the app with either [`pipx`](https://pipx.pypa.io/) or
[`uv`](https://docs.astral.sh/uv/) -- both put it in its own isolated
environment (no manual virtualenv, and nothing else on your machine is
affected) and add a `gps-spectrum-viewer` command to your PATH.

**With `uv`** (install it once per
[its instructions](https://docs.astral.sh/uv/getting-started/installation/)
-- on macOS/Linux, `curl -LsSf https://astral.sh/uv/install.sh | sh`; on
Windows, `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`):

```
uv tool install git+git@github.jpl.nasa.gov:jfahlen/gps_spectrum_viewer.git
```

**With `pipx`** (install it once per
[its instructions](https://pipx.pypa.io/stable/installation/) -- on macOS,
`brew install pipx`; on Windows, `py -m pip install --user pipx` then
`py -m pipx ensurepath`):

```
pipx install git+git@github.jpl.nasa.gov:jfahlen/gps_spectrum_viewer.git
```

Either way, run it the same way as `python main.py` below, just with
`gps-spectrum-viewer` in place of `python main.py`:

```
gps-spectrum-viewer <spectral_cube_filename> [--extra-filename FILE]... [--wavelength-filename FILE] [--output-dir DIR]
```

Note: `rasterio` wraps GDAL, whose Windows wheels have occasionally had
DLL conflicts when mixed with a conda environment or another GDAL install
on PATH -- both tools' isolated environments avoid that by construction,
so this is only a concern if you install via plain `pip` instead.

Requires Python 3.9+. (This installs from the repository above, which is
on JPL's internal GitHub Enterprise -- reachable only from the JPL network/
VPN with access to that repo, not the public internet.)

## Requirements (for development)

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
before the main window opens. Its Session output field is prefilled with the
full path of the default `./session_<timestamp>/` folder; change it to record
somewhere else.

| Argument | Description |
|---|---|
| `spectral_cube_filename` | Path to the hyperspectral/multispectral cube (GeoTIFF, or an AVIRIS/EMIT-DAAC netCDF4 file). GPS tracking, hovering, and spectrum capture always read from this file. It also establishes the session's georeferencing (CRS/transform/extent) by default. If its CRS is geographic (e.g. a netCDF4 ortho grid), the session automatically works in a computed UTM zone instead. |
| `--extra-filename` | Path to an additional display-only file (e.g. a single-band match-filter image). May be given multiple times, up to the remaining panel budget (4 panels total, including the cube itself). |
| `--wavelength-filename` | Path to a `.npy` file of per-band wavelengths (nm) matching the cube's band order. Optional if the cube is a netCDF4 file with embedded wavelengths; required otherwise. An explicit value here always overrides a file's own embedded wavelengths. |
| `--output-dir` | Directory for this session's `gps_log.csv` and `spectrum_log.csv`. Defaults to `./session_<timestamp>/`. If the folder already has logs from a previous session, a startup warning lets you append to them, choose another folder, or quit. |

On startup the default panels show the spectral cube (as a true-color RGB
composite of the bands nearest 641, 552, and 462 nm)
plus a satellite basemap; use the **Open Files** toolbar button to change
any panel's file, type, or band selection at runtime -- any panel can
independently load a GeoTIFF or a netCDF4 file, in any mix. The panel
showing the spectral cube is labeled in both the startup dialog and Open
Files to make clear it's the one feeding hover/save-spectrum -- though
editing what any panel *displays* never changes what's used for those
features, since they always read from the original cube file.

### GPS input

By default the app picks its GPS feed automatically: if a **USB/serial GPS
receiver** (e.g. the GlobalSat BU-353N) is plugged in, it's used; otherwise
the app listens for the [SimpleGPSoverBluetooth](https://github.com/jfahlen/SimpleGPSoverBluetooth) iPhone app over Bluetooth Low Energy. If
both are available, the USB receiver wins. The choice is re-checked every
couple of seconds, so plugging the receiver in mid-session switches to it and
unplugging it falls back to Bluetooth. The toolbar status shows which source
is active and whether it's searching, connected, or waiting for a fix.

| Option | Description |
|---|---|
| `--gps-source {auto,bluetooth,serial,udp}` | GPS feed to use (default `auto`). `bluetooth` / `serial` force one source. |
| `--gps-port PORT` | Serial port for the USB receiver. Auto-detected if omitted. |
| `--gps-baudrate N` | Baud rate for the USB receiver (default `4800`). |

**USB receiver:** the app reads NMEA sentences (RMC/GGA) and finds the port
automatically (on macOS it shows up as e.g. `/dev/cu.PL2303G-USBtoUART210`);
pass `--gps-port` if you have several serial devices. Unplugging and
replugging the receiver reconnects on its own. Close the vendor's GPS Info
app first -- only one program can hold the port.

**iPhone over Bluetooth:** start recording in the TestGPS app; the viewer
scans for it (no pairing needed), connects, and reconnects on its own if the
link drops. The phone sends a fix at the app's "Record every" interval. The
first time, macOS will ask to allow Bluetooth access for your terminal (or
whichever app launches the viewer) -- approve it in System Settings >
Privacy & Security > Bluetooth.

With `--gps-source udp`, the app instead listens for UDP packets on
`127.0.0.1:5005` of the form:

```
Lat: <latitude> | Lon: <longitude>
```

That's handy for driving the app from a test script.

### Output files

- **`gps_log.csv`** — one row per GPS fix: `timestamp_utc, lat, lon, x, y, row, col`.
- **`spectrum_log.csv`** — one row per saved capture: `capture_number, timestamp_local, timestamp_utc, lat, lon, row, col, notes, source_file` (`timestamp_local` is the computer's local time with its UTC offset; `source_file` is the full path of the spectral data cube the spectrum was read from), followed by one reflectance column per wavelength band.

## Controls

- **Save Spectrum + Notes** (toolbar / `Ctrl+S`) — save the spectrum at your
  current GPS fix with a notes prompt. Enabled after the first fix.
- **Open Files** — configure what each of the up to 4 display panels shows.
- **Collection Display** — toggle review mode: overlays the logged GPS track
  and spectrum captures from this session's CSVs on the map; toggle off to
  resume live tracking.
- Each plot panel has its own pan/zoom toolbar. The two spectrum plots share
  their x-axis (wavelength) but not their y-axis.
