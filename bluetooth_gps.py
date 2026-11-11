import asyncio

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

from gps_listener import GpsListener, parse_lat_lon

# Must match the TestGPS iPhone app's BLEBroadcaster exactly.
SERVICE_UUID = "9FA480E0-4967-4542-9390-D343DC5D04AE"
CHARACTERISTIC_UUID = "AF0BADB1-5B99-43CD-917A-A77BC549E3CC"

# How long each scan for the phone's advertisement lasts before retrying.
SCAN_TIMEOUT_SECONDS = 5.0

# Pause between reconnect attempts after a failed connect or a dropped link.
RETRY_DELAY_SECONDS = 2.0

# How often the connected loop checks for stop() / a dropped link.
POLL_INTERVAL_SECONDS = 0.2


class BluetoothGpsListener(GpsListener):
    """
    Receives fixes from the TestGPS iPhone app over Bluetooth Low Energy.
    The phone advertises SERVICE_UUID and pushes "[time] Lat: <lat> | Lon:
    <lon>" strings as notifications on CHARACTERISTIC_UUID; this scans for
    it, subscribes, and keeps reconnecting if the link drops (phone out of
    range, app backgrounded, ...) until stop() is called.
    """

    def run(self):
        self._running = True
        asyncio.run(self._run_async())

    async def _run_async(self):
        while self._running:
            self.status_changed.emit("Searching for iPhone GPS over Bluetooth...")
            device = None
            while self._running and device is None:
                device = await BleakScanner.find_device_by_filter(
                    lambda _device, adv: SERVICE_UUID.lower() in adv.service_uuids,
                    timeout=SCAN_TIMEOUT_SECONDS)
            if device is None:
                break

            try:
                await self._stream_from(device)
            except (BleakError, asyncio.TimeoutError, OSError) as e:
                self.status_changed.emit(f"iPhone GPS connection failed: {e}")

            if self._running:
                await asyncio.sleep(RETRY_DELAY_SECONDS)

    async def _stream_from(self, device):
        name = device.name or device.address
        async with BleakClient(device) as client:
            # The phone can expose the service more than once (e.g. left
            # over from an earlier app build), so bleak can't resolve the
            # characteristic by UUID alone -- subscribe to every match.
            characteristics = [
                characteristic
                for service in client.services if service.uuid == SERVICE_UUID.lower()
                for characteristic in service.characteristics
                if characteristic.uuid == CHARACTERISTIC_UUID.lower()
                and "notify" in characteristic.properties]
            if not characteristics:
                raise BleakError(f"{name} has no GPS characteristic {CHARACTERISTIC_UUID}")
            for characteristic in characteristics:
                await client.start_notify(characteristic, self._on_notification)
            self.status_changed.emit(f"Connected to {name}, waiting for fix...")
            while self._running and client.is_connected:
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
            if not client.is_connected:
                self.status_changed.emit(f"Lost connection to {name}, reconnecting...")

    def _on_notification(self, _characteristic, data):
        message = data.decode("utf-8", errors="replace")
        lat_lon = parse_lat_lon(message)
        if lat_lon is not None:
            self.fix_received.emit(*lat_lon, message)

    def stop(self):
        # Long enough for an in-progress scan to time out and the BLE link
        # to be torn down cleanly.
        self._running = False
        self.wait(int((SCAN_TIMEOUT_SECONDS + 1) * 1000))
