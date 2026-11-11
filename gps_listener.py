import re
import socket

from PySide6.QtCore import QThread, Signal

_LAT_LON_REGEX = re.compile(r"Lat:\s*([0-9.-]+)\s*\|\s*Lon:\s*([0-9.-]+)")


def parse_lat_lon(message):
    """Extracts (lat, lon) from a "Lat: <lat> | Lon: <lon>" message (any
    surrounding text, e.g. a "[time]" prefix, is ignored). Returns None if
    the message doesn't contain one."""
    match = _LAT_LON_REGEX.search(message)
    if match is None:
        return None
    return float(match.group(1)), float(match.group(2))


class GpsListener(QThread):
    """
    Base class for background threads that receive GPS fixes and emit a Qt
    signal for each one, so the GUI thread never blocks on I/O. Subclasses
    implement run() and should loop while `self._running` is true.
    """

    fix_received = Signal(float, float, str)
    # Human-readable connection state (connected, lost, not found, ...).
    status_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = False

    def stop(self):
        self._running = False
        self.wait(1000)


class UdpGpsListener(GpsListener):
    """
    Listens for UDP "Lat: <lat> | Lon: <lon>" packets -- handy for driving
    the app from a test script or a GPS relay on another machine.
    """

    def __init__(self, udp_ip="127.0.0.1", udp_port=5005, parent=None):
        super().__init__(parent)
        self.udp_ip = udp_ip
        self.udp_port = udp_port

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((self.udp_ip, self.udp_port))
        sock.settimeout(0.2)

        self._running = True
        self.status_changed.emit(f"Listening for UDP GPS on {self.udp_ip}:{self.udp_port}")
        try:
            while self._running:
                try:
                    data, _addr = sock.recvfrom(1024)
                except socket.timeout:
                    continue

                message = data.decode("utf-8")
                lat_lon = parse_lat_lon(message)
                if lat_lon is not None:
                    self.fix_received.emit(*lat_lon, message)
        finally:
            sock.close()
