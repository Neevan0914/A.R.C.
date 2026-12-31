"""Helpers for tests that use the real window."""

import time

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def wait_for(app, condition, timeout=8.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        app.processEvents()
        time.sleep(0.005)


def send(window, text):
    QTest.keyClicks(window.conversation.box, text)
    QTest.keyClick(window.conversation.box, Qt.Key.Key_Return)


def shown(window):
    return [(m.role, m.text) for m in window.conversation.messages()]
