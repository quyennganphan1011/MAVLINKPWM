"""
Widget đồ thị realtime cho RPM/voltage/current theo thời gian.
"""

import time
from collections import deque

import pyqtgraph as pg
from PyQt5.QtWidgets import QWidget, QVBoxLayout


class RealtimePlotWidget(QWidget):
    def __init__(self, max_points: int = 300, parent=None):
        super().__init__(parent)
        self._max_points = max_points

        self._t = deque(maxlen=max_points)
        self._rpm = deque(maxlen=max_points)
        self._voltage = deque(maxlen=max_points)
        self._current = deque(maxlen=max_points)
        self._t0 = time.time()

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        pg.setConfigOptions(antialias=True)

        self._rpm_plot = pg.PlotWidget(title="RPM")
        self._rpm_plot.setLabel("left", "RPM")
        self._rpm_plot.setLabel("bottom", "Thời gian", "s")
        self._rpm_curve = self._rpm_plot.plot(pen=pg.mkPen(color="y", width=2))
        layout.addWidget(self._rpm_plot)

        self._battery_plot = pg.PlotWidget(title="Voltage / Current")
        self._battery_plot.setLabel("left", "Voltage (V) / Current (A)")
        self._battery_plot.setLabel("bottom", "Thời gian", "s")
        self._voltage_curve = self._battery_plot.plot(pen=pg.mkPen(color="c", width=2), name="Voltage")
        self._current_curve = self._battery_plot.plot(pen=pg.mkPen(color="m", width=2), name="Current")
        self._battery_plot.addLegend()
        layout.addWidget(self._battery_plot)

    def append_point(self, rpm=None, voltage=None, current=None) -> None:
        t = time.time() - self._t0
        self._t.append(t)
        self._rpm.append(rpm if rpm is not None else float("nan"))
        self._voltage.append(voltage if voltage is not None else float("nan"))
        self._current.append(current if current is not None else float("nan"))

        t_arr = list(self._t)
        self._rpm_curve.setData(t_arr, list(self._rpm))
        self._voltage_curve.setData(t_arr, list(self._voltage))
        self._current_curve.setData(t_arr, list(self._current))

    def clear(self) -> None:
        self._t.clear()
        self._rpm.clear()
        self._voltage.clear()
        self._current.clear()
        self._t0 = time.time()
        self._rpm_curve.setData([], [])
        self._voltage_curve.setData([], [])
        self._current_curve.setData([], [])
