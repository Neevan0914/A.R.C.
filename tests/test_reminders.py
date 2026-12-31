import asyncio
import dataclasses
import json
import time
from datetime import datetime

import pytest

from config.settings import Settings
from core.assistant import Assistant
from core.reminders import Reminders, find_request, reminder_tools, yours
from core.routines import name_problem
from core.tools import ToolBox, ToolError, ToolStatus
from core.when import NoTime, When, length, moment, parse_when
from interface.reminder_panel import time_left
from interface.status_ring import AIState
from interface.voice_controller import MicState
from ui_helpers import send, shown, wait_for
from voice import clip_lines
from voice.model_store import ModelFile
from voice.trigger import find_command

NOW = datetime(2026, 12, 31, 14, 0)  # a Thursday
MODEL = "qwen3.5:4b"


@pytest.mark.parametrize("text, minutes", [
    ("in 20 minutes", 20), ("twenty minutes", 20), ("in twenty-five minutes", 25), ("10m", 10),
    ("an hour and a half", 90), ("one and a half hours", 90), ("half an hour", 30),
    ("a quarter of an hour", 15), ("three quarters of an hour", 45), ("2.5 hours", 150),
    ("1 hour and 20 minutes", 80), ("a couple of minutes", 2), ("in 3 days", 4320),
    ("10 minutes from now", 10), ("30 seconds", 0.5),
])
def test_lengths(text, minutes):
    when = parse_when(text, NOW)
    assert when.seconds == minutes * 60 and when.due == NOW.timestamp() + when.seconds


@pytest.mark.parametrize("text, expected", [
    ("at 5", "at 5:00 PM"), ("at 5 p.m.", "at 5:00 PM"), ("at 17:30", "at 5:30 PM"),
    ("at five thirty", "at 5:30 PM"), ("half past five", "at 5:30 PM"),
    ("a quarter to six", "at 5:45 PM"), ("ten to five", "at 4:50 PM"),
    ("at 1", "tomorrow at 1:00 PM"), ("at 7 in the morning", "tomorrow at 7:00 AM"),
    ("at 7", "at 7:00 PM"), ("at 8 AM", "tomorrow at 8:00 AM"), ("at 08:00", "tomorrow at 8:00 AM"),
    ("midnight", "tomorrow at 12:00 AM"), ("noon", "tomorrow at 12:00 PM"),
    ("tonight", "at 8:00 PM"), ("tonight at 9", "at 9:00 PM"), ("at 9 tonight", "at 9:00 PM"),
    ("tomorrow at 8", "tomorrow at 8:00 AM"), ("tomorrow at 5", "tomorrow at 5:00 PM"),
    ("5:15 pm tomorrow", "tomorrow at 5:15 PM"), ("tomorrow evening", "tomorrow at 7:00 PM"),
    ("friday at 9", "tomorrow at 9:00 AM"), ("next friday at 9", "on Friday, January 8 at 9:00 AM"),
    ("thursday at 1 pm", "on Thursday, January 7 at 1:00 PM"),
    ("January 5th at 9", "on Tuesday, January 5 at 9:00 AM"),
    ("at 6 PM on the 5th of January", "on Tuesday, January 5 at 6:00 PM"),
    ("2027-01-05 09:00", "on Tuesday, January 5 at 9:00 AM"),
])
def test_times(text, expected):
    assert moment(parse_when(text, NOW).due, NOW) == expected


def test_early_hours_count_at_night():
    late = datetime(2026, 12, 31, 23, 30)
    assert moment(parse_when("at 1", late).due, late) == "tomorrow at 1:00 AM"


def test_times_that_cannot_be_used():
    for text in ("today at 9 am", "at 25", "at 13 pm", "in 0 minutes", "February 30 at 5", "in 900 days"):
        with pytest.raises(ToolError):
            parse_when(text, NOW)
    for text in ("tomorrow", "friday", "on January 5th"):
        with pytest.raises(NoTime):
            parse_when(text, NOW)
    assert parse_when("banana", NOW) is None and parse_when("", NOW) is None


def test_length_in_words():
    assert length(4800) == "1 hour and 20 minutes" and length(61) == "1 minute and 1 second"


@pytest.mark.parametrize("text, expected", [
    ("Arc, remind me in 20 minutes to eat.", ("set", "reminder", "to eat", "in 20 minutes")),
    ("remind me to eat in twenty minutes", ("set", "reminder", "to eat", "in twenty minutes")),
    ("Can you remind me to call mum tomorrow at 5 p.m.?",
     ("set", "reminder", "to call mum", "tomorrow at 5 p.m.")),
    ("remind me tomorrow to call mum at 5", ("set", "reminder", "to call mum", "tomorrow at 5")),
    ("remind me to watch the 9 o'clock news at 8:45",
     ("set", "reminder", "to watch the 9 o'clock news", "at 8:45")),
    ("remind me on January 5th to pay rent", ("ask", "reminder", "to pay rent", "on January 5th")),
    ("remind me to buy two apples", ("ask", "reminder", "to buy two apples", "")),
    ("remind me about the dentist at noon", ("set", "reminder", "about the dentist", "at noon")),
    ("set a reminder for 5 PM to eat", ("set", "reminder", "to eat", "at 5 PM")),
    ("remind me every day at 5 to eat", ("repeat", "reminder", "", "")),
    ("remind me to check every door in 5 minutes",
     ("set", "reminder", "to check every door", "in 5 minutes")),
    ("set a timer for 10 minutes, please", ("set", "timer", "", "10 minutes")),
    ("Ten-minute timer.", ("set", "timer", "", "Ten-minute")),
    ("set a pizza timer for 12 minutes", ("set", "timer", "pizza", "12 minutes")),
    ("start a timer", ("ask", "timer", "", "")),
    ("set an alarm for 7", ("set", "alarm", "", "at 7")),
    ("wake me up at 6:30", ("set", "alarm", "", "at 6:30")),
    ("snooze it for 5 minutes", ("snooze", "reminder", "", "5 minutes")),
    ("what reminders do I have?", ("list", "reminder", "", "")),
    ("how long is left on my timer?", ("list", "reminder", "", "")),
    ("cancel the pizza timer", ("cancel", "timer", "pizza", "")),
    ("cancel all my reminders", ("cancel", "reminder", "all", "")),
    ("cancel my reminder to eat", ("cancel", "reminder", "to eat", "")),
])
def test_requests(text, expected):
    assert dataclasses.astuple(find_request(text)) == expected


@pytest.mark.parametrize("text", [
    "remind me what a noun is", "remind me about the plot of Hamlet", "what is a timer", "stop",
    "how do I set a timer in Python", "write a story about a timer for 10 minutes", "",
    "the timer is broken", "homework mode", "game time", "cancel", "clip that",
])
def test_other_messages_are_left_alone(text):
    assert find_request(text) is None


def test_phrases_are_not_routine_names():
    assert all(name_problem(n, []) for n in ("Ten minute timer", "snooze", "cancel my reminders"))


@pytest.mark.parametrize("text", [
    "remind me in 20 minutes to eat", "set a timer for 5 minutes", "ten minute timer",
    "what reminders do I have?", "cancel my timer", "how long is left?", "snooze",
])
def test_misheard_arc_gets_a_second_listen(text):
    assert find_command(f"Or {text}", check=lambda _: True) == text
    assert find_command(f"Or {text}", check=lambda _: False) is None


def test_words_are_turned_around():
    assert yours("to call my mum, I'm late") == "to call your mum, you're late"


# Keeping them


@pytest.fixture
def reminders(tmp_path):
    return Reminders(tmp_path / "reminders.json")


def make_due(reminders, ago=0.0):
    reminders._waiting = [
        dataclasses.replace(r, due=time.time() - ago) for r in reminders._waiting
    ]
    reminders._save()


def test_they_survive_a_restart(reminders, tmp_path):
    reminders.set("reminder", "to eat", "in 20 minutes")
    reminders.set("timer", "pizza", "10 minutes")
    again = Reminders(tmp_path / "reminders.json")
    assert [(r.kind, r.about) for r in again.waiting()] == [
        ("timer", "pizza"), ("reminder", "to eat"),
    ]
    make_due(again)
    assert len(again.take_due()) == 2 and again.take_due() == []
    assert Reminders(tmp_path / "reminders.json").waiting() == []


def test_a_damaged_file_is_ignored(tmp_path):
    path = tmp_path / "reminders.json"
    good = {"kind": "reminder", "about": "to eat", "due": time.time() + 60, "seconds": None}
    bad = [3, {}, {**good, "kind": "x"}, {**good, "due": "soon"}, {**good, "due": 1e300},
           {**good, "due": True}, {**good, "kind": "timer"}, {**good, "about": None}]
    path.write_text(json.dumps([*bad, good]))
    assert [r.about for r in Reminders(path).waiting()] == ["to eat"]
    path.write_text("{")
    assert Reminders(path).waiting() == []


def test_not_being_able_to_save_is_told(tmp_path):
    (tmp_path / "file").write_text("x")
    said = Reminders(tmp_path / "file" / "reminders.json").set("timer", "", "5 minutes")
    assert "couldn't save" in said


def test_cancelling(reminders):
    with pytest.raises(ToolError, match="Nothing is set"):
        reminders.cancel("")
    reminders.set("timer", "", "10 minutes")
    reminders.set("timer", "pizza", "12 minutes")
    reminders.set("reminder", "to call my mum", "in 2 hours")
    with pytest.raises(ToolError, match="Which one"):
        reminders.cancel("", "timer")
    with pytest.raises(ToolError, match="no timer like that"):
        reminders.cancel("egg", "timer")
    assert reminders.cancel("ten minute", "timer") == "Cancelled your 10-minute timer."
    assert "your pizza timer" in reminders.cancel("", "timer")
    assert "call your mum" in reminders.cancel("my reminder to call my mum")
    assert reminders.waiting() == []


def test_snooze(reminders):
    with pytest.raises(ToolError, match="nothing to snooze"):
        reminders.snooze("")
    reminders.set("reminder", "to eat", "in 1 hour")
    make_due(reminders)
    reminders.take_due()
    reminders.snooze("in 5 minutes")
    assert reminders.waiting()[0].about == "to eat"


def test_what_it_says(reminders):
    def said(kind, about):
        reminder, _ = reminders.add(kind, about, When(NOW.timestamp(), 600))
        return reminder.announcement()

    assert said("reminder", "to call my mum").startswith("It's time to call your mum. ")
    assert said("reminder", "that I'm late").startswith("You asked me to remind you that you're late.")
    assert said("reminder", "").startswith("This is the reminder")
    assert said("timer", "").startswith("Your 10-minute timer is done.")
    assert said("timer", "pizza").startswith("Your pizza timer is done.")
    assert said("alarm", "").startswith("It's 2:00 PM.")


def test_time_left():
    def left(seconds):
        reminder, _ = Reminders().add("reminder", "", When(NOW.timestamp() + seconds))
        return time_left(reminder, NOW.timestamp())

    assert [left(s) for s in (0, 61, 7200, 86400, 864000)] == [
        "0:00", "1:01", "4:00 PM", "Fri 2:00 PM", "Jan 10",
    ]


# In a conversation


def talk(ollama, reminders, *texts):
    """What A.R.C. answers to each message, and the history."""
    events = {}

    async def go():
        assistant = Assistant(
            Settings(host=ollama.host), ToolBox(reminder_tools(reminders)), reminders=reminders
        )
        replies = []
        for text in texts:
            stream = assistant.ask(text, MODEL, None, lambda e: events.update({e.id: e}))
            replies.append("".join([chunk.content async for chunk in stream]))
        await assistant.close()
        return replies

    return asyncio.run(go()), [(e.title, e.status) for e in events.values()]


def test_setting_needs_no_ai(ollama, reminders):
    replies, history = talk(ollama, reminders, "Arc, remind me in 20 minutes to eat")
    assert replies[0].startswith("I'll remind you to eat ") and ollama.requests == []
    assert history == [("Set a reminder: in 20 minutes", ToolStatus.DONE)]
    assert reminders.waiting()[0].due == pytest.approx(time.time() + 1200, abs=5)


def test_it_asks_for_the_time(ollama, reminders):
    replies, _ = talk(
        ollama, reminders, "remind me tomorrow to eat", "at 5", "set a timer", "10 minutes please",
        "remind me to sleep", "how are you",
    )
    assert replies[0] == "At what time?" and "to eat tomorrow at 5:00 PM" in replies[1]
    assert replies[2] == "For how long?" and "set for 10 minutes" in replies[3]
    assert replies[4] == "When would you like that?" and len(ollama.requests) == 1
    assert len(reminders.waiting()) == 2


def test_alarm_reply(reminders):
    assert "set for tomorrow at 7:00 AM." in reminders.set("alarm", "", "tomorrow at 7")


def test_failures_are_told(ollama, reminders):
    replies, history = talk(
        ollama, reminders, "remind me every day at 5 to eat", "remind me today at 0:00 to eat",
        "cancel my timer",
    )
    assert "nothing is set" in replies[0] and "passed" in replies[1] and "Nothing" in replies[2]
    assert [s for _, s in history] == [ToolStatus.FAILED] * 2 and not reminders.waiting()


def test_the_ai_can_set_one_and_sees_the_others(ollama, reminders):
    ollama.tool_rounds = [[("set_reminder", {"when": "at 5 PM", "about": "leave"})]]
    talk(ollama, reminders, "set a timer for 10 minutes", "let me know when it's five")
    assert [r.kind for r in reminders.waiting()].count("timer") == 1
    assert "about leave" in [r.about for r in reminders.waiting()]
    assert any(
        call["function"]["arguments"] == {"when": "10 minutes", "about": "timer"}
        for m in ollama.requests[0]["messages"] for call in m.get("tool_calls", [])
    )


# In the window


@pytest.fixture
def notices(window, monkeypatch):
    found = []
    monkeypatch.setattr(window.background, "notify", found.append)
    return found


def due_now(window, ago=0.0):
    make_due(window.reminders, ago)
    window._check_reminders()


def use(window, **changes):
    window._save_settings(dataclasses.replace(window.settings, **changes))


def test_reminder_in_the_window(app, window, fake_voice, ollama, notices):
    send(window, "remind me in 20 minutes to eat")
    wait_for(app, lambda: window.reminders.waiting() and window.ring.state is AIState.READY)
    window._check_reminders()
    assert window.reminder_panel.isVisible()
    assert window.reminder_panel.rows[0].left.text() in ("20:00", "19:59")
    due_now(window)
    assert shown(window)[-1][1].startswith("It's time to eat")
    assert not window.reminder_panel.isVisible()
    wait_for(app, lambda: "It's time to eat." in fake_voice.said[:1])
    wait_for(app, lambda: window.voice.mic is MicState.OFF and not window._speaking)
    assert ollama.requests == []


def test_cancel_button(app, window):
    window.reminders.set("timer", "", "5 minutes")
    window._check_reminders()
    window.reminder_panel.rows[0].cancel.click()
    assert window.reminders.waiting() == [] and not window.reminder_panel.isVisible()


def test_the_list_fits_a_low_window(app, window):
    for minutes in (1, 2, 3, 4, 5):
        window.reminders.set("reminder", "to do something with a long name", f"in {minutes} days")
    for height, rows in ((600, 1), (800, 3)):
        window.resize(860, height)
        app.processEvents()
        panel = window.reminder_panel
        assert [r.isVisible() for r in panel.rows].count(True) == rows
        assert panel.more.text() == f"and {5 - rows} more"
        assert panel.rows[0].title.text().endswith("…")
        assert window.system.height() >= window.system.sizeHint().height()
        assert window.history.height() >= 100


def test_late_ones_say_so(app, window):
    window.reminders.set("reminder", "to eat", "in 5 minutes")
    due_now(window, ago=600)
    assert "This was due" in shown(window)[-1][1]


def test_names_are_not_formatted(app, window):
    window.reminders.set("reminder", "to run a_b_c *now*", "in 5 minutes")
    due_now(window)
    assert "a_b_c *now*" in window.conversation.messages()[-1].body.toPlainText()


def test_it_waits_for_a_reply_to_end(app, window, ollama, fake_voice):
    ollama.delay = 0.3
    window.voice.prepare_voice()
    wait_for(app, lambda: window.voice.mic is MicState.OFF and window.voice._speaker)
    send(window, "hi")
    wait_for(app, lambda: len(shown(window)) == 2)
    window.reminders.set("timer", "", "5 minutes")
    due_now(window)
    assert fake_voice.said == [] and window._unspoken
    wait_for(app, lambda: fake_voice.said)
    assert window._request is None


def test_only_a_chime_when_speech_is_off(app, window, fake_voice):
    use(window, speak_replies="never")
    window.reminders.set("timer", "", "5 minutes")
    due_now(window)
    wait_for(app, lambda: fake_voice.played == 1 and not window.voice.playing)
    assert fake_voice.said == [] and window.voice._speaker is None


def test_without_speech_models_a_recorded_line_plays(app, window, fake_voice):
    fake_voice.missing.append(ModelFile("a.onnx", "https://models.test/a", 5_000_000, "0"))
    window.reminders.set("timer", "", "5 minutes")
    due_now(window)
    wait_for(app, lambda: fake_voice.played == 2)
    assert not window.voice_card.isVisible() and fake_voice.said == []


def test_game_mode_does_not_load_the_voice(app, window, fake_voice):
    window.game.active = True
    window.reminders.set("timer", "", "5 minutes")
    due_now(window)
    wait_for(app, lambda: fake_voice.played == 2)
    assert window.voice._speaker is None


def test_closing_waits_for_reminders_then_quits(app, window, fake_voice, notices, monkeypatch):
    window.voice.prepare_voice()
    wait_for(app, lambda: window.voice._speaker is not None)
    window.reminders.set("reminder", "to eat", "in 5 minutes")
    window._linger.setInterval(50)
    listening = []
    monkeypatch.setattr(window.background._listener, "start", lambda: listening.append(1))
    window.close()
    assert window.background.active and not window.isVisible()
    assert "waiting for your reminders" in notices[0]
    assert listening == [], "nobody asked it to listen"
    assert window.voice._speaker is None and fake_voice.said[0] == "It's time to eat."
    count = len(fake_voice.said)
    due_now(window)
    wait_for(app, lambda: fake_voice.played == 2)
    assert notices[-1].startswith("It's time to eat")
    assert len(fake_voice.said) == count, "it was spoken ahead of time"
    wait_for(app, lambda: not window.background.active)
    assert window._quitting


def test_clip_listening_stays_after_a_reminder(app, window, notices):
    use(window, clip_when_closed=True)
    window.reminders.set("timer", "", "5 minutes")
    window._linger.setInterval(1)
    window.close()
    due_now(window)
    for _ in range(20):
        app.processEvents()
    assert window.background.active and not window._linger.isActive()


def test_chime_is_short_and_not_too_loud():
    chime = clip_lines.chime()
    assert 0.5 < len(chime) / clip_lines.CHIME_RATE < 1.5 and 0.1 < abs(chime).max() < 0.5
