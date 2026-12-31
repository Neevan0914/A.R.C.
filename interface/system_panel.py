"""Live CPU, memory and battery readings."""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from computer.system_info import SystemMonitor, SystemSnapshot
from interface import theme


class Bar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(6)
        self._percent = 0.0
        self._color = QColor(theme.CYAN)

    def set_value(self, percent: float, color: str = theme.CYAN) -> None:
        self._percent = max(0.0, min(100.0, percent))
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.BORDER))
        painter.drawRoundedRect(self.rect(), 3, 3)
        if self._percent > 0:
            width = max(6.0, self.width() * self._percent / 100)
            painter.setBrush(self._color)
            painter.drawRoundedRect(QRectF(0, 0, width, self.height()), 3, 3)


class Sparkline(QWidget):
    """The last minute of CPU use, one reading per second."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(48)
        self._values: deque[float] = deque(maxlen=60)

    def add(self, percent: float) -> None:
        self._values.append(percent)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = self.height() - 1.0
        painter.setPen(QPen(QColor(theme.BORDER), 1))
        painter.drawLine(QPointF(0, base), QPointF(self.width(), base))
        if len(self._values) < 2:
            return
        step = self.width() / (self._values.maxlen - 1)
        left = self.width() - step * (len(self._values) - 1)
        points = [
            QPointF(left + i * step, base - 1 - value / 100 * (base - 4))
            for i, value in enumerate(self._values)
        ]
        line = QPainterPath(points[0])
        for point in points[1:]:
            line.lineTo(point)
        area = QPainterPath(line)
        area.lineTo(points[-1].x(), base)
        area.lineTo(points[0].x(), base)
        shade = QColor(theme.CYAN)
        shade.setAlphaF(0.12)
        painter.fillPath(area, shade)
        painter.setPen(QPen(QColor(theme.CYAN), 1.5))
        painter.drawPath(line)


class Meter(QWidget):
    def __init__(self, name: str, graph: QWidget) -> None:
        super().__init__()
        self.value = QLabel("–", objectName="meterValue")
        self.detail = QLabel("", objectName="muted")
        top = QHBoxLayout()
        top.addWidget(QLabel(name))
        top.addStretch()
        top.addWidget(self.value)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addLayout(top)
        layout.addWidget(graph)
        layout.addWidget(self.detail)


class SystemPanel(QFrame):
    def __init__(self, monitor: SystemMonitor) -> None:
        super().__init__(objectName="panel")
        self._monitor = monitor
        self.setFixedWidth(236)
        self._cpu_graph, self._ram_bar, self._battery_bar = Sparkline(), Bar(), Bar()
        self.cpu = Meter("CPU", self._cpu_graph)
        self.cpu.detail.setText("Last 60 seconds")
        self.ram = Meter("Memory", self._ram_bar)
        self.battery = Meter("Battery", self._battery_bar)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(18)
        layout.addWidget(QLabel("System", objectName="panelTitle"))
        for meter in (self.cpu, self.ram, self.battery):
            layout.addWidget(meter)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def set_compact(self, compact: bool) -> None:
        """Leave out the CPU graph, to make room in a low window."""
        self.layout().setSpacing(10 if compact else 18)
        self._cpu_graph.setVisible(not compact)
        self.cpu.detail.setVisible(not compact)

    def refresh(self) -> None:
        self.show_snapshot(self._monitor.read())

    def show_snapshot(self, s: SystemSnapshot) -> None:
        self.cpu.value.setText(f"{s.cpu_percent:.0f}%")
        self._cpu_graph.add(s.cpu_percent)
        self.ram.value.setText(f"{s.ram_percent:.0f}%")
        self.ram.detail.setText(f"{s.ram_used_gb:.1f} of {s.ram_total_gb:.1f} GB used")
        self._ram_bar.set_value(s.ram_percent, theme.AMBER if s.ram_percent >= 90 else theme.CYAN)
        if s.battery_percent is None:
            self.battery.value.setText("–")
            self.battery.detail.setText("No battery detected")
            self._battery_bar.set_value(0)
        else:
            low = s.battery_percent <= 20 and not s.plugged_in
            self.battery.value.setText(f"{s.battery_percent:.0f}%")
            self.battery.detail.setText("Plugged in" if s.plugged_in else "On battery")
            self._battery_bar.set_value(s.battery_percent, theme.AMBER if low else theme.CYAN)
