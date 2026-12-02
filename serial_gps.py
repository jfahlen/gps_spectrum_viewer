import time
from functools import reduce

import serial
from serial.tools import list_ports

from gps_listener import GpsListener

# The BU-353N (and most USB NMEA pucks) talk at 4800 baud by default.
DEFAULT_BAUDRATE = 4800

# Substrings of a port's device path / description / manufacturer that mark
# it as a likely USB GPS receiver, used when no port is given explicitly.
# PL2303 is the Prolific USB-to-UART chip inside the BU-353N.
GPS_PORT_HINTS = ("pl2303", "prolific", "usbserial", "usbmodem", "gps", "u-blox")

# Serial read timeout, so the loop notices stop() promptly.
READ_TIMEOUT_SECONDS = 0.2

# Pause between attempts to find / reopen the port.
RETRY_DELAY_SECONDS = 2.0


def find_gps_port():
    """Returns the device path of the first serial port that looks like a
    USB GPS receiver, or None."""
    for port in list_ports.comports():
        haystack = " ".join(
            filter(None, (port.device, port.description, port.manufacturer))).lower()
        if any(hint in haystack for hint in GPS_PORT_HINTS):
            return port.device
    return None


def _checksum_ok(sentence):
    """Validates an NMEA sentence's "*hh" checksum (sentences without one
    are accepted as-is)."""
    body, star, checksum = sentence[1:].partition("*")
    if not star:
        return True
    try:
        expected = int(checksum[:2], 16)
    except ValueError:
        return False
    return reduce(lambda acc, ch: acc ^ ord(ch), body, 0) == expected


def _nmea_coord(value, hemisphere):
    """Converts NMEA "ddmm.mmmm" / "dddmm.mmmm" plus N/S/E/W to signed
    decimal degrees."""
    degrees_len = value.index(".") - 2
    degrees = float(value[:degrees_len]) + float(value[degrees_len:]) / 60.0
    return -degrees if hemisphere in ("S", "W") else degrees


def parse_nmea_fix(sentence):
    """Extracts (utc_time, lat, lon) from a valid-fix RMC or GGA sentence
    (any talker: $GP, $GN, $GL, ...). Returns None for other sentences,
    sentences without a fix, or malformed input."""
    sentence = sentence.strip()
    if not sentence.startswith("$") or not _checksum_ok(sentence):
        return None
    fields = sentence[1:].split("*")[0].split(",")
    kind = fields[0][2:]
    try:
        if kind == "RMC" and len(fields) > 6 and fields[2] == "A":
            return fields[1], _nmea_coord(fields[3], fields[4]), _nmea_coord(fields[5], fields[6])
        if kind == "GGA" and len(fields) > 6 and fields[6] not in ("", "0"):
            return fields[1], _nmea_coord(fields[2], fields[3]), _nmea_coord(fields[4], fields[5])
    except ValueError:
        return None
    return None


class SerialGpsListener(GpsListener):
    """
    Reads NMEA 0183 sentences from a USB/serial GPS receiver such as the
    GlobalSat BU-353N. Emits one fix per receiver epoch (RMC and GGA for the
    same UTC time are de-duplicated). If `port` is None, the first port that
    looks like a GPS receiver is used; the port is reopened automatically if
    the device is unplugged and plugged back in, until stop() is called.
    """

    def __init__(self, port=None, baudrate=DEFAULT_BAUDRATE, parent=None):
        super().__init__(parent)
        self.port = port
        self.baudrate = baudrate

    def run(self):
        self._running = True
        while self._running:
            port = self.port or find_gps_port()
            if port is None:
                self.status_changed.emit("Searching for USB GPS receiver...")
            else:
                try:
                    self._stream_from(port)
                except (serial.SerialException, OSError) as e:
                    self.status_changed.emit(f"USB GPS on {port} failed: {e}")
            if self._running:
                time.sleep(RETRY_DELAY_SECONDS)

    def _stream_from(self, port):
        with serial.Serial(port, self.baudrate, timeout=READ_TIMEOUT_SECONDS) as ser:
            self.status_changed.emit(f"Connected to USB GPS on {port}, waiting for fix...")
            last_fix_time = None
            while self._running:
                line = ser.readline()
                if not line:
                    continue
                message = line.decode("ascii", errors="replace").strip()
                fix = parse_nmea_fix(message)
                if fix is None:
                    continue
                utc_time, lat, lon = fix
                if utc_time and utc_time == last_fix_time:
                    continue
                last_fix_time = utc_time
                self.fix_received.emit(lat, lon, message)

    def stop(self):
        # Long enough for a pending read or retry sleep to finish.
        self._running = False
        self.wait(int((RETRY_DELAY_SECONDS + 1) * 1000))
