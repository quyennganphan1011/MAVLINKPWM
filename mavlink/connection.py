"""
Quản lý kết nối MAVLink tới Pixhawk.
"""

import logging
import time
from abc import ABC, abstractmethod
from typing import Optional

from pymavlink import mavutil

from config.settings import settings, MavlinkConfig

logger = logging.getLogger(__name__)


class FlightControllerConnection(ABC):
    @abstractmethod
    def connect(self) -> None: ...

    @abstractmethod
    def disconnect(self) -> None: ...

    @abstractmethod
    def is_connected(self) -> bool: ...

    @abstractmethod
    def get_mav_connection(self):
        ...


class PixhawkConnection(FlightControllerConnection):
    def __init__(self, config: Optional[MavlinkConfig] = None):
        self._config = config or settings.mavlink
        self._conn = None
        self._connected = False

    def connect(self) -> None:
        logger.info("Connecting to Pixhawk at %s (baud=%s)...",
                    self._config.connection_string, self._config.baudrate)

        self._conn = mavutil.mavlink_connection(
            self._config.connection_string,
            baud=self._config.baudrate,
            source_system=self._config.source_system,
            source_component=self._config.source_component,
        )

        msg = self._conn.wait_heartbeat(timeout=self._config.heartbeat_timeout)
        if msg is None:
            raise TimeoutError(
                f"Không nhận được heartbeat trong {self._config.heartbeat_timeout}s"
            )

        self._connected = True
        logger.info(
            "Connected. system=%s component=%s",
            self._conn.target_system, self._conn.target_component,
        )
        self._request_data_streams()

    def _request_data_streams(self) -> None:
        rate_hz = self._config.request_stream_rate_hz
        self._conn.mav.request_data_stream_send(
            self._conn.target_system,
            self._conn.target_component,
            mavutil.mavlink.MAV_DATA_STREAM_ALL,
            rate_hz,
            1,
        )

    def disconnect(self) -> None:
        if self._conn is not None:
            self._conn.close()
        self._connected = False
        logger.info("Disconnected from Pixhawk.")

    def is_connected(self) -> bool:
        return self._connected

    def get_mav_connection(self):
        if not self._connected:
            raise RuntimeError("Chưa connect. Gọi connect() trước.")
        return self._conn


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    conn = PixhawkConnection()
    try:
        conn.connect()
        time.sleep(2)
    finally:
        conn.disconnect()
