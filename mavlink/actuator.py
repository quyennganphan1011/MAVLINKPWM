"""
Gửi lệnh PWM tới actuator qua MAVLink (RC_CHANNELS_OVERRIDE).
"""

import logging
import time

from config.settings import settings, ActuatorConfig
from mavlink.connection import FlightControllerConnection

logger = logging.getLogger(__name__)

RC_OVERRIDE_KEEP_CURRENT = 65535
RC_OVERRIDE_NUM_CHANNELS = 8


class PwmOutOfRangeError(ValueError):
    pass


class Actuator:
    def __init__(self, connection: FlightControllerConnection, config: ActuatorConfig = None):
        self._connection = connection
        self._config = config or settings.actuator
        self._current_pwm = self._config.pwm_idle

    def set_pwm(self, pwm: int, channel: int = None) -> None:
        self._validate_pwm(pwm)
        channel = channel or self._config.actuator_channel

        mav = self._connection.get_mav_connection()
        channels = [RC_OVERRIDE_KEEP_CURRENT] * RC_OVERRIDE_NUM_CHANNELS
        channels[channel - 1] = pwm

        mav.mav.rc_channels_override_send(
            mav.target_system, mav.target_component, *channels,
        )
        self._current_pwm = pwm
        logger.debug("Set PWM=%d on channel=%d", pwm, channel)

    def ramp_to(self, target_pwm: int, channel: int = None) -> None:
        self._validate_pwm(target_pwm)
        step = self._config.ramp_step
        interval = self._config.ramp_interval_s

        current = self._current_pwm
        direction = 1 if target_pwm >= current else -1

        while current != target_pwm:
            current += direction * step
            if (direction == 1 and current > target_pwm) or (
                direction == -1 and current < target_pwm
            ):
                current = target_pwm
            self.set_pwm(current, channel)
            time.sleep(interval)

    def stop(self, channel: int = None) -> None:
        self.set_pwm(self._config.pwm_idle, channel)

    def release(self, channel: int = None) -> None:
        mav = self._connection.get_mav_connection()
        channel = channel or self._config.actuator_channel
        channels = [RC_OVERRIDE_KEEP_CURRENT] * RC_OVERRIDE_NUM_CHANNELS
        channels[channel - 1] = 0
        mav.mav.rc_channels_override_send(
            mav.target_system, mav.target_component, *channels,
        )

    def get_current_pwm(self) -> int:
        return self._current_pwm

    def _validate_pwm(self, pwm: int) -> None:
        if not (self._config.pwm_min <= pwm <= self._config.pwm_max):
            raise PwmOutOfRangeError(
                f"PWM={pwm} ngoài khoảng cho phép "
                f"[{self._config.pwm_min}, {self._config.pwm_max}]"
            )
