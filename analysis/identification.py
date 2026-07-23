"""
Nhận dạng mô hình động cơ: quan hệ tĩnh RPM-PWM, độ trễ, hàm truyền bậc nhất.
"""

import logging
from dataclasses import dataclass

import numpy as np
from scipy import optimize

logger = logging.getLogger(__name__)


@dataclass
class StaticMapResult:
    coeffs: np.ndarray
    degree: int
    r_squared: float

    def predict(self, pwm):
        return np.polyval(self.coeffs, pwm)


@dataclass
class DelayResult:
    delay_samples: int
    delay_seconds: float


@dataclass
class FirstOrderModel:
    gain_k: float
    tau: float
    dead_time_s: float
    rise_time_s: float
    residual_rms: float

    def step_response(self, t: np.ndarray, step_size: float) -> np.ndarray:
        y = np.zeros_like(t)
        mask = t >= self.dead_time_s
        t_shifted = t[mask] - self.dead_time_s
        y[mask] = step_size * self.gain_k * (1 - np.exp(-t_shifted / self.tau))
        return y


def identify_static_map(pwm: np.ndarray, rpm: np.ndarray, degree: int = 2) -> StaticMapResult:
    pwm = np.asarray(pwm, dtype=float)
    rpm = np.asarray(rpm, dtype=float)

    coeffs = np.polyfit(pwm, rpm, deg=degree)
    predicted = np.polyval(coeffs, pwm)

    ss_res = np.sum((rpm - predicted) ** 2)
    ss_tot = np.sum((rpm - np.mean(rpm)) ** 2)
    r_squared = 1 - ss_res / ss_tot if ss_tot > 0 else float("nan")

    logger.info("Static map fit: degree=%d, R^2=%.4f", degree, r_squared)
    return StaticMapResult(coeffs=coeffs, degree=degree, r_squared=r_squared)


def estimate_delay(pwm_step: np.ndarray, rpm_response: np.ndarray, sample_rate_hz: float) -> DelayResult:
    pwm_step = np.asarray(pwm_step, dtype=float)
    rpm_response = np.asarray(rpm_response, dtype=float)

    pwm_norm = pwm_step - np.mean(pwm_step)
    rpm_norm = rpm_response - np.mean(rpm_response)

    correlation = np.correlate(rpm_norm, pwm_norm, mode="full")
    lags = np.arange(-len(pwm_norm) + 1, len(pwm_norm))

    valid = lags >= 0
    best_lag = lags[valid][np.argmax(correlation[valid])]

    delay_seconds = best_lag / sample_rate_hz
    logger.info("Estimated delay: %d samples (%.4f s)", best_lag, delay_seconds)
    return DelayResult(delay_samples=int(best_lag), delay_seconds=float(delay_seconds))


def identify_first_order(t: np.ndarray, rpm_response: np.ndarray, step_size: float,
                          initial_rpm: float = 0.0) -> FirstOrderModel:
    t = np.asarray(t, dtype=float)
    y = np.asarray(rpm_response, dtype=float) - initial_rpm

    def model(t, k, tau, dead_time):
        y_pred = np.zeros_like(t)
        mask = t >= dead_time
        t_shifted = t[mask] - dead_time
        y_pred[mask] = step_size * k * (1 - np.exp(-t_shifted / tau))
        return y_pred

    steady_state = np.mean(y[-max(5, len(y) // 10):])
    k_guess = steady_state / step_size if step_size != 0 else 1.0
    tau_guess = _estimate_tau_63_percent(t, y, steady_state)
    dead_time_guess = _estimate_dead_time(t, y, steady_state)

    try:
        popt, _ = optimize.curve_fit(
            model, t, y,
            p0=[k_guess, tau_guess, dead_time_guess],
            bounds=([0, 1e-4, 0], [np.inf, np.inf, t[-1]]),
        )
    except RuntimeError as exc:
        logger.warning("curve_fit không hội tụ, dùng giá trị initial guess: %s", exc)
        popt = [k_guess, tau_guess, dead_time_guess]

    k_fit, tau_fit, dead_time_fit = popt
    y_pred = model(t, *popt)
    residual_rms = float(np.sqrt(np.mean((y - y_pred) ** 2)))
    rise_time = 2.2 * tau_fit

    logger.info(
        "First-order model: K=%.4f, tau=%.4f s, dead_time=%.4f s, RMS residual=%.4f",
        k_fit, tau_fit, dead_time_fit, residual_rms,
    )

    return FirstOrderModel(
        gain_k=float(k_fit), tau=float(tau_fit), dead_time_s=float(dead_time_fit),
        rise_time_s=float(rise_time), residual_rms=residual_rms,
    )


def _estimate_tau_63_percent(t: np.ndarray, y: np.ndarray, steady_state: float) -> float:
    target = 0.632 * steady_state
    idx = np.argmax(y >= target) if steady_state > 0 else np.argmax(y <= target)
    return max(t[idx], 1e-3)


def _estimate_dead_time(t: np.ndarray, y: np.ndarray, steady_state: float) -> float:
    threshold = 0.05 * abs(steady_state)
    idx = np.argmax(np.abs(y) >= threshold)
    return t[idx]
