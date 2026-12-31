"""Fixtures and helpers for tests that use the real window."""

import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from config.settings import Settings, SettingsStore
from interface.main_window import MainWindow
from interface.status_ring import AIState
from main import create_app


@pytest.fixture(scope="session")
def app():
    return create_app(["arc"])


def wait_for(app, condition, timeout=8.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        app.processEvents()
        time.sleep(0.005)


@pytest.fixture
def window(app, ollama, tools, voice, tmp_path, capfd):
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(host=ollama.host))
    window = MainWindow(store, tools, voice)
    window.show()
    wait_for(app, lambda: window.ring.state is AIState.READY)
    yield window
    window.close()
    # Qt only prints errors raised while drawing, so look for them here.
    assert "Error calling Python override" not in capfd.readouterr().err


def send(window, text):
    QTest.keyClicks(window.conversation.box, text)
    QTest.keyClick(window.conversation.box, Qt.Key.Key_Return)


def shown(window):
    return [(m.role, m.text) for m in window.conversation.messages()]
