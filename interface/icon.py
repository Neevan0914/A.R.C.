"""The app icon: the A.R.C. ring, drawn at every size Windows asks for."""

from __future__ import annotations

import sys

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from interface import theme


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_draw(size))
    return icon


def _draw(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 64, size / 64)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.PANEL))
    painter.drawRoundedRect(QRectF(0, 0, 64, 64), 14, 14)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(
        QPen(QColor(theme.CYAN), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    )
    for start in (20, 140, 260):
        painter.drawArc(QRectF(12, 12, 40, 40), start * 16, 80 * 16)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.CYAN))
    painter.drawEllipse(QRectF(24, 24, 16, 16))
    painter.end()
    return pixmap


def set_taskbar_identity() -> None:
    """Without this, Windows groups the app under Python and shows Python's icon."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Neevan0914.ARC")
