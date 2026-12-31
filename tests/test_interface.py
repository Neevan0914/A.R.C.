import asyncio
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from computer.system_info import SystemMonitor, SystemSnapshot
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
def window(app, ollama, tools, tmp_path, capfd):
    store = SettingsStore(tmp_path / "settings.json")
    store.save(Settings(host=ollama.host))
    window = MainWindow(store, tools)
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


def test_chat(app, window, ollama):
    ollama.reply = ["Hello **", "world**"]
    send(window, "hi")
    assert window.ring.state is AIState.WAITING
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert shown(window) == [("user", "hi"), ("assistant", "Hello **world**")]
    reply = window.conversation.messages()[-1]
    assert reply.body.toPlainText() == "Hello world"
    assert reply.note.text() == "50 tokens per second"


def test_window_stays_responsive_and_stop_works(app, window, ollama):
    ollama.reply, ollama.delay = ["word "] * 500, 0.02
    send(window, "go")
    wait_for(app, lambda: len(window.conversation.messages()) == 2)
    started = time.monotonic()
    app.processEvents()
    assert time.monotonic() - started < 0.2
    assert window.conversation.send_button.text() == "Stop"
    window.conversation.send_button.click()
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert ollama.client_left.wait(3), "Ollama should be told to stop generating"
    assert window.conversation.messages()[-1].note.text() == "Stopped"


def test_thinking_state(app, window, ollama):
    ollama.thoughts, ollama.reply, ollama.delay = ["hmm"], ["ok"], 0.05
    states = []
    original = window._set_state
    window._set_state = lambda state: (states.append(state), original(state))
    send(window, "hard one")
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert states == [AIState.WAITING, AIState.THINKING, AIState.RESPONDING, AIState.READY]


def test_failure_keeps_the_question(app, window, ollama):
    ollama.error = (500, "out of memory")
    send(window, "hi")
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert shown(window)[-1] == ("error", "Ollama reported an error: out of memory")
    assert window.conversation.box.toPlainText() == "hi"


def test_empty_reply_is_reported(app, window, ollama):
    ollama.reply = []
    send(window, "hi")
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert shown(window)[-1][0] == "error"


def test_new_chat_during_a_reply_forgets_everything(app, window, ollama):
    ollama.reply, ollama.delay = ["word "] * 200, 0.02
    send(window, "secret")
    wait_for(app, lambda: len(window.conversation.messages()) == 2)
    window.new_button.click()
    assert shown(window) == []
    ollama.reply, ollama.delay = ["fresh"], 0
    send(window, "hello")
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert shown(window) == [("user", "hello"), ("assistant", "fresh")]
    assert [m["content"] for m in ollama.requests[-1]["messages"][1:]] == ["hello"]


def test_offline_then_recovers(app, window, ollama):
    host = window.settings.host
    window.bridge.apply_settings(Settings(host="http://127.0.0.1:1"))
    wait_for(app, lambda: window.ring.state is AIState.OFFLINE)
    assert window.banner.isVisible()
    window.conversation.box.setPlainText("hi")
    assert not window.conversation.send_button.isEnabled()
    window.bridge.apply_settings(Settings(host=host))
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert not window.banner.isVisible()
    assert window.conversation.send_button.isEnabled()


def test_model_not_installed(app, window, ollama):
    ollama.models = ["llama3:8b"]
    window._check_connection()
    wait_for(app, lambda: window.banner.isVisible())
    assert "ollama pull qwen3.5:4b" in window.banner_text.text()


def test_settings_are_saved_and_used(app, window, ollama):
    ollama.models = ["llama3:8b", "qwen3.5:4b"]
    window._check_connection()
    wait_for(app, lambda: len(window._installed) == 2)
    window.settings_button.click()
    panel = window.settings_panel
    panel.model.setCurrentIndex(panel.model.findData("llama3:8b"))
    panel.user_name.setText("Sam")
    panel.thinking.setChecked(True)
    panel.save_button.click()
    wait_for(app, lambda: window.model_label.text() == "llama3:8b")
    assert window._store.load() == window.settings
    send(window, "hi")
    wait_for(app, lambda: window.ring.state is AIState.READY)
    request = ollama.requests[-1]
    assert request["model"] == "llama3:8b" and request["think"] is True
    assert "Sam" in request["messages"][0]["content"]


def test_bad_address_is_rejected(app, window):
    window.settings_button.click()
    window.settings_panel.host.setText("ftp://nope")
    window.settings_panel.save_button.click()
    assert window.settings_panel.is_open
    assert window.settings_panel.error.isVisible()


def test_system_panel(app, window):
    real = SystemMonitor().read()
    assert 0 < real.ram_used_gb < real.ram_total_gb
    window.system.show_snapshot(SystemSnapshot(12, 8, 16, 50, 15, False))
    assert window.system.battery.value.text() == "15%"
    assert window.system.battery.detail.text() == "On battery"
    window.system.show_snapshot(SystemSnapshot(12, 8, 16, 50, None, None))
    assert window.system.battery.detail.text() == "No battery detected"


def confirm(app, window, step):
    card = window.confirm_card
    wait_for(app, lambda: card.isVisible() and card.step.text() == f"Confirmation {step} of 3")
    assert not card.confirm_button.isEnabled(), "a double-click must not skip a step"
    wait_for(app, card.confirm_button.isEnabled)
    card.confirm_button.click()


def test_safe_action_runs_and_is_recorded(app, window, ollama, started):
    ollama.tool_rounds, ollama.reply = [[("open_app", {"name": "spotify"})]], ["Opened it."]
    send(window, "open spotify")
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert started == ["Spotify"]
    assert shown(window)[-1] == ("assistant", "Opened it.")
    (entry,) = window.history.entries.values()
    assert (entry.title.text(), entry.status.text()) == ("Open Spotify", "Done")


def test_sensitive_action_needs_three_confirmations(app, window, ollama, desktop):
    ollama.tool_rounds = [[("manage_window", {"title": "notepad", "action": "close"})]]
    send(window, "close notepad")
    for step in (1, 2, 3):
        assert desktop.log == []
        confirm(app, window, step)
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert desktop.log == [("close", "Untitled - Notepad")]
    assert not window.confirm_card.isVisible()


def test_cancel_at_the_last_confirmation(app, window, ollama, desktop):
    ollama.tool_rounds = [[("manage_window", {"title": "notepad", "action": "close"})]]
    send(window, "close notepad")
    confirm(app, window, 1)
    confirm(app, window, 2)
    wait_for(app, lambda: window.confirm_card.step.text() == "Confirmation 3 of 3")
    window.confirm_card.cancel_button.click()
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert desktop.log == []
    (entry,) = window.history.entries.values()
    assert entry.status.text() == "Cancelled"
    assert "NOT DONE" in ollama.requests[-1]["messages"][-1]["content"]


def test_stop_while_waiting_for_confirmation(app, window, ollama, desktop):
    ollama.tool_rounds = [[("manage_window", {"title": "notepad", "action": "close"})]]
    send(window, "close notepad")
    wait_for(app, window.confirm_card.isVisible)
    window.conversation.send_button.click()
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert desktop.log == [] and not window.confirm_card.isVisible()


def test_new_message_waits_for_a_slow_stop(app, window, ollama, monkeypatch):
    """The old reply may take a moment to end, as it does on Windows."""
    assistant = window.bridge._assistant
    original = assistant.ask

    async def slow_to_stop(*args):
        stream = original(*args)
        try:
            async for chunk in stream:
                yield chunk
        finally:
            await asyncio.sleep(0.3)
            await stream.aclose()

    monkeypatch.setattr(assistant, "ask", slow_to_stop)
    ollama.reply, ollama.delay = ["word "] * 200, 0.02
    send(window, "secret")
    wait_for(app, lambda: len(window.conversation.messages()) == 2)
    window.new_button.click()
    ollama.reply, ollama.delay = ["fresh"], 0
    send(window, "hello")
    wait_for(app, lambda: window.ring.state is AIState.READY)
    assert [m["content"] for m in ollama.requests[-1]["messages"][1:]] == ["hello"]
