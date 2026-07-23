"""
Cấu hình tham số hệ thống cho motor-test bench.
"""

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class MavlinkConfig:
    connection_string: str = "/dev/ttyACM0"
    baudrate: int = 921600
    source_system: int = 255
    source_component: int = 0
    heartbeat_timeout: float = 5.0
    request_stream_rate_hz: int = 50


@dataclass
class ActuatorConfig:
    pwm_min: int = 1000
    pwm_max: int = 2000
    pwm_idle: int = 1000
    actuator_channel: int = 1
    ramp_step: int = 10
    ramp_interval_s: float = 0.5


@dataclass
class TelemetryConfig:
    sample_rate_hz: int = 50
    rpm_message: str = "RPM"
    battery_message: str = "BATTERY_STATUS"


@dataclass
class LoggerConfig:
    data_dir: Path = field(default_factory=lambda: Path("data"))
    filename_prefix: str = "motor_test"
    flush_every_n_rows: int = 20


@dataclass
class Settings:
    mavlink: MavlinkConfig = field(default_factory=MavlinkConfig)
    actuator: ActuatorConfig = field(default_factory=ActuatorConfig)
    telemetry: TelemetryConfig = field(default_factory=TelemetryConfig)
    logger: LoggerConfig = field(default_factory=LoggerConfig)

    def __post_init__(self):
        self.logger.data_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
