"""The sarcasm slider, and everything that follows it."""

import ast
import dataclasses
import json
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from config.settings import DEFAULT_SARCASM, SARCASM_LEVELS, Settings, SettingsStore
from core import briefing, game_mode, gaming_stats, performance, reminders, routines, tone
from core.assistant import examples, sample, system_prompt
from core.reminders import Reminders, find_request
from interface.status_ring import AIState
from ui_helpers import send, shown, wait_for
from voice import clip_lines

BUTLER, _, _, MERCILESS = LEVELS = range(len(SARCASM_LEVELS))
TABLES = {
    "game starts": game_mode._READY, "game mode was off": game_mode._NOT_ON,
    "routine": routines._READY, "reminder": reminders._QUIPS, "set": reminders._SET_QUIPS,
    "nothing set": reminders._NOTHING_SET, "clip": clip_lines._BY_LEVEL,
    **{f"briefing from {hour}": lines for hour, lines in briefing._REMARKS},
    **performance._QUIPS, "nothing played": gaming_stats._NOTHING,
    **{f"playtime {i}": lines for i, lines in enumerate(gaming_stats._JUDGEMENTS)},
}


@pytest.mark.parametrize("name", TABLES)
def test_every_level_has_its_own_remarks(name):
    lines = TABLES[name]
    assert len(lines) == len(SARCASM_LEVELS) and all(lines)
    assert not set(lines[BUTLER]) & set(lines[MERCILESS])


def test_every_clip_line_is_used():
    used = {key for level in clip_lines._BY_LEVEL for key in level}
    assert used == set(clip_lines.SAVED)


@pytest.mark.parametrize("level", LEVELS)
def test_the_ai_gets_the_tone_and_the_same_rules(level):
    now = datetime(2026, 1, 2)
    usual = system_prompt(Settings(), now, True).split("\n")
    prompt = system_prompt(Settings(sarcasm=level), now, True).split("\n")
    changed = [i for i, (a, b) in enumerate(zip(usual, prompt, strict=True)) if a != b]
    assert changed == ([] if level == DEFAULT_SARCASM else [1])
    assert "sad" in prompt[1]
    chat = examples(True, level)
    assert sum("tool_calls" in m for m in chat) == 1
    assert not any("tool_calls" in m for m in examples(False, level))
    assert chat[-1]["role"] == "assistant"
    assert sample(level) in [m["content"] for m in chat]


@pytest.mark.parametrize("bad", [-1, 4, 1.0, True, "2", None])
def test_damaged_level_uses_the_default(tmp_path, bad):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"sarcasm": bad}))
    assert SettingsStore(path).load().sarcasm == DEFAULT_SARCASM


def test_a_reminder_always_says_the_same_at_one_level():
    said = []
    for level in LEVELS:
        tone.set_level(level)
        waiting = Reminders()
        request = find_request("remind me in 20 minutes to eat")
        waiting.set(request.kind, request.about, request.when)
        reminder, = waiting.waiting()
        assert len({reminder.announcement() for _ in range(20)}) == 1
        assert reminder.announcement().startswith("It's time to eat. ")
        said.append(reminder.announcement())
    assert len(set(said)) == len(said)


def test_slider_changes_everything_once_saved(app, window, ollama):
    window.settings_button.click()
    panel = window.settings_panel
    assert panel.sarcasm.level() == DEFAULT_SARCASM
    panel.sarcasm.slider.setFocus()
    for _ in range(5):
        QTest.keyClick(panel.sarcasm.slider, Qt.Key.Key_Right)
    assert panel.sarcasm.level_name.text() == "Merciless"
    assert sample(MERCILESS) in panel.sarcasm.example.text()
    send(window, "game over")  # not saved yet
    wait_for(app, lambda: len(shown(window)) == 2)
    assert shown(window)[1][1] == "Game mode wasn't on, but I admire the closure."

    panel.save_button.click()
    assert window._store.load().sarcasm == MERCILESS
    send(window, "game over")
    wait_for(app, lambda: len(shown(window)) == 4)
    assert shown(window)[3][1].endswith(game_mode._NOT_ON[MERCILESS][0])
    wait_for(app, lambda: window.ring.state is AIState.READY)
    send(window, "hi")
    wait_for(app, lambda: len(shown(window)) == 6)
    messages = ollama.requests[-1]["messages"]
    assert "merciless" in messages[0]["content"]
    assert messages[1:1 + len(examples(True))] == examples(True, MERCILESS)


def test_cancel_keeps_the_level(app, window):
    window.settings_button.click()
    window.settings_panel.sarcasm.slider.setValue(BUTLER)
    window.settings_panel.cancel_button.click()
    window.settings_button.click()
    assert window.settings_panel.sarcasm.level() == DEFAULT_SARCASM


def test_scrolling_the_settings_does_not_move_the_slider(app, window):
    window.settings_button.click()
    slider = window.settings_panel.sarcasm.slider
    QApplication.sendEvent(slider, QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, 240), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    ))
    assert slider.value() == DEFAULT_SARCASM


def test_a_saved_level_applies_from_the_start(app, window):
    window._store.save(dataclasses.replace(window.settings, sarcasm=MERCILESS))
    tone.set_level(DEFAULT_SARCASM)
    from interface.main_window import MainWindow

    other = MainWindow(window._store, [], window.voice, window.background)
    assert tone.at_level(game_mode._READY) == game_mode._READY[MERCILESS]
    other.close()


def test_remarks_go_through_the_setting():
    """A remark picked with random.choice would ignore the slider."""
    root = Path(__file__).parent.parent
    for path in [*root.glob("core/*.py"), *root.glob("computer/*.py")]:
        if path.name != "tone.py":
            names = {a.name for node in ast.walk(ast.parse(path.read_text("utf-8")))
                     if isinstance(node, ast.Import) for a in node.names}
            assert "random" not in names, path.name
