"""The conversation: message list, streaming replies and the message box."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextTable,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from interface import theme

COLUMN_WIDTH = 760


class MessageText(QTextBrowser):
    """Read-only text that grows to fit its content."""

    def __init__(self) -> None:
        super().__init__()
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open_link)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def show_markdown(self, text: str) -> None:
        # Raw HTML is disabled: model output must not control the interface.
        self.document().setMarkdown(
            text,
            QTextDocument.MarkdownFeature.MarkdownDialectGitHub
            | QTextDocument.MarkdownFeature.MarkdownNoHTML,
        )
        self._style_blocks()

    def _style_blocks(self) -> None:
        document = self.document()
        block = document.begin()
        while block.isValid():
            style = QTextBlockFormat()
            style.setLineHeight(130, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            if block.blockFormat().hasProperty(QTextFormat.Property.BlockCodeFence):
                style.setBackground(QColor(theme.RAISED))
                style.setNonBreakableLines(False)  # Wrap long lines so none are cut off.
            elif not QTextCursor(block).currentTable():
                style.setBottomMargin(4 if block.textList() else 10)
            QTextCursor(block).mergeBlockFormat(style)
            block = block.next()
        for frame in document.rootFrame().childFrames():
            if isinstance(frame, QTextTable):
                style = frame.format()
                style.setBorderBrush(QColor("#35507a"))
                style.setCellPadding(6)
                style.setBottomMargin(10)
                frame.setFormat(style)

    def loadResource(self, kind, url):
        return None  # Never load images or files named in a reply.

    def wheelEvent(self, event) -> None:
        event.ignore()  # The conversation scrolls, not the single message.

    def _fit(self, *_) -> None:
        self.setFixedHeight(int(self.document().size().height()) + 2)

    @staticmethod
    def _open_link(url: QUrl) -> None:
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)


class Message(QWidget):
    def __init__(self, role: str, text: str = "") -> None:
        super().__init__()
        self.role = role
        self.text = text
        self.body = MessageText()
        self.note = QLabel("", objectName="muted")
        self.note.hide()

        self._frame = frame = QFrame(objectName=f"{role}Message")
        inner = QVBoxLayout(frame)
        if role == "assistant":
            inner.setContentsMargins(0, 0, 0, 0)
            inner.addWidget(QLabel("A.R.C.", objectName="speaker"))
        else:
            inner.setContentsMargins(14, 10, 14, 10)
        inner.setSpacing(4)
        inner.addWidget(self.body)
        inner.addWidget(self.note)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        if role == "user":
            row.addStretch(1)
            row.addWidget(frame, 3)
        else:
            row.addWidget(frame)
        self.render_text()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.role == "user":  # Fit the bubble to short messages.
            metrics = self.body.fontMetrics()
            widest = max(metrics.horizontalAdvance(line) for line in self.text.split("\n"))
            self._frame.setMaximumWidth(max(48, widest + 36))

    def render_text(self) -> None:
        if self.role == "assistant":
            self.body.show_markdown(self.text)
        else:
            self.body.setPlainText(self.text)

    def set_note(self, text: str) -> None:
        self.note.setText(text)
        self.note.setVisible(bool(text))


class MessageBox(QPlainTextEdit):
    submitted = Signal()
    focus_changed = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.setPlaceholderText("Message A.R.C.")
        self.setAccessibleName("Message A.R.C.")
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(2)
        self.textChanged.connect(self._fit)
        self._fit()

    def keyPressEvent(self, event) -> None:
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if is_enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.focus_changed.emit(False)

    def _fit(self) -> None:
        # QPlainTextDocumentLayout reports its height in lines, not pixels.
        lines = max(1, min(6, int(self.document().size().height())))
        self.setFixedHeight(lines * self.fontMetrics().lineSpacing() + 8)


class ConversationPanel(QWidget):
    message_sent = Signal(str)
    stop_requested = Signal()
    mic_pressed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._reply: Message | None = None
        self._generating = False
        self._speaking = False
        self._online = False
        self._follow = True

        self.empty_hint = QLabel(
            "Ask a question, or try “open Spotify”, “remind me in 20 minutes to eat” or “how’s my battery?”",
            objectName="muted",
        )
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setWordWrap(True)

        self._list = QWidget(objectName="messageList")
        self._messages = QVBoxLayout(self._list)
        self._messages.setContentsMargins(4, 8, 12, 16)
        self._messages.setSpacing(18)
        self._messages.addStretch()

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self._list)
        bar = self.scroll.verticalScrollBar()
        bar.valueChanged.connect(self._on_scrolled)
        bar.rangeChanged.connect(self._on_range_changed)

        self.box = MessageBox()
        self.send_button = QPushButton("Send", objectName="primary")
        self.send_button.setFixedWidth(76)
        self.send_button.clicked.connect(self._on_button)
        self.mic_button = QPushButton(objectName="mic", checkable=True)
        self.mic_button.setFixedSize(36, 34)
        self.mic_button.setIconSize(QSize(20, 20))
        self.mic_button.clicked.connect(self._on_mic)
        self.set_listening(False)
        self.composer = QFrame(objectName="composer")
        row = QHBoxLayout(self.composer)
        row.setContentsMargins(14, 8, 8, 8)
        row.addWidget(self.box, alignment=Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.mic_button, alignment=Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.send_button, alignment=Qt.AlignmentFlag.AlignBottom)
        self.box.submitted.connect(self._send)
        self.box.textChanged.connect(self._sync_button)
        self.box.focus_changed.connect(self._show_focus)

        self.setMaximumWidth(COLUMN_WIDTH)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(self.empty_hint)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.composer)

        # Redraw streamed text at most 20 times a second.
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(50)
        self._render_timer.timeout.connect(self._render_reply)
        self._sync_button()

    def messages(self) -> list[Message]:
        items = (self._messages.itemAt(i).widget() for i in range(self._messages.count()))
        return [item for item in items if isinstance(item, Message)]

    def set_online(self, online: bool) -> None:
        self._online = online
        self._sync_button()

    def set_listening(self, listening: bool) -> None:
        self.mic_button.setChecked(listening)
        self.mic_button.setIcon(QIcon(theme.asset("mic-on.svg" if listening else "mic.svg")))
        name = "Stop listening" if listening else "Speak a command that starts with “Arc”"
        self.mic_button.setToolTip(name)
        self.mic_button.setAccessibleName(name)

    def set_speaking(self, speaking: bool) -> None:
        self._speaking = speaking
        self._sync_button()

    def send_text(self, text: str) -> None:
        """Send a spoken command. What is typed in the box stays there."""
        if not self._generating and self._online:
            self._submit(text)

    def add_text(self, text: str) -> None:
        if self._reply is None:
            self._reply = self._add(Message("assistant"))
        self._reply.text += text
        if not self._render_timer.isActive():
            self._render_timer.start()

    def end_reply(self, note: str = "") -> None:
        """Finish the current reply; the message box can send again."""
        self._render_timer.stop()
        if self._reply is not None:
            self._render_reply()
            self._reply.set_note(note)
        self._reply = None
        self._generating = False
        self._sync_button()

    def say(self, text: str) -> None:
        """Show a complete message from A.R.C. that isn't part of an AI reply."""
        self._add(Message("assistant", text))

    def show_spoken(self, text: str) -> None:
        self._add(Message("user", text))

    def insert_words(self, text: str) -> None:
        """Put dictated words at the cursor of the message box, without sending them."""
        cursor = self.box.textCursor()
        before = self.box.toPlainText()[:cursor.selectionStart()]
        cursor.insertText(f" {text}" if before and not before[-1].isspace() else text)

    def show_error(self, text: str) -> None:
        self._add(Message("error", text))

    def restore_unanswered(self) -> None:
        """Put an unanswered question back in the box so it can be retried."""
        questions = [m for m in self.messages() if m.role == "user"]
        if questions and not self.box.toPlainText().strip():
            self.box.setPlainText(questions[-1].text)
            self.box.moveCursor(QTextCursor.MoveOperation.End)

    def clear(self) -> None:
        self.end_reply()
        for message in self.messages():
            self._messages.removeWidget(message)
            message.hide()
            message.deleteLater()
        self.empty_hint.show()
        self.box.setFocus()

    def _add(self, message: Message) -> Message:
        self.empty_hint.hide()
        self._messages.insertWidget(self._messages.count() - 1, message)
        return message

    def _render_reply(self) -> None:
        if self._reply is not None:
            self._reply.render_text()

    def _on_button(self) -> None:
        if self._stops:
            self.stop_requested.emit()
        else:
            self._send()

    def _send(self) -> None:
        text = self.box.toPlainText().strip()
        if not text or self._generating or not self._online:
            return
        self.box.clear()
        self._submit(text)

    def _submit(self, text: str) -> None:
        self._generating = True
        self._follow = True
        self._add(Message("user", text))
        self._sync_button()
        self.message_sent.emit(text)

    def _sync_button(self) -> None:
        self.send_button.setText("Stop" if self._stops else "Send")
        has_text = bool(self.box.toPlainText().strip())
        self.send_button.setEnabled(self._stops or (self._online and has_text))
        self.mic_button.setEnabled(self._online)

    @property
    def _stops(self) -> bool:
        """Whether the button stops the reply. While it is only spoken, typing wins."""
        has_text = bool(self.box.toPlainText().strip())
        return self._generating or (self._speaking and not has_text)

    def _on_mic(self) -> None:
        # The controller decides whether it is really listening.
        self.mic_button.setChecked(not self.mic_button.isChecked())
        self.mic_pressed.emit()

    def _show_focus(self, focused: bool) -> None:
        self.composer.setProperty("focused", focused)
        self.composer.style().unpolish(self.composer)
        self.composer.style().polish(self.composer)

    # Follow new text, unless the user has scrolled up to read.

    def _on_scrolled(self, value: int) -> None:
        self._follow = value >= self.scroll.verticalScrollBar().maximum() - 24

    def _on_range_changed(self, _minimum: int, maximum: int) -> None:
        if self._follow:
            self.scroll.verticalScrollBar().setValue(maximum)
