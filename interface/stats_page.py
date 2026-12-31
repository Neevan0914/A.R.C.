"""The page in Settings with how long each game was played."""

from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolTip, QVBoxLayout, QWidget

from core.playtime import Playtime
from interface import theme
from interface.list_page import ListPage, ListRow


def short(seconds: float) -> str:
    """"3 h 20 min"."""
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under 1 min" if seconds > 0 else "0 min"
    hours, minutes = divmod(minutes, 60)
    if hours >= 100:
        minutes = 0  # nobody misses them, and three figures have to fit next to each other
    return " ".join(filter(None, (f"{hours:,} h" * bool(hours), f"{minutes} min" * bool(minutes))))


class WeekChart(QWidget):
    """The last seven days as bars. Hovering over a day shows its exact time."""

    LABEL, VALUE, BAR = 20, 20, 20  # heights of the texts, and the width of a bar

    def __init__(self) -> None:
        super().__init__()
        self.days: list[tuple[date, float]] = []
        self.setFixedHeight(130)

    def set_days(self, days: list[tuple[date, float]]) -> None:
        self.days = days
        self.setAccessibleName("Played in the last 7 days")
        self.setAccessibleDescription(
            ", ".join(f"{day:%A} {short(seconds)}" for day, seconds in days)
        )
        self.update()

    def day_at(self, x: float) -> int:
        return min(max(int(x * len(self.days) / max(self.width(), 1)), 0), len(self.days) - 1)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip and self.days:
            day, seconds = self.days[self.day_at(event.pos().x())]
            QToolTip.showText(event.globalPos(), f"{day:%A, %B} {day.day}: {short(seconds)}", self)
            return True
        return super().event(event)

    def paintEvent(self, _) -> None:
        if not self.days:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        base = self.height() - self.LABEL
        room = base - self.VALUE - 2
        most = max(seconds for _, seconds in self.days)
        peak = max(range(len(self.days)), key=lambda i: self.days[i][1])
        slot = self.width() / len(self.days)
        painter.fillRect(QRectF(0, base, self.width(), 1), QColor(theme.BORDER))
        for index, (day, seconds) in enumerate(self.days):
            left = slot * index
            is_today = index == len(self.days) - 1
            painter.setPen(QColor(theme.TEXT if is_today else theme.MUTED))
            painter.drawText(
                QRectF(left, base + 2, slot, self.LABEL - 2), Qt.AlignmentFlag.AlignCenter,
                f"{day:%a}",
            )
            if seconds <= 0:
                continue
            height = max(3.0, room * seconds / most)
            bar = QRectF(left + (slot - self.BAR) / 2, base - height, self.BAR, height)
            painter.fillPath(_bar(bar), QColor(theme.CYAN))
            if index == peak:
                # Only the longest day has its time next to it, kept inside the chart.
                width = painter.fontMetrics().horizontalAdvance(short(seconds)) + 4
                x = min(max(0, bar.center().x() - width / 2), self.width() - width)
                painter.setPen(QColor(theme.TEXT))
                painter.drawText(
                    QRectF(x, bar.top() - self.VALUE, width, self.VALUE - 2),
                    Qt.AlignmentFlag.AlignCenter, short(seconds),
                )


def _bar(box: QRectF) -> QPainterPath:
    """Rounded at the top and flat on the line it stands on."""
    radius = min(4.0, box.height())
    path = QPainterPath(box.bottomLeft())
    path.lineTo(box.left(), box.top() + radius)
    path.quadTo(box.topLeft(), box.topLeft() + QPointF(radius, 0))
    path.lineTo(box.right() - radius, box.top())
    path.quadTo(box.topRight(), box.topRight() + QPointF(0, radius))
    path.lineTo(box.bottomRight())
    path.closeSubpath()
    return path


class Figure(QWidget):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.value = QLabel(objectName="figure")
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(QLabel(name, objectName="historyDetail"))
        column.addWidget(self.value)


class StatsPage(ListPage):
    def __init__(self) -> None:
        self.summary = QWidget()
        self.today, self.week, self.total = (
            Figure("Today"), Figure("Last 7 days"), Figure("In total"),
        )
        self.chart = WeekChart()
        column = QVBoxLayout(self.summary)
        column.setContentsMargins(0, 0, 0, 4)
        column.setSpacing(10)
        figures = QHBoxLayout()
        figures.setSpacing(8)
        for figure in (self.today, self.week, self.total):
            figures.addWidget(figure, 1)
        column.addLayout(figures)
        column.addWidget(self.chart)
        super().__init__(
            "Gaming stats",
            "Time counts while a game is in front and A.R.C. is running. It is only kept on "
            "this computer.",
            "Nothing yet. Play something, then come back.",
            self.summary,
        )

    def show_playtime(self, playtime: Playtime) -> None:
        games, week = playtime.games(), playtime.week()
        first, today = week[0][0], week[-1][0]
        self.today.value.setText(short(week[-1][1]))
        self.week.value.setText(short(sum(seconds for _, seconds in week)))
        self.total.value.setText(short(sum(game.total() for game in games)))
        self.chart.set_days(week)
        self.summary.setVisible(bool(games))
        rows = []
        for game in games:
            last = datetime.fromtimestamp(game.last)
            detail = [f"{short(game.total())} in total"]
            if recent := game.total(first, today):
                detail.append(f"{short(recent)} in the last 7 days")
            if game.longest >= 60:
                detail.append(f"Longest session: {short(game.longest)}")
            if game.last:
                detail.append(f"Last played: {last:%b} {last.day}, {last.year}")
            rows.append(ListRow(game.name, game.name, "\n".join(detail)))
        self.set_rows(rows)
