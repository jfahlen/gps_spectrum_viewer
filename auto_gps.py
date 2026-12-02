import time

from serial.tools import list_ports

from bluetooth_gps import BluetoothGpsListener
from gps_listener import GpsListener
from serial_gps import DEFAULT_BAUDRATE, SerialGpsListener, find_gps_port

# How often to check whether a USB/serial GPS receiver is plugged in.
POLL_INTERVAL_SECONDS = 2.0


class AutoGpsListener(GpsListener):
    """
    Uses a USB/serial GPS receiver whenever one is plugged in, and the
    TestGPS iPhone app over Bluetooth otherwise. Re-checks every
    POLL_INTERVAL_SECONDS, so plugging the receiver in mid-session switches
    to it and unplugging it falls back to Bluetooth. Only one source runs at
    a time; its fixes and status are forwarded as this listener's own.
    """

    def __init__(self, port=None, baudrate=DEFAULT_BAUDRATE, parent=None):
        super().__init__(parent)
        self.port = port
        self.serial_listener = SerialGpsListener(port, baudrate)
        self.bluetooth_listener = BluetoothGpsListener()
        for listener in (self.serial_listener, self.bluetooth_listener):
            listener.fix_received.connect(self.fix_received)
            listener.status_changed.connect(self.status_changed)
        self._active = None

    def _serial_port_present(self):
        if self.port is None:
            return find_gps_port() is not None
        return any(p.device == self.port for p in list_ports.comports())

    def run(self):
        self._running = True
        while self._running:
            wanted = (self.serial_listener if self._serial_port_present()
                      else self.bluetooth_listener)
            if wanted is not self._active:
                if self._active is not None:
                    self._active.stop()
                self._active = wanted
                wanted.start()
            time.sleep(POLL_INTERVAL_SECONDS)
        if self._active is not None:
            self._active.stop()
            self._active = None

    def stop(self):
        # Long enough for the poll sleep plus the active source's own stop().
        self._running = False
        self.wait(int((POLL_INTERVAL_SECONDS + 8) * 1000))
