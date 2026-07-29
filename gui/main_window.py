"""
Giao diện chính cho motor-test bench.
"""

import logging
from typing import Optional

from PyQt5.QtCore import QTimer, Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QLabel, QSlider, QGroupBox, QFormLayout,
    QSpinBox, QApplication, QTextEdit,
)

from config.settings import settings
from mavlink.connection import FlightControllerConnection, PixhawkConnection
from mavlink.actuator import Actuator, PwmOutOfRangeError
from mavlink.telemetry import TelemetryReader
from logger.csv_logger import CsvLogger
from plot.realtime_plot import RealtimePlotWidget

logger = logging.getLogger(__name__)

# 0% = 1100us, 100% = 1940us, quy đổi tuyến tính
THROTTLE_PWM_MIN = 1100
THROTTLE_PWM_MAX = 1940
THROTTLE_PERCENT_PRESETS = [
    33, 35, 37, 39, 42, 45, 48, 51, 54, 57, 60,
    63, 66, 69, 72, 75, 78, 81, 84, 87, 90, 100,
]


def percent_to_pwm(percent: float) -> int:
    span = THROTTLE_PWM_MAX - THROTTLE_PWM_MIN
    return round(THROTTLE_PWM_MIN + (percent / 100.0) * span)


# Ngưỡng dòng an toàn cho X6SE (Imax datasheet = 60A/3s) — chừa buffer để tự cắt trước khi chạm max
CURRENT_WARNING_A = 50.0
CURRENT_CUTOFF_A = 58.0


class MessageScanThread(QThread):
    """Chạy debug_dump_message_types trong thread riêng để không đứng GUI."""
    finished_scan = pyqtSignal(list)

    def __init__(self, telemetry: TelemetryReader, duration_s: float = 5.0, parent=None):
        super().__init__(parent)
        self._telemetry = telemetry
        self._duration_s = duration_s

    def run(self) -> None:
        result = self._telemetry.debug_dump_message_types(duration_s=self._duration_s)
        self.finished_scan.emit(result)


class MainWindow(QMainWindow):
    def __init__(self, connection: Optional[FlightControllerConnection] = None):
        super().__init__()
        self.setWindowTitle("Motor Test Bench")
        self.resize(1000, 650)

        self._connection = connection or PixhawkConnection()
        self._actuator: Optional[Actuator] = None
        self._telemetry: Optional[TelemetryReader] = None
        self._csv_logger = CsvLogger()
        self._is_logging = False

        self._update_timer = QTimer(self)
        self._update_timer.setInterval(int(1000 / settings.telemetry.sample_rate_hz))
        self._update_timer.timeout.connect(self._on_update_tick)

        # Step-test tự động: danh sách (pwm_us, thời gian giữ (s))
        self._step_sequence = [
            (1000, 3),
            (1100, 5),
            (1300, 5),
            (1500, 5),
            (1700, 5),
            (1940, 5),
            (1000, 0),
        ]
        self._step_index = -1
        self._step_remaining_ms = 0
        self._sequence_running = False
        self._sequence_timer = QTimer(self)
        self._sequence_timer.setInterval(100)  # tick mỗi 100ms để đếm ngược mượt
        self._sequence_timer.timeout.connect(self._on_sequence_tick)

        self._overcurrent_tripped = False
        self._scan_thread: Optional[MessageScanThread] = None

        self._build_ui()

    def _build_ui(self) -> None:
        central = QWidget()
        root_layout = QHBoxLayout(central)

        control_panel = QWidget()
        control_layout = QVBoxLayout(control_panel)

        self.connect_btn = QPushButton("Kết nối Pixhawk")
        self.connect_btn.clicked.connect(self._on_connect_clicked)
        control_layout.addWidget(self.connect_btn)

        self.disconnect_btn = QPushButton("Hủy kết nối")
        self.disconnect_btn.setEnabled(False)
        self.disconnect_btn.clicked.connect(self._on_disconnect_clicked)
        control_layout.addWidget(self.disconnect_btn)

        self.status_label = QLabel("Trạng thái: chưa kết nối")
        control_layout.addWidget(self.status_label)

        pwm_group = QGroupBox("PWM")
        pwm_form = QFormLayout(pwm_group)

        self.pwm_slider = QSlider(Qt.Horizontal)
        self.pwm_slider.setMinimum(settings.actuator.pwm_min)
        self.pwm_slider.setMaximum(settings.actuator.pwm_max)
        self.pwm_slider.setValue(settings.actuator.pwm_idle)
        self.pwm_slider.setEnabled(False)
        self.pwm_slider.valueChanged.connect(self._on_pwm_slider_changed)

        self.pwm_spinbox = QSpinBox()
        self.pwm_spinbox.setMinimum(settings.actuator.pwm_min)
        self.pwm_spinbox.setMaximum(settings.actuator.pwm_max)
        self.pwm_spinbox.setValue(settings.actuator.pwm_idle)
        self.pwm_spinbox.setEnabled(False)
        self.pwm_spinbox.setSingleStep(settings.actuator.ramp_step)
        self.pwm_spinbox.editingFinished.connect(self._on_pwm_spinbox_changed)

        pwm_form.addRow("PWM:", self.pwm_slider)
        pwm_form.addRow("Nhập tay:", self.pwm_spinbox)
        control_layout.addWidget(pwm_group)

        throttle_group = QGroupBox("Ga nhanh (%)")
        throttle_grid = QGridLayout(throttle_group)
        self.throttle_buttons = []
        columns = 4
        for i, percent in enumerate(THROTTLE_PERCENT_PRESETS):
            pwm_value = percent_to_pwm(percent)
            btn = QPushButton(f"{percent}%")
            btn.setEnabled(False)
            btn.setToolTip(f"{pwm_value}µs")
            btn.clicked.connect(
                lambda checked=False, p=pwm_value: self._on_throttle_preset_clicked(p)
            )
            self.throttle_buttons.append(btn)
            row, col = divmod(i, columns)
            throttle_grid.addWidget(btn, row, col)
        control_layout.addWidget(throttle_group)

        telemetry_group = QGroupBox("Telemetry")
        telemetry_form = QFormLayout(telemetry_group)
        self.rpm_label = QLabel("--")
        self.voltage_label = QLabel("--")
        self.current_label = QLabel("--")
        telemetry_form.addRow("RPM:", self.rpm_label)
        telemetry_form.addRow("Voltage:", self.voltage_label)
        telemetry_form.addRow("Current:", self.current_label)
        control_layout.addWidget(telemetry_group)

        debug_group = QGroupBox("Debug")
        debug_layout = QVBoxLayout(debug_group)
        self.debug_scan_btn = QPushButton("Xem loại message (5s)")
        self.debug_scan_btn.setEnabled(False)
        self.debug_scan_btn.clicked.connect(self._on_debug_scan_clicked)
        debug_layout.addWidget(self.debug_scan_btn)

        self.debug_output = QTextEdit()
        self.debug_output.setReadOnly(True)
        self.debug_output.setMaximumHeight(100)
        self.debug_output.setPlaceholderText("Bấm nút trên để xem các loại MAVLink message Pixhawk đang gửi về...")
        debug_layout.addWidget(self.debug_output)
        control_layout.addWidget(debug_group)

        step_group = QGroupBox("Step Test (tự động)")
        step_layout = QVBoxLayout(step_group)

        self.sequence_btn = QPushButton("Bắt đầu Step Test")
        self.sequence_btn.setEnabled(False)
        self.sequence_btn.clicked.connect(self._on_toggle_sequence)
        step_layout.addWidget(self.sequence_btn)

        self.sequence_status_label = QLabel("Chưa chạy")
        step_layout.addWidget(self.sequence_status_label)

        self.sequence_countdown_label = QLabel("--")
        font = self.sequence_countdown_label.font()
        font.setPointSize(font.pointSize() + 6)
        font.setBold(True)
        self.sequence_countdown_label.setFont(font)
        self.sequence_countdown_label.setAlignment(Qt.AlignCenter)
        step_layout.addWidget(self.sequence_countdown_label)

        control_layout.addWidget(step_group)

        self.start_btn = QPushButton("Bắt đầu ghi log")
        self.start_btn.setCheckable(True)
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(self._on_toggle_logging)
        control_layout.addWidget(self.start_btn)

        self.stop_btn = QPushButton("STOP (an toàn)")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop_clicked)
        control_layout.addWidget(self.stop_btn)

        control_layout.addStretch()

        self.plot_widget = RealtimePlotWidget()

        root_layout.addWidget(control_panel, stretch=0)
        root_layout.addWidget(self.plot_widget, stretch=1)

        self.setCentralWidget(central)

    def _on_connect_clicked(self) -> None:
        try:
            self._connection.connect()
            self._actuator = Actuator(self._connection)
            self._telemetry = TelemetryReader(self._connection)
            self._telemetry.start()

            self.status_label.setText("Trạng thái: đã kết nối")
            self.connect_btn.setEnabled(False)
            self.disconnect_btn.setEnabled(True)
            self.pwm_slider.setEnabled(True)
            self.pwm_spinbox.setEnabled(True)
            for btn in self.throttle_buttons:
                btn.setEnabled(True)
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(True)
            self.sequence_btn.setEnabled(True)
            self.debug_scan_btn.setEnabled(True)
            self._update_timer.start()
        except Exception as exc:
            logger.exception("Kết nối thất bại")
            self.status_label.setText(f"Trạng thái: lỗi ({exc})")

    def _on_disconnect_clicked(self) -> None:
        self._update_timer.stop()
        self._stop_sequence(reason="Đã ngắt kết nối")

        if self._is_logging:
            self._csv_logger.stop()
            self._is_logging = False
            self.start_btn.setChecked(False)
            self.start_btn.setText("Bắt đầu ghi log")

        if self._actuator is not None:
            self._actuator.stop()
            self._actuator.release()

        if self._telemetry is not None:
            self._telemetry.stop()
            self._telemetry = None

        if self._connection.is_connected():
            self._connection.disconnect()
        self._actuator = None

        idle = settings.actuator.pwm_idle
        self.pwm_slider.setValue(idle)
        self.pwm_spinbox.setValue(idle)
        self.rpm_label.setText("--")
        self.voltage_label.setText("--")
        self.current_label.setText("--")

        self.status_label.setText("Trạng thái: chưa kết nối")
        self.connect_btn.setEnabled(True)
        self.disconnect_btn.setEnabled(False)
        self.pwm_slider.setEnabled(False)
        self.pwm_spinbox.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.sequence_btn.setEnabled(False)
        self.debug_scan_btn.setEnabled(False)
        for btn in self.throttle_buttons:
            btn.setEnabled(False)

    def _on_pwm_slider_changed(self, value: int) -> None:
        self.pwm_spinbox.blockSignals(True)
        self.pwm_spinbox.setValue(value)
        self.pwm_spinbox.blockSignals(False)
        self._apply_pwm(value)

    def _on_pwm_spinbox_changed(self) -> None:
        value = self.pwm_spinbox.value()
        self.pwm_slider.blockSignals(True)
        self.pwm_slider.setValue(value)
        self.pwm_slider.blockSignals(False)
        self._apply_pwm(value)

    def _apply_pwm(self, value: int) -> None:
        if self._actuator is not None:
            try:
                self._actuator.set_pwm(value)
            except PwmOutOfRangeError as exc:
                logger.warning("PWM ngoài khoảng: %s", exc)

    def _on_throttle_preset_clicked(self, pwm_value: int) -> None:
        if self._sequence_running:
            return  # tránh xung đột PWM khi Step Test đang tự chạy
        self.pwm_slider.blockSignals(True)
        self.pwm_slider.setValue(pwm_value)
        self.pwm_slider.blockSignals(False)
        self.pwm_spinbox.blockSignals(True)
        self.pwm_spinbox.setValue(pwm_value)
        self.pwm_spinbox.blockSignals(False)
        self._apply_pwm(pwm_value)

    def _on_toggle_logging(self, checked: bool) -> None:
        self._is_logging = checked
        if checked:
            self._csv_logger.start(["timestamp", "pwm", "rpm", "voltage", "current"])
            self.start_btn.setText("Dừng ghi log")
        else:
            self._csv_logger.stop()
            self.start_btn.setText("Bắt đầu ghi log")

    def _trigger_overcurrent_cutoff(self, current_value: float) -> None:
        self._overcurrent_tripped = True
        logger.warning("AUTO-CUTOFF: current %.2fA vượt ngưỡng %.1fA", current_value, CURRENT_CUTOFF_A)
        self._stop_sequence(reason=f"TỰ ĐỘNG DỪNG — Current {current_value:.1f}A vượt ngưỡng")
        if self._actuator is not None:
            self._actuator.stop()
            self._actuator.release()
            idle = settings.actuator.pwm_idle
            self.pwm_slider.blockSignals(True)
            self.pwm_slider.setValue(idle)
            self.pwm_slider.blockSignals(False)
            self.pwm_spinbox.blockSignals(True)
            self.pwm_spinbox.setValue(idle)
            self.pwm_spinbox.blockSignals(False)
        self.status_label.setText(
            f"Trạng thái: TỰ ĐỘNG DỪNG — Current {current_value:.1f}A vượt {CURRENT_CUTOFF_A:.0f}A"
        )
        QApplication.beep()

    def _on_stop_clicked(self) -> None:
        self._stop_sequence(reason="Đã STOP khẩn cấp")
        if self._actuator is not None:
            self._actuator.stop()
            self._actuator.release()
            idle = settings.actuator.pwm_idle
            self.pwm_slider.setValue(idle)
            self.pwm_spinbox.setValue(idle)

    def _on_debug_scan_clicked(self) -> None:
        if self._telemetry is None or self._scan_thread is not None:
            return
        self.debug_scan_btn.setEnabled(False)
        self.debug_output.setPlainText("Đang quét message trong 5 giây...")
        self._scan_thread = MessageScanThread(self._telemetry, duration_s=5.0, parent=self)
        self._scan_thread.finished_scan.connect(self._on_debug_scan_finished)
        self._scan_thread.start()

    def _on_debug_scan_finished(self, message_types: list) -> None:
        if message_types:
            self.debug_output.setPlainText("\n".join(message_types))
        else:
            self.debug_output.setPlainText("(Không nhận được message nào trong 5s)")
        self.debug_scan_btn.setEnabled(self._telemetry is not None)
        self._scan_thread = None

    def _on_toggle_sequence(self) -> None:
        if self._sequence_running:
            self._stop_sequence(reason="Đã dừng thủ công")
        else:
            self._start_sequence()

    def _start_sequence(self) -> None:
        if not self._step_sequence:
            return
        self._sequence_running = True
        self.sequence_btn.setText("Dừng Step Test")
        # Khoá chỉnh PWM tay trong lúc chạy sequence để tránh xung đột
        self.pwm_slider.setEnabled(False)
        self.pwm_spinbox.setEnabled(False)
        self._step_index = -1
        self._advance_step()
        self._sequence_timer.start()

    def _stop_sequence(self, reason: str = "") -> None:
        if not self._sequence_running and self._step_index == -1:
            return
        self._sequence_running = False
        self._sequence_timer.stop()
        self._step_index = -1
        self.sequence_btn.setText("Bắt đầu Step Test")
        self.sequence_countdown_label.setText("--")
        self.sequence_status_label.setText(reason or "Chưa chạy")
        self.pwm_slider.setEnabled(self._actuator is not None)
        self.pwm_spinbox.setEnabled(self._actuator is not None)

    def _advance_step(self) -> None:
        self._step_index += 1
        if self._step_index >= len(self._step_sequence):
            self._stop_sequence(reason="Hoàn tất Step Test")
            QApplication.beep()
            return

        pwm_value, hold_seconds = self._step_sequence[self._step_index]
        self._step_remaining_ms = hold_seconds * 1000
        self._apply_pwm(pwm_value)
        self.pwm_slider.blockSignals(True)
        self.pwm_slider.setValue(pwm_value)
        self.pwm_slider.blockSignals(False)
        self.pwm_spinbox.blockSignals(True)
        self.pwm_spinbox.setValue(pwm_value)
        self.pwm_spinbox.blockSignals(False)

        self.sequence_status_label.setText(
            f"Bước {self._step_index + 1}/{len(self._step_sequence)} — PWM {pwm_value}µs"
        )
        QApplication.beep()

    def _on_sequence_tick(self) -> None:
        self._step_remaining_ms -= self._sequence_timer.interval()
        if self._step_remaining_ms <= 0:
            self._advance_step()
        else:
            self.sequence_countdown_label.setText(f"{self._step_remaining_ms / 1000:.1f}s")

    def _on_update_tick(self) -> None:
        if self._telemetry is None:
            return

        snap = self._telemetry.get_latest()
        self.rpm_label.setText(f"{snap.rpm:.0f}" if snap.rpm is not None else "--")
        self.voltage_label.setText(f"{snap.voltage:.2f} V" if snap.voltage is not None else "--")
        self.current_label.setText(f"{snap.current:.2f} A" if snap.current is not None else "--")

        if snap.current is not None and snap.current >= CURRENT_CUTOFF_A:
            self.current_label.setStyleSheet("color: red; font-weight: bold;")
            if not self._overcurrent_tripped:
                self._trigger_overcurrent_cutoff(snap.current)
        elif snap.current is not None and snap.current >= CURRENT_WARNING_A:
            self.current_label.setStyleSheet("color: #cc7a00; font-weight: bold;")
            self._overcurrent_tripped = False
        else:
            self.current_label.setStyleSheet("")
            self._overcurrent_tripped = False

        self.plot_widget.append_point(rpm=snap.rpm, voltage=snap.voltage, current=snap.current)

        if self._is_logging:
            self._csv_logger.write_row({
                "timestamp": snap.timestamp,
                "pwm": self._actuator.get_current_pwm() if self._actuator else None,
                "rpm": snap.rpm,
                "voltage": snap.voltage,
                "current": snap.current,
            })

    def closeEvent(self, event) -> None:
        if self._is_logging:
            self._csv_logger.stop()
        if self._telemetry is not None:
            self._telemetry.stop()
        if self._actuator is not None:
            self._actuator.stop()
            self._actuator.release()
        if self._connection.is_connected():
            self._connection.disconnect()
        super().closeEvent(event)


def main() -> None:
    import sys
    from PyQt5.QtWidgets import QApplication

    logging.basicConfig(level=logging.INFO)
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()