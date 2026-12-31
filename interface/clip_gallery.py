"""The page with the saved game clips: watch, rename and delete them."""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QEventLoop, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QStackedWidget,
    QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from computer.clip_library import MAX_TITLE, Clip, ClipLibrary, FileBusy
from core.tools import CONFIRMATIONS, ToolError
from interface import theme
from interface.confirm_card import PAUSE_MS
from interface.routine_editor import hint

log = logging.getLogger(__name__)
CARD, GAP, TEXT_HEIGHT = 230, 14, 52  # the narrowest card, the space around it, its text
RETRIES, RETRY_SECONDS = 40, 0.05  # Windows can keep a file busy for a moment
CLIP = Qt.ItemDataRole.UserRole
DETAIL = Qt.ItemDataRole.UserRole + 1


def when(saved: float, now: datetime | None = None) -> str:
    """"Today, 2:22 PM"."""
    now, day = now or datetime.now(), datetime.fromtimestamp(saved)
    at = f"{day.hour % 12 or 12}:{day:%M} {'AM' if day.hour < 12 else 'PM'}"
    if day.date() == now.date():
        return f"Today, {at}"
    if day.date() == now.date() - timedelta(days=1):
        return f"Yesterday, {at}"
    year = f", {day.year}" if day.year != now.year else ""
    return f"{day:%b} {day.day}{year}, {at}"


def size(count: int) -> str:
    if count >= 1e9:
        return f"{count / 1e9:.1f} GB"
    return f"{max(1, round(count / 1e6))} MB"


def details(clip: Clip) -> str:
    game = clip.game if clip.game != clip.title else ""
    return "  ·  ".join(filter(None, (game, when(clip.saved), size(clip.size))))


def show_in_folder(path: Path) -> None:
    if sys.platform == "win32":
        # One string: Explorer wants quotes around the path only. A file name can't have any.
        subprocess.Popen(f'explorer.exe /select,"{path}"')
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


class CardPainter(QStyledItemDelegate):
    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        half = GAP // 2
        card = QRectF(option.rect.adjusted(half, half, -half, -half)).adjusted(1, 1, -1, -1)
        shape = QPainterPath()
        shape.addRoundedRect(card, 10, 10)
        painter.fillPath(shape, QColor(theme.PANEL))
        picture = QRectF(card.x(), card.y(), card.width(), card.height() - TEXT_HEIGHT)
        painter.save()
        painter.setClipPath(shape)
        painter.fillRect(picture, QColor("#05080e"))
        preview = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(preview, QPixmap) and not preview.isNull():
            fitted = QSize(preview.size()).scaled(
                picture.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio
            )
            place = QRect(0, 0, fitted.width(), fitted.height())
            place.moveCenter(picture.center().toPoint())
            painter.drawPixmap(place, preview)
        painter.restore()
        text = QRectF(card.x() + 12, picture.bottom() + 7, card.width() - 24, 19)
        for role, colour, pixels in (
            (Qt.ItemDataRole.DisplayRole, theme.TEXT, 14), (DETAIL, theme.MUTED, 12),
        ):
            font = option.font
            font.setPixelSize(pixels)
            painter.setFont(font)
            painter.setPen(QColor(colour))
            line = painter.fontMetrics().elidedText(
                index.data(role), Qt.TextElideMode.ElideRight, int(text.width())
            )
            painter.drawText(text, Qt.AlignmentFlag.AlignVCenter, line)
            text.translate(0, 19)
        focused = option.state & QStyle.StateFlag.State_HasFocus
        hovered = option.state & QStyle.StateFlag.State_MouseOver
        edge = theme.CYAN if focused else "#35507a" if hovered else theme.BORDER
        painter.setPen(QPen(QColor(edge), 1.5 if focused else 1))
        painter.drawPath(shape)
        painter.restore()


class ClipList(QListWidget):
    moved = Signal()  # other clips may have come into view

    def __init__(self) -> None:
        super().__init__(objectName="clipList")
        self.setAccessibleName("Clips")
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setItemDelegate(CardPainter(self))
        self.verticalScrollBar().valueChanged.connect(self.moved)

    def resizeEvent(self, event) -> None:
        room = self.viewport().width() - 1
        width = room // max(1, room // (CARD + GAP))
        self.setGridSize(QSize(width, (width - GAP) * 9 // 16 + TEXT_HEIGHT + GAP))
        super().resizeEvent(event)
        for row in range(self.count()):
            self.item(row).setSizeHint(self.gridSize())
        QTimer.singleShot(0, self, self.moved.emit)

    def in_view(self) -> list[QListWidgetItem]:
        window = self.viewport().rect()
        items = (self.item(row) for row in range(self.count()))
        return [item for item in items if self.visualItemRect(item).intersects(window)]


class ClipGallery(QWidget):
    closed = Signal()
    _found = Signal(int, object)  # which search it was, and its clips or None

    def __init__(self, library: ClipLibrary) -> None:
        super().__init__()
        self._library = library
        self._search = 0
        self.clip: Clip | None = None  # the one being watched
        self._previews: dict[tuple, QPixmap] = {}
        self._maker = None  # made when the gallery first opens
        self.player = None
        self._clicks, self._clicked_at = 0, 0.0

        self.title = QLabel("My clips", objectName="panelTitle")
        self.count = QLabel("", objectName="muted")
        self.list = ClipList()
        self.empty = hint(
            "No clips yet. Say “Arc, clip that” during a game, and it shows up here. Clips come "
            "from NVIDIA Instant Replay, so turn that on first (Alt+Z)."
        )
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        overview = QWidget()
        column = QVBoxLayout(overview)
        column.setContentsMargins(20, 18, 14, 8)
        column.setSpacing(8)
        top = QHBoxLayout()
        top.setContentsMargins(8, 0, 6, 0)
        top.setSpacing(12)
        top.addWidget(self.title)
        top.addWidget(self.count, 1)
        column.addLayout(top)
        column.addWidget(self.empty, 1)
        column.addWidget(self.list, 1)

        self.all_button = QPushButton("All clips")
        self.name = QLabel(objectName="panelTitle")
        self.detail = QLabel(objectName="muted")
        for label in (self.name, self.detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setMinimumWidth(1)
        self.name_box = QLineEdit(maxLength=MAX_TITLE)
        self.name_box.setAccessibleName("Name of the clip")
        self.save_button = QPushButton("Save name", objectName="primary")
        self.cancel_button = QPushButton("Cancel")
        self.rename_button = QPushButton("Rename")
        self.folder_button = QPushButton("Show in folder")
        self.delete_button = QPushButton("Delete")
        self.error = QLabel("", objectName="errorText")
        self.error.setWordWrap(True)
        watching = QWidget()
        self._watch = QVBoxLayout(watching)
        self._watch.setContentsMargins(28, 18, 28, 20)
        self._watch.setSpacing(12)
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addWidget(self.name)
        names.addWidget(self.name_box)
        names.addWidget(self.detail)
        below = QHBoxLayout()
        below.setSpacing(10)
        below.addWidget(self.all_button)
        below.addSpacing(8)
        below.addLayout(names, 1)
        for button in (
            self.save_button, self.cancel_button, self.rename_button, self.folder_button,
            self.delete_button,
        ):
            below.addWidget(button)
        self._watch.addLayout(below)
        self._watch.addWidget(self.error)

        self.pages = QStackedWidget()
        self.pages.addWidget(overview)
        self.pages.addWidget(watching)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.pages)

        self.all_button.clicked.connect(self.show_all)
        self.list.itemClicked.connect(self._watch_item)
        self.list.itemActivated.connect(self._watch_item)  # with Enter
        self.list.moved.connect(self._want_previews)
        self.rename_button.clicked.connect(self._start_rename)
        self.save_button.clicked.connect(self._rename)
        self.name_box.returnPressed.connect(self._rename)
        self.cancel_button.clicked.connect(self._end_rename)
        self.folder_button.clicked.connect(self._show_in_folder)
        self.delete_button.clicked.connect(self._delete)
        self._found.connect(self._on_found)
        self._end_rename()
        self._show_error("")
        self.empty.hide()

    # Opening and closing

    def open(self) -> None:
        if self.player is None:
            from interface.clip_player import ClipPlayer, Previews

            self._maker = Previews(self)
            self._maker.ready.connect(self._on_preview)
            self.player = ClipPlayer()
            self.player.failed.connect(self._show_error)
            self._watch.insertWidget(0, self.player, 1)
        self.show_all()

    def close_gallery(self) -> None:
        """Stop playing, and free the memory that the videos and previews take."""
        self._search += 1  # so that a search in progress is ignored
        self.clip = None
        if self.player:
            self.player.release()
            self._maker.release()
        self.pages.setCurrentIndex(0)
        self.list.clear()
        self.count.setText("")
        self.empty.hide()  # until it is known
        self._previews.clear()

    def show_all(self) -> None:
        self.clip = None
        self.player.release()
        self.pages.setCurrentIndex(0)
        self.refresh()

    def step_back(self) -> None:
        """What Esc does."""
        if self.clip is None:
            self.closed.emit()
        elif self.name_box.isVisible():
            self._end_rename()
        else:
            self.show_all()

    # The list

    def refresh(self) -> None:
        """Look for clips on another thread, because a folder can be large or slow."""
        self._search += 1
        search = self._search

        def look() -> None:
            clips = None
            try:
                clips = self._library.clips()
            except Exception:
                log.exception("Looking for clips failed")
            try:
                self._found.emit(search, clips)
            except RuntimeError:
                pass  # A.R.C. was closed meanwhile

        threading.Thread(target=look, daemon=True).start()

    def _on_found(self, search: int, clips: list[Clip] | None) -> None:
        if search != self._search:
            return
        self.empty.setVisible(not clips)
        self.list.setVisible(bool(clips))
        if not clips:
            self.list.clear()
            self.count.setText("" if clips is not None else "The clips could not be read.")
            return
        self.count.setText(
            f"{len(clips)} clip{'s' * (len(clips) > 1)}, {size(sum(c.size for c in clips))}"
        )
        current, scrolled = self.list.currentItem(), self.list.verticalScrollBar().value()
        chosen = current.data(CLIP).saved if current else None
        self.list.clear()
        for clip in clips:
            item = QListWidgetItem(clip.title)
            item.setData(CLIP, clip)
            item.setData(DETAIL, details(clip))
            item.setData(
                Qt.ItemDataRole.AccessibleTextRole, f"{clip.title}, {details(clip)}"
            )
            item.setToolTip(clip.path.name)
            item.setSizeHint(self.list.gridSize())
            if preview := self._previews.get(self._key(clip)):
                item.setData(Qt.ItemDataRole.DecorationRole, preview)
            self.list.addItem(item)
            if clip.saved == chosen:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None:
            self.list.setCurrentRow(0)
        self.list.doItemsLayout()
        self.list.verticalScrollBar().setValue(scrolled)
        if self.isVisible() and self.clip is None:
            self.list.setFocus()
        self._want_previews()

    @staticmethod
    def _key(clip: Clip) -> tuple:
        return clip.saved, clip.size  # stays the same when the clip is renamed

    def _want_previews(self) -> None:
        if self._maker and self.clip is None and self.isVisible():
            clips = [item.data(CLIP) for item in self.list.in_view()]
            self._maker.want([clip for clip in clips if self._key(clip) not in self._previews])

    def _on_preview(self, clip: Clip, image: QImage) -> None:
        # An empty one is kept too, so that a broken file isn't tried again and again.
        preview = self._previews[self._key(clip)] = QPixmap.fromImage(image)
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(CLIP) == clip:
                item.setData(Qt.ItemDataRole.DecorationRole, preview)

    # One clip

    def _watch_item(self, item: QListWidgetItem) -> None:
        if self.clip is None:  # a double-click may send both signals
            self.watch(item.data(CLIP))

    def watch(self, clip: Clip, play: bool = True) -> None:
        self._maker.release()
        self.clip = clip
        self._show_error("")
        self._end_rename()
        self.name.setText(clip.title)
        self.name.setToolTip(clip.path.name)
        self.detail.setText(details(clip))
        self.pages.setCurrentIndex(1)
        self.player.open(clip, play)

    def _show_in_folder(self) -> None:
        try:
            show_in_folder(self.clip.path)
        except OSError as exc:
            log.error("The folder could not be opened: %s", exc)
            self._show_error("The folder could not be opened.")

    def _start_rename(self) -> None:
        self._show_clicks(0)
        self._show_error("")
        self._show_renaming(True)
        self.name_box.setText(self.clip.title)
        self.name_box.selectAll()
        self.name_box.setFocus()

    def _end_rename(self) -> None:
        self._show_renaming(False)
        self._show_clicks(0)
        self.rename_button.setFocus()

    def _show_renaming(self, renaming: bool) -> None:
        for widget in (self.name_box, self.save_button, self.cancel_button):
            widget.setVisible(renaming)
        for widget in (
            self.name, self.detail, self.rename_button, self.folder_button, self.delete_button,
        ):
            widget.setVisible(not renaming)

    def _rename(self) -> None:
        clip, title = self.clip, self.name_box.text()
        try:
            path = self._with_file(lambda: self._library.rename(clip, title))
        except ToolError as exc:
            if self.clip is clip:
                self.player.open(clip, play=False)
                self._show_error(str(exc))
                self.name_box.setFocus()
            return
        if self.clip is not clip:
            return  # the gallery was left meanwhile, such as by a spoken question
        self.watch(Clip(path, path.stem, clip.game, clip.saved, clip.size), play=False)

    def _delete(self) -> None:
        # Clicks right after each other don't count, so that a double-click can't confirm.
        if self._clicks and time.monotonic() - self._clicked_at < PAUSE_MS / 1000:
            return
        self._show_clicks(self._clicks + 1)
        if self._clicks < CONFIRMATIONS:
            return
        self._show_clicks(0)
        clip = self.clip
        try:
            self._with_file(lambda: self._library.delete(clip))
        except ToolError as exc:
            if self.clip is clip:
                self.player.open(clip, play=False)
                self._show_error(str(exc))
        else:
            if self.clip is clip:
                self.show_all()

    def _show_clicks(self, clicks: int) -> None:
        self._clicks, self._clicked_at = clicks, time.monotonic()
        left = CONFIRMATIONS - clicks
        self.delete_button.setText(
            "Delete" if not clicks else f"Click {left} more time{'s' * (left > 1)}"
        )
        self.delete_button.setToolTip("Moves the video to the Recycle Bin")

    def _with_file(self, action: Callable):
        """Do something to a clip's file, once the player has let go of it."""
        self.player.release()
        self._maker.release()
        for attempt in range(RETRIES):
            try:
                return action()
            except FileBusy:
                if attempt == RETRIES - 1:
                    raise
                # A video that was still loading is only let go of once Qt gets a turn.
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                time.sleep(RETRY_SECONDS)

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))
