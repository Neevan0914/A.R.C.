"""Animated ring: shows the AI's real state, and visualizes real sound."""

from __future__ import annotations

import math
from enum import Enum

from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from interface import theme


class AIState(Enum):
    CONNECTING = "Connecting to Ollama"
    OFFLINE = "Offline"
    READY = "Ready"
    LISTENING = "Listening. Start with “Arc”"
    SPEAKING = "Speaking"
    WAITING = "Processing"
    THINKING = "Thinking it through"
    ACTING = "Working on your computer"
    CONFIRMING = "Waiting for your confirmation"
    RESPONDING = "Responding"


# Rotation speed in degrees per second, and colour, for each state.
_LOOK = {
    AIState.CONNECTING: (60, theme.MUTED),
    AIState.OFFLINE: (0, "#4a5a73"),
    AIState.READY: (14, theme.CYAN),
    AIState.LISTENING: (30, theme.CYAN),
    AIState.SPEAKING: (30, theme.CYAN),
    AIState.WAITING: (190, theme.BLUE),
    AIState.THINKING: (120, theme.BLUE),
    AIState.ACTING: (150, theme.CYAN),
    AIState.CONFIRMING: (0, theme.AMBER),
    AIState.RESPONDING: (70, theme.CYAN),
}


class StatusRing(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(120, 120)
        self._resize = QVariantAnimation(self)
        self._resize.setDuration(250)
        self._resize.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._resize.valueChanged.connect(lambda size: self.setFixedSize(size, size))
        self._state = AIState.CONNECTING
        self._angle = 0.0
        self._speed = 0.0
        self._pulse = 0.0
        self._levels: list[float] = []  # the bars as drawn
        self._target: list[float] = []  # the latest sound
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance)
        self.set_state(self._state)

    @property
    def state(self) -> AIState:
        return self._state

    def set_state(self, state: AIState) -> None:
        self._state = state
        self.setAccessibleName(f"AI status: {state.value}")
        self._sync_timer()
        self.update()

    def set_compact(self, compact: bool) -> None:
        """Shrink once a conversation starts, to leave more room for it."""
        size = 92 if compact else 120
        if size != (self._resize.endValue() or 120):
            self._resize.stop()
            self._resize.setStartValue(self.width())
            self._resize.setEndValue(size)
            self._resize.start()

    def pulse(self) -> None:
        """Called for each piece of text that arrives from the model."""
        self._pulse = min(1.0, self._pulse + 0.35)

    def set_levels(self, levels: list[float]) -> None:
        """Strength of each frequency band, from the microphone or the voice."""
        self._target = levels
        if len(self._levels) != len(levels):
            self._levels = [0.0] * len(levels)
        self._sync_timer()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def _sync_timer(self) -> None:
        if self.isVisible() and not self._timer.isActive():
            self._clock.restart()
            self._timer.start()

    def _advance(self) -> None:
        elapsed = min(self._clock.restart() / 1000, 0.1)
        target = _LOOK[self._state][0]
        self._speed += (target - self._speed) * min(1.0, elapsed * 5)
        self._pulse *= max(0.0, 1 - elapsed * 4)
        self._angle = (self._angle + self._speed * elapsed) % 360
        for index, goal in enumerate(self._target):
            # Rise fast and fall slowly, so that speech looks smooth.
            pace = 25 if goal > self._levels[index] else 8
            self._levels[index] += (goal - self._levels[index]) * min(1.0, elapsed * pace)
        self._target = [goal * 0.8 for goal in self._target]  # fades when sound stops
        moving = self._speed >= 0.5 or max(self._levels, default=0) > 0.02
        if target == 0 and not moving:
            self._timer.stop()  # Nothing moves while offline, so don't use CPU.
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(_LOOK[self._state][1])
        painter.scale(self.width() / 120, self.height() / 120)
        center = QPointF(60, 60)

        def circle(radius: float) -> QRectF:
            return QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)

        def arc(radius: float, width: float, start: float, span: float, alpha: float) -> None:
            shade = QColor(color)
            shade.setAlphaF(alpha)
            painter.setPen(
                QPen(shade, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            )
            painter.drawArc(circle(radius), int(start * 16), int(span * 16))

        painter.setPen(QPen(QColor(theme.BORDER), 1.5))
        painter.drawEllipse(circle(54))
        for index in range(3):
            arc(54, 2.5, -self._angle + index * 120, 58, 0.95)
        for index in range(2):
            arc(43, 1.5, self._angle * 1.4 + index * 180, 105, 0.5)

        self._draw_bars(painter, center, color)
        fill = QColor(color)
        fill.setAlphaF(0.12 + 0.2 * self._pulse)
        painter.setPen(QPen(color, 1.5))
        painter.setBrush(fill)
        painter.drawEllipse(circle(22 + 8 * self._pulse))

    def _draw_bars(self, painter: QPainter, center: QPointF, color: QColor) -> None:
        """Low sounds at the bottom, high ones at the top, mirrored left and right."""
        count = len(self._levels)
        painter.setPen(
            QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        )
        for index, level in enumerate(self._levels):
            if level < 0.04:
                continue
            angle = math.pi * (index + 0.5) / count
            for side in (-1, 1):
                x, y = side * math.sin(angle), math.cos(angle)
                start, end = 26, 26 + 13 * level
                painter.drawLine(
                    QPointF(center.x() + x * start, center.y() + y * start),
                    QPointF(center.x() + x * end, center.y() + y * end),
                )
