"""
Đọc telemetry (RPM, voltage, current...) từ Pixhawk qua MAVLink.
"""

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from config.settings import settings, TelemetryConfig
from mavlink.connection import FlightControllerConnection

logger = logging.getLogger(__name__)


@dataclass
class TelemetrySnapshot:
    timestamp: float = field(default_factory=time.time)
    rpm: Optional[float] = None
    voltage: Optional[float] = None
    current: Optional[float] = None


class TelemetryReader:
    def __init__(self, connection: FlightControllerConnection, config: TelemetryConfig = None):
        self._connection = connection
        self._config = config or settings.telemetry
        self._snapshot = TelemetrySnapshot()
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        logger.info("TelemetryReader started")

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        logger.info("TelemetryReader stopped")

    def get_latest(self) -> TelemetrySnapshot:
        with self._lock:
            return TelemetrySnapshot(
                timestamp=self._snapshot.timestamp,
                rpm=self._snapshot.rpm,
                voltage=self._snapshot.voltage,
                current=self._snapshot.current,
            )

    def _poll_loop(self) -> None:
        mav = self._connection.get_mav_connection()
        period = 1.0 / self._config.sample_rate_hz

        while self._running:
            msg = mav.recv_match(blocking=False)
            if msg is not None:
                self._handle_message(msg)
            time.sleep(period)

    def _handle_message(self, msg) -> None:
        msg_type = msg.get_type()
        if msg_type == self._config.rpm_message:
            self._update_rpm(msg)
        elif msg_type == self._config.battery_message:
            self._update_battery(msg)

    def _update_rpm(self, msg) -> None:
        rpm_value = getattr(msg, "rpm1", None) or getattr(msg, "rpm", None)
        with self._lock:
            self._snapshot.timestamp = time.time()
            self._snapshot.rpm = rpm_value

    def _update_battery(self, msg) -> None:
        voltage = None
        if hasattr(msg, "voltages") and msg.voltages:
            valid_voltages = [v for v in msg.voltages if v != 65535]
            if valid_voltages:
                voltage = sum(valid_voltages) / 1000.0

        current = None
        if hasattr(msg, "current_battery") and msg.current_battery != -1:
            current = msg.current_battery / 100.0

        with self._lock:
            self._snapshot.timestamp = time.time()
            self._snapshot.voltage = voltage
            self._snapshot.current = current

    def debug_dump_message_types(self, duration_s: float = 5.0) -> list:
        mav = self._connection.get_mav_connection()
        seen = set()
        end_time = time.time() + duration_s
        while time.time() < end_time:
            msg = mav.recv_match(blocking=False)
            if msg is not None and msg.get_type() not in seen:
                seen.add(msg.get_type())
                logger.info("Message type seen: %s", msg.get_type())
            time.sleep(0.01)
        return sorted(seen)