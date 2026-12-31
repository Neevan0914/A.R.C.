"""Plays clips and makes their previews.

Only imported once the gallery opens, because the video libraries take memory.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QImage, QKeySequence, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QStyle, QVBoxLayout, QWidget,
)

from computer.clip_library import Clip

log = logging.getLogger(__name__)
PREVIEW = QSize(480, 270)  # in pixels, enough for a screen at 200%
PREVIEW_TIMEOUT_MS = 5000


class Previews(QObject):
    """Takes the first picture of each clip, one clip at a time."""

    ready = Signal(object, QImage)  # the Clip, and an empty picture if it has none

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._queue: list[Clip] = []
        self._clip: Clip | None = None
        self._player: QMediaPlayer | None = None
        self._timeout = QTimer(self, singleShot=True, interval=PREVIEW_TIMEOUT_MS)
        self._timeout.timeout.connect(lambda: self._finish(QImage()))

    def want(self, clips: list[Clip]) -> None:
        """Replaces what was asked for before, except the one in progress."""
        self._queue = [clip for clip in clips if clip != self._clip]
        if self._clip is None:
            self._next()

    def release(self) -> None:
        """Let go of the files, so that they can be renamed or deleted."""
        self._queue, self._clip = [], None
        self._timeout.stop()
        self._drop_player()

    def _next(self) -> None:
        if self._clip or not self._queue:
            return
        clip = self._clip = self._queue.pop(0)
        # A new player each time, so that no picture of the previous clip can slip in.
        player = self._player = QMediaPlayer(self)
        sink = QVideoSink(player)
        player.setVideoSink(sink)
        sink.videoFrameChanged.connect(lambda frame: self._on_frame(clip, frame))
        player.errorOccurred.connect(lambda *_: self._fail(clip))
        self._timeout.start()
        player.setSource(QUrl.fromLocalFile(str(clip.path)))
        player.play()

    def _on_frame(self, clip: Clip, frame) -> None:
        if clip is self._clip and frame.isValid():
            image = frame.toImage()
            self._finish(image if image.isNull() else image.scaled(
                PREVIEW, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))

    def _fail(self, clip: Clip) -> None:
        if clip is self._clip:
            self._finish(QImage())

    def _finish(self, image: QImage) -> None:
        clip, self._clip = self._clip, None
        self._timeout.stop()
        # Not from inside the player's own signal.
        QTimer.singleShot(0, self, self._continue)
        if clip:
            self.ready.emit(clip, image)

    def _continue(self) -> None:
        if self._clip is None:
            self._drop_player()
            self._next()

    def _drop_player(self) -> None:
        if player := self._player:
            self._player = None
            player.setSource(QUrl())
            player.deleteLater()


def clock(ms: int) -> str:
    minutes, seconds = divmod(ms // 1000, 60)
    return f"{minutes}:{seconds:02}"


class SeekBar(QSlider):
    """Jumps to where it is clicked, instead of a step in that direction."""

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            value = QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), round(event.position().x()), self.width()
            )
            self.setValue(value)
            self.sliderMoved.emit(value)
        super().mousePressEvent(event)


class Screen(QVideoWidget):
    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAccessibleName("Video")
        self.setToolTip("Click to pause. Double-click for full screen.")
        for key, action in (
            ("Escape", lambda: self.setFullScreen(False)), ("Space", self.clicked.emit),
        ):
            QShortcut(QKeySequence(key), self, action, context=Qt.ShortcutContext.WidgetShortcut)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def mouseDoubleClickEvent(self, event) -> None:
        self.clicked.emit()  # undoes the pause of its first click
        self.toggle_full_screen()

    def toggle_full_screen(self) -> None:
        self.setFullScreen(not self.isFullScreen())
        self.setFocus()


class ClipPlayer(QWidget):
    failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.screen_ = Screen()
        self.play_button = QPushButton("Pause")
        self.play_button.setMinimumWidth(84)
        self.seek = SeekBar(Qt.Orientation.Horizontal)
        self.seek.setAccessibleName("Position in the clip")
        self.time = QLabel("0:00 / 0:00", objectName="muted")
        self.sound_button = QPushButton("Mute")
        self.sound_button.setMinimumWidth(84)
        self.full_button = QPushButton("Full screen")
        self.full_button.setToolTip("Press Esc to leave full screen")
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.play_button)
        row.addWidget(self.seek, 1)
        row.addWidget(self.time)
        row.addWidget(self.sound_button)
        row.addWidget(self.full_button)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        column.addWidget(self.screen_, 1)
        column.addLayout(row)

        self.sound = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.sound)
        self.player.setVideoOutput(self.screen_)
        self.play_button.clicked.connect(self.toggle)
        self.screen_.clicked.connect(self.toggle)
        self.full_button.clicked.connect(self.screen_.toggle_full_screen)
        self.sound_button.clicked.connect(self._toggle_sound)
        self.seek.sliderMoved.connect(self.player.setPosition)
        self.seek.actionTriggered.connect(  # the arrow keys
            lambda _: self.player.setPosition(self.seek.sliderPosition())
        )
        self.player.durationChanged.connect(self._on_duration)
        self.player.positionChanged.connect(self._show_time)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_error)

    def open(self, clip: Clip, play: bool = True) -> None:
        self.player.setSource(QUrl.fromLocalFile(str(clip.path)))
        if play:
            self.player.play()
        self.play_button.setFocus()  # so that the space bar pauses

    def release(self) -> None:
        """Stop, and let go of the file so that it can be renamed or deleted."""
        self.screen_.setFullScreen(False)
        self.player.stop()
        self.player.setSource(QUrl())

    @property
    def playing(self) -> bool:
        return self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def toggle(self) -> None:
        if self.playing:
            self.player.pause()
        else:
            self.player.play()

    def _toggle_sound(self) -> None:
        self.sound.setMuted(not self.sound.isMuted())
        self.sound_button.setText("Unmute" if self.sound.isMuted() else "Mute")

    def _on_state(self, _) -> None:
        self.play_button.setText("Pause" if self.playing else "Play")

    def _on_duration(self, duration: int) -> None:
        self.seek.setRange(0, duration)
        self.seek.setSingleStep(1000)
        self.seek.setPageStep(5000)
        self._show_time(self.player.position())

    def _show_time(self, position: int) -> None:
        if not self.seek.isSliderDown():
            self.seek.setValue(position)
        self.time.setText(f"{clock(position)} / {clock(self.player.duration())}")

    def _on_error(self, _, message: str) -> None:
        log.error("A clip could not be played: %s", message)
        self.failed.emit(
            "This clip can't be played here. Use “Show in folder” to open it in another player."
        )
