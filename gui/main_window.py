"""
Giao diện chính cho motor-test bench.
"""

import logging
from typing import Optional

from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSlider, QGroupBox, QFormLayout,
    QSpinBox,
)

from config.settings import settings
from mavlink.connection import FlightControllerConnection, PixhawkConnection
from mavlink.actuator import Actuator, PwmOutOfRangeError
from mavlink.telemetry import TelemetryReader
from logger.csv_logger import CsvLogger
from plot.realtime_plot import RealtimePlotWidget

logger = logging.getLogger(__name__)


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

        telemetry_group = QGroupBox("Telemetry")
        telemetry_form = QFormLayout(telemetry_group)
        self.rpm_label = QLabel("--")
        self.voltage_label = QLabel("--")
        self.current_label = QLabel("--")
        telemetry_form.addRow("RPM:", self.rpm_label)
        telemetry_form.addRow("Voltage:", self.voltage_label)
        telemetry_form.addRow("Current:", self.current_label)
        control_layout.addWidget(telemetry_group)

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
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(True)
            self._update_timer.start()
        except Exception as exc:
            logger.exception("Kết nối thất bại")
            self.status_label.setText(f"Trạng thái: lỗi ({exc})")

    def _on_disconnect_clicked(self) -> None:
        self._update_timer.stop()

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

    def _on_toggle_logging(self, checked: bool) -> None:
        self._is_logging = checked
        if checked:
            self._csv_logger.start(["timestamp", "pwm", "rpm", "voltage", "current"])
            self.start_btn.setText("Dừng ghi log")
        else:
            self._csv_logger.stop()
            self.start_btn.setText("Bắt đầu ghi log")

    def _on_stop_clicked(self) -> None:
        if self._actuator is not None:
            self._actuator.stop()
            self._actuator.release()
            idle = settings.actuator.pwm_idle
            self.pwm_slider.setValue(idle)
            self.pwm_spinbox.setValue(idle)

    def _on_update_tick(self) -> None:
        if self._telemetry is None:
            return

        snap = self._telemetry.get_latest()
        self.rpm_label.setText(f"{snap.rpm:.0f}" if snap.rpm is not None else "--")
        self.voltage_label.setText(f"{snap.voltage:.2f} V" if snap.voltage is not None else "--")
        self.current_label.setText(f"{snap.current:.2f} A" if snap.current is not None else "--")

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