"""Long-term memory: "Arc, remember my locker code is upstairs"."""

import asyncio
import json
import os
import re
from datetime import datetime

import pytest

from config.settings import Settings
from core import memories as memories_module, tone
from core.assistant import Assistant
from core.memories import MAX_LENGTH, MAX_MEMORIES, Memories, as_reminder, find_memory_request
from core.reminders import Reminders, find_request, reminder_tools
from core.routines import name_problem
from core.tools import CONFIRMATIONS, ToolBox, ToolError
from interface.status_ring import AIState
from ui_helpers import send, shown, wait_for
from voice.spoken_text import clean
from voice.trigger import find_command

LOCKER = "my locker code is upstairs"


@pytest.fixture
def memories(tmp_path):
    return Memories(tmp_path / "data" / "memories.json")


def texts(memories):
    return [m.text for m in memories.all()]


# What was meant


@pytest.mark.parametrize("said, saved", [
    ("remember my locker code is upstairs", LOCKER),
    ("Arc, remember that my locker code is upstairs.", LOCKER),
    ("Please remember: my locker code is upstairs, please.", LOCKER),
    ("can you remember that my locker code is upstairs?", LOCKER),
    ("don't forget my locker code is upstairs", LOCKER),
    ("don’t let me forget that my locker code is upstairs", LOCKER),
    ("keep in mind that I hate mornings", "I hate mornings"),
    ("make a note: the key is under the mat", "the key is under the mat"),
    ("remember this: my shoe size is 9", "my shoe size is 9"),
    ("remember the wifi password hunter2", "the wifi password hunter2"),
    ("remember my password is ab!", "my password is ab!"),
    ("remember the game I like is Hades", "the game I like is Hades"),
    ("remember to always call me Captain", "always call me Captain"),
    ("remember to call me Captain", "call me Captain"),
    ("and remember my bike is red", "my bike is red"),
    ("my locker code is upstairs, remember that", LOCKER),
    ("my locker code is upstairs. Please don't forget that.", LOCKER),
    ("my locker code is upstairs, keep that in your memory for later", LOCKER),
    ("I want you to know that my locker code is upstairs, for later", LOCKER),
    ("for future reference, my locker code is upstairs", LOCKER),
    ("remind my locker code is upstairs", LOCKER),  # misheard, or a slip of the tongue
])
def test_saving(said, saved):
    request = find_memory_request(said)
    assert (request.action, request.text) == ("save", saved)
    assert not as_reminder(said) and find_request(said) is None
    assert name_problem(said, [])


@pytest.mark.parametrize("said, meant", [
    ("remember to eat in 20 minutes", "remind me to eat in 20 minutes"),
    ("Arc, remember to call me at 5.", "remind me to call me at 5"),
    ("don't forget to take out the trash at 7 PM", "remind me to take out the trash at 7 PM"),
    ("remember to buy milk", "remind me to buy milk"),
    ("remember in 20 minutes to eat", "remind me in 20 minutes to eat"),
    ("remember me in 20 minutes to eat", "remind me in 20 minutes to eat"),
])
def test_things_to_do_are_reminders(said, meant):
    assert as_reminder(said) == meant
    assert find_memory_request(said) is None


@pytest.mark.parametrize("said", [
    "remind me in 20 minutes to eat", "remind me what my locker code is", "remind my mom to call me",
    "remember my locker code?", "can you remember my birthday?", "do you remember my locker code?",
    "remember when we won that game", "remember that time we lost", "remember what I said",
    "remember me", "don't forget it", "don't forget that!", "I can't remember my password",
    "I'll remember that", "I can't, remember that?", "I can't remember it", "forget to eat", "forget about it", "clear my memory",
    "delete my homework file", "what's using my memory?", "what do you know about Minecraft",
    "I forgot my locker code",
])
def test_other_messages_are_left_alone(said):
    assert find_memory_request(said) is None and not as_reminder(said)


@pytest.mark.parametrize("said, action", [
    ("forget my locker code", "forget"), ("delete the memory about my locker", "forget"),
    ("forget everything about my locker", "forget"), ("forget that", "forget last"),
    ("forget everything", "forget all"), ("forget everything you know about me", "forget all"),
    ("delete all your memories", "forget all"), ("what do you remember?", "list"),
    ("Arc, what do you know about me?", "list"), ("show me everything you remember", "list"),
    ("what's in your memory?", "list"), ("what do you remember about my locker?", "list"),
    ("remember that", "what"), ("remember my birthday", "what"),
])
def test_other_requests(said, action):
    assert find_memory_request(said).action == action


def test_misheard_arc_gets_a_second_listen():
    for said in (LOCKER.join(["remember ", ""]), "forget my locker code", "do you remember my code?"):
        assert find_command(f"Or, {said}", check=lambda _: True) == said
        assert find_command(f"Or, {said}", check=lambda _: False) is None
    assert find_command("Or forget it.", check=lambda _: True) is None


# Keeping


def test_it_is_still_there_after_a_restart(memories, tmp_path):
    memories.save("my café code is “ü”")
    again = Memories(tmp_path / "data" / "memories.json")
    assert texts(again) == ["My café code is “ü”"]
    assert again.all()[0].saved == memories.all()[0].saved
    again.remove([again.all()[0].id])
    assert texts(Memories(tmp_path / "data" / "memories.json")) == []


def test_a_new_value_replaces_the_old_one(memories):
    memories.save(LOCKER)
    said = memories.save("my locker code is downstairs")
    assert "That replaces “My locker code is upstairs”." in said
    memories.save("my sister's favorite color is blue")
    memories.save("my sister's favorite color is red")
    assert texts(memories) == ["My locker code is downstairs", "My sister's favorite color is red"]


def test_other_facts_about_the_same_thing_are_kept(memories):
    facts = [
        "My dog is brown", "My dog is called Rex", "My code teacher is Bob", "My code teacher is nice",
        "My friend's name is Leo", "My sister's name is Ana",
    ]
    for fact in facts:
        memories.save(fact)
    assert texts(memories) == facts
    assert memories.save("my dog is brown").startswith("I already remember that")
    assert texts(memories) == facts


def test_days_get_a_date(memories):
    assert memories_module._with_dates("My exam is tomorrow at 9", datetime(2026, 12, 31)) == (
        "My exam is tomorrow (Friday, January 1) at 9"
    )
    assert "For that, say “remind me”." in memories.save("my exam is tomorrow at 9")


@pytest.mark.parametrize("said, reply", [
    (LOCKER, "I'll remember that your locker code is upstairs."),
    ("I'm allergic to nuts", "I'll remember that you're allergic to nuts."),
    ("Ana lives in Boston", "I'll remember that Ana lives in Boston."),
    ("always call me Captain", "I'll remember to always call you Captain."),
    ("the wifi password hunter2", "I'll remember: the wifi password hunter2."),
    ("I like your jokes", "I'll remember that."),
])
def test_replies(memories, said, reply):
    assert memories.save(said).startswith(reply)


def test_no_jokes_about_serious_things(memories):
    for level in range(4):
        tone.set_level(level)
        assert memories.save(f"my grandma died in 201{level}").endswith(f"died in 201{level}.")


def test_limits(memories):
    with pytest.raises(ToolError, match="too long"):
        memories.save("x" * (MAX_LENGTH + 1))
    memories._path = None
    for index in range(MAX_MEMORIES):
        memories.save(f"fact {index}")
    with pytest.raises(ToolError, match="Delete some"):
        memories.save("one more")
    said = memories.describe()
    assert said.count("\n- ") == 10 and "190 more" in said


@pytest.mark.parametrize("content", ["{", "{}", "\"x\"", "\xff"])
def test_a_damaged_file_is_kept_aside(tmp_path, content):
    path = tmp_path / "memories.json"
    path.write_bytes(content.encode("latin-1"))
    memories = Memories(path)
    memories.save(LOCKER)
    assert (tmp_path / "memories.damaged").read_bytes() == content.encode("latin-1")
    assert len(Memories(path).all()) == 1


def test_unusable_rows_are_skipped(tmp_path):
    path = tmp_path / "memories.json"
    good = {"text": "ok", "saved": 1e9}
    path.write_text(json.dumps([good, 3, {}, {"text": 1, "saved": 1}, {"text": "x", "saved": 1e99},
                                {"text": " ", "saved": 1}, {"text": "x", "saved": True}]))
    assert texts(Memories(path)) == ["ok"]


def test_nothing_changes_when_it_cannot_be_saved(memories, monkeypatch):
    memories.save(LOCKER)

    def full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(ToolError, match="nothing has changed"):
        memories.save("my bike is red")
    with pytest.raises(ToolError, match="nothing has changed"):
        memories.remove([memories.all()[0].id])
    assert len(memories.all()) == 1 and memories.take_forgotten() == []


def test_an_unreadable_file_is_never_overwritten(tmp_path):
    path = tmp_path / "memories.json"
    path.mkdir()  # reading it fails, on every system
    memories = Memories(path)
    with pytest.raises(ToolError, match="can't read"):
        memories.save(LOCKER)


def test_the_ai_gets_what_matters_most(memories):
    memories.save(LOCKER)
    for index in range(30):
        memories.save(f"thing {index} is somewhere")
    memories.save("I turn 15 next month")
    chosen = memories.for_prompt("where is my locker code?", 60)
    assert "My locker code is upstairs" in chosen and len(chosen) < 6
    assert re.fullmatch(r"I turn 15 next month \[said on \w+ \d+, \d{4}\]", chosen[-1])
    assert "My locker code is upstairs" not in memories.for_prompt("hello", 60)


# In a conversation


def talk(ollama, memories, *said, confirm=None, reminders=None):
    events, replies = {}, []

    async def go():
        reminders_ = reminders or Reminders()
        assistant = Assistant(
            Settings(host=ollama.host), ToolBox(reminder_tools(reminders_)),
            reminders=reminders_, memories=memories,
        )
        for text in said:
            stream = assistant.ask(text, "qwen3.5:4b", confirm, lambda e: events.update({e.id: e}))
            replies.append("".join([chunk.content async for chunk in stream]))
        await assistant.close()

    asyncio.run(go())
    return replies, [(e.title, e.status.value) for e in events.values()]


def test_saving_needs_no_ai_and_the_ai_knows_it_later(ollama, memories):
    replies, history = talk(ollama, memories, f"Arc, remember {LOCKER}")
    assert replies[0].startswith("I'll remember that your locker code") and not ollama.requests
    assert history == [("Remember something", "Done")]
    talk(ollama, memories, "what's my locker code?")  # another day
    request = ollama.requests[0]
    assert "- My locker code is upstairs" in request["messages"][0]["content"]
    names = {tool["function"]["name"] for tool in request["tools"]}
    assert not names & {"remember", "forget", "list_memories"}


def test_the_ai_cannot_change_the_memory(ollama, memories):
    memories.save(LOCKER)
    ollama.tool_rounds = [[("remember", {"what": "x"}), ("forget", {})]]
    _, history = talk(ollama, memories, "hi")
    assert [status for _, status in history] == ["Failed"] * 2 and len(memories.all()) == 1


def test_remember_to_do_something_becomes_a_reminder(ollama, memories):
    reminders = Reminders()
    replies, _ = talk(
        ollama, memories, "remember to eat in 20 minutes", "don't forget to buy milk", "at 5 PM",
        reminders=reminders,
    )
    assert replies[0].startswith("I'll remind you to eat ")
    assert replies[1] == "When would you like that?" and "to buy milk" in replies[2]
    assert len(reminders.waiting()) == 2 and not memories.all()


def test_forgetting_also_leaves_the_conversation(ollama, memories):
    talk_ = [f"remember {LOCKER}", "hello", "forget my locker code", "what's my locker code?"]
    replies, history = talk(ollama, memories, *talk_)
    assert replies[2].startswith("I've forgotten “My locker code is upstairs”.")
    assert ("Forget something", "Done") in history
    sent = json.dumps(ollama.requests[-1]["messages"])
    assert "upstairs" not in sent and "hello" in sent


def test_forget_that_is_about_what_was_just_saved(ollama, memories):
    memories.save("my bike is red")
    talk(ollama, memories, f"remember {LOCKER}", "forget that")
    assert texts(memories) == ["My bike is red"] and not ollama.requests
    talk(ollama, memories, f"remember {LOCKER}", "hello", "forget that")
    assert len(memories.all()) == 2 and len(ollama.requests) == 2
    memories.save("my hat is blue")
    talk(ollama, memories, f"remember {LOCKER}x", "set a timer for 5 minutes", "forget that")
    assert len(memories.all()) == 3  # the locker code was replaced


def test_forgetting_the_wrong_thing_is_avoided(ollama, memories):
    memories.save("my bike is red")
    memories.save("my bike is in the garage")
    replies, _ = talk(ollama, memories, "forget my bike", "forget my hamster", "forget homework")
    assert replies[0].startswith("Which one?") and "nothing saved about that" in replies[1]
    assert len(memories.all()) == 2 and len(ollama.requests) == 1


@pytest.mark.parametrize("said", ["forget everything", "forget everything about my bike"])
def test_forgetting_more_than_one_asks_three_times(ollama, memories, said):
    memories.save("my bike is red")
    memories.save("my bike is in the garage")
    asked = []

    async def confirm(request, answers=None):
        asked.append(request)
        return len(asked) < CONFIRMATIONS

    replies, _ = talk(ollama, memories, said, confirm=confirm)
    assert replies == ["Very well. I still remember everything."] and len(memories.all()) == 2
    assert "2 things" in asked[0].reason

    async def yes(_):
        return True

    replies, _ = talk(ollama, memories, said, confirm=yes)
    assert replies[0].startswith("I've forgotten all 2 things.") and memories.all() == []


def test_listing_and_unclear_requests(ollama, memories):
    replies, _ = talk(
        ollama, memories, "what do you remember?", f"remember {LOCKER}", "what do you remember?",
        "remember my birthday", "remember that",
    )
    assert "anything yet" in replies[0] and replies[2].endswith("your locker code is upstairs.")
    assert replies[3].startswith("What about your birthday?") and replies[4].startswith("Remember what?")
    assert len(memories.all()) == 1 and not ollama.requests


def test_passwords_are_shown_exactly(ollama, memories):
    replies, _ = talk(ollama, memories, "remember the wifi password is a_b*c*")
    assert r"a\_b\*c\*" in replies[0]
    assert "\\" not in clean(replies[0])


# In the window


def ask(app, window, text):
    count = len(shown(window))
    send(window, text)
    wait_for(app, lambda: len(shown(window)) == count + 2 and window.ring.state is AIState.READY)
    return shown(window)[-1][1]


def test_seeing_and_deleting(app, window, tmp_path):
    ask(app, window, f"remember {LOCKER}")
    ask(app, window, "remember the wifi password is <b>x</b>_y_")
    window.settings_button.click()
    panel, page = window.settings_panel, window.settings_panel.memory_page
    assert panel.memory_button.text() == "See and delete (2)"
    panel.memory_button.click()
    assert panel.pages.currentWidget() is page
    assert [row.text.text() for row in page.rows] == [
        "The wifi password is <b>x</b>_y_", "My locker code is upstairs",
    ]
    page.rows[0].delete_button.click()
    assert len(window.memories.all()) == 2  # only after a second click
    page.rows[0].delete_button.click()
    assert texts(window.memories) == texts(Memories(tmp_path / "memories.json")) == [
        "My locker code is upstairs"
    ]
    ask(app, window, "remember my bike is red")  # with the page open
    assert len(page.rows) == 2
    for left in ("Click 2 more times", "Click 1 more time"):
        page.delete_all.click()
        assert page.delete_all.text() == left and len(window.memories.all()) == 2
    page.delete_all.click()
    assert window.memories.all() == [] and page.empty.isVisible() and not page.delete_all.isVisible()
    page.back.click()
    assert panel.memory_button.text() == "Nothing yet" and not panel.memory_button.isEnabled()


def test_a_failed_delete_is_told(app, window, monkeypatch):
    window.memories.save(LOCKER)
    window.settings_button.click()
    page = window.settings_panel.memory_page
    window.settings_panel.memory_button.click()

    def full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", full)
    page.rows[0].delete_button.click()
    page.rows[0].delete_button.click()
    assert "nothing has changed" in page.error.text() and len(page.rows) == 1


def test_a_deleted_memory_is_not_sent_again(app, window, ollama):
    ask(app, window, f"remember {LOCKER}")
    window._delete_memories([window.memories.all()[0].id])
    ask(app, window, "what's my locker code?")
    assert "upstairs" not in json.dumps(ollama.requests[-1]["messages"])


def test_a_long_word_does_not_widen_the_page(app, window):
    page = window.settings_panel.memory_page
    window.memories.save("short")
    window.settings_button.click()
    window.settings_panel.memory_button.click()
    app.processEvents()
    fields = page.rows[0].parentWidget()
    width, height = fields.minimumSizeHint().width(), page.rows[0].text.height()
    window.memories.save("my link is https://example.com/" + "x" * 200)
    page.set_memories(window.memories.all())
    app.processEvents()
    assert fields.minimumSizeHint().width() == width
    assert page.rows[0].text.height() > 2 * height  # it continues on the next lines
