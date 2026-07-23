"""
Entry point CLI cho motor-test bench (không cần GUI).
"""

import argparse
import logging
import sys
import time

import numpy as np

from config.settings import settings
from mavlink.connection import PixhawkConnection
from mavlink.actuator import Actuator
from mavlink.telemetry import TelemetryReader
from logger.csv_logger import CsvLogger
from analysis.identification import identify_static_map, estimate_delay

logger = logging.getLogger(__name__)


def run_ramp_test(actuator: Actuator, telemetry: TelemetryReader, csv_log: CsvLogger):
    filepath = csv_log.start(["timestamp", "pwm", "rpm", "voltage", "current"])
    pwm_min = settings.actuator.pwm_min
    pwm_max = settings.actuator.pwm_max
    step = settings.actuator.ramp_step
    interval = settings.actuator.ramp_interval_s

    pwm_values = []
    rpm_values = []

    try:
        for pwm in range(pwm_min, pwm_max + 1, step):
            actuator.set_pwm(pwm)
            time.sleep(interval)

            snap = telemetry.get_latest()
            csv_log.write_row({
                "timestamp": snap.timestamp, "pwm": pwm, "rpm": snap.rpm,
                "voltage": snap.voltage, "current": snap.current,
            })

            if snap.rpm is not None:
                pwm_values.append(pwm)
                rpm_values.append(snap.rpm)

            logger.info("PWM=%d  RPM=%s  V=%s  I=%s", pwm, snap.rpm, snap.voltage, snap.current)
    finally:
        actuator.stop()
        actuator.release()

    logger.info("Ramp test xong. Log ghi tại %s", filepath)
    return np.array(pwm_values), np.array(rpm_values)


def run_step_test(actuator: Actuator, telemetry: TelemetryReader, csv_log: CsvLogger,
                   step_pwm: int, hold_time_s: float):
    filepath = csv_log.start(["timestamp", "pwm", "rpm"])
    sample_period = 1.0 / settings.telemetry.sample_rate_hz

    pwm_signal, rpm_signal, t_signal = [], [], []

    t0 = time.time()
    actuator.set_pwm(step_pwm)

    try:
        while time.time() - t0 < hold_time_s:
            snap = telemetry.get_latest()
            elapsed = time.time() - t0

            csv_log.write_row({"timestamp": snap.timestamp, "pwm": step_pwm, "rpm": snap.rpm})

            t_signal.append(elapsed)
            pwm_signal.append(step_pwm)
            rpm_signal.append(snap.rpm if snap.rpm is not None else np.nan)

            time.sleep(sample_period)
    finally:
        actuator.stop()
        actuator.release()

    logger.info("Step test xong. Log ghi tại %s", filepath)
    return np.array(t_signal), np.array(pwm_signal), np.array(rpm_signal)


def main():
    parser = argparse.ArgumentParser(description="Motor test bench CLI")
    parser.add_argument("--mode", choices=["ramp", "step"], default="ramp")
    parser.add_argument("--step-pwm", type=int, default=1500)
    parser.add_argument("--hold-time", type=float, default=5.0)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    connection = PixhawkConnection()
    actuator = Actuator(connection)
    telemetry = TelemetryReader(connection)
    csv_log = CsvLogger()

    try:
        connection.connect()
        telemetry.start()
        time.sleep(0.5)

        if args.mode == "ramp":
            pwm_values, rpm_values = run_ramp_test(actuator, telemetry, csv_log)
            if len(pwm_values) >= 3:
                result = identify_static_map(pwm_values, rpm_values, degree=2)
                print("\n=== Kết quả nhận dạng quan hệ tĩnh RPM-PWM ===")
                print(f"Hệ số polynomial (bậc {result.degree}): {result.coeffs}")
                print(f"R^2 = {result.r_squared:.4f}")
            else:
                print("Không đủ dữ liệu hợp lệ để nhận dạng (kiểm tra telemetry RPM).")

        elif args.mode == "step":
            t, pwm, rpm = run_step_test(actuator, telemetry, csv_log, args.step_pwm, args.hold_time)
            valid = ~np.isnan(rpm)
            if valid.sum() >= 3:
                delay_result = estimate_delay(pwm[valid], rpm[valid], settings.telemetry.sample_rate_hz)
                print("\n=== Kết quả ước lượng delay ===")
                print(f"Delay: {delay_result.delay_samples} samples ({delay_result.delay_seconds:.4f} s)")
            else:
                print("Không đủ dữ liệu hợp lệ để ước lượng delay.")

    except Exception:
        logger.exception("Lỗi trong quá trình chạy test")
        sys.exit(1)
    finally:
        telemetry.stop()
        if connection.is_connected():
            connection.disconnect()


if __name__ == "__main__":
    main()
