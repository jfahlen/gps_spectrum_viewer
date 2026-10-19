import re
import socket

from PySide6.QtCore import QThread, Signal


class GpsListener(QThread):
    """
    Background thread that listens for UDP "Lat: <lat> | Lon: <lon>" packets
    and emits a Qt signal for each parsed fix, so the GUI thread never blocks
    on socket I/O.
    """

    fix_received = Signal(float, float, str)

    def __init__(self, udp_ip="127.0.0.1", udp_port=5005, parent=None):
        super().__init__(parent)
        self.udp_ip = udp_ip
        self.udp_port = udp_port
        self._regex = re.compile(r"Lat:\s*([0-9.-]+)\s*\|\s*Lon:\s*([0-9.-]+)")
        self._running = False

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((self.udp_ip, self.udp_port))
        sock.settimeout(0.2)

        self._running = True
        try:
            while self._running:
                try:
                    data, _addr = sock.recvfrom(1024)
                except socket.timeout:
                    continue

                message = data.decode("utf-8")
                match = self._regex.search(message)
                if match:
                    lat = float(match.group(1))
                    lon = float(match.group(2))
                    self.fix_received.emit(lat, lon, message)
        finally:
            sock.close()

    def stop(self):
        self._running = False
        self.wait(1000)
