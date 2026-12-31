"""The daily briefing: "Arc, good morning"."""

import dataclasses
import json
import re
import time
from datetime import datetime, timedelta

import httpx
import pytest

from computer import weather as weather_module
from computer.system_info import SystemSnapshot
from computer.weather import Weather
from config.settings import Settings
from core import briefing, tone
from core.briefing import TOOL, briefing_tool, greeting, is_briefing_request
from core.reminders import Reminders
from core.routines import name_problem
from core.tools import ToolError
from core.when import When
from interface.status_ring import AIState
from ui_helpers import send, shown, wait_for
from voice.trigger import STRICT, find_command

PORTLAND = "Portland, Maine"


@pytest.mark.parametrize("text", [
    "Good morning", "good morning.", "Arc, good morning!", "Morning", "Good morning, Arc",
    "A very good morning to you", "brief me", "Arc, brief me please", "what's my briefing?",
    "give me my daily briefing", "morning briefing", "Give me the briefing for today",
])
def test_requests(text):
    assert is_briefing_request(text)
    assert name_problem(text, [])


@pytest.mark.parametrize("text", [
    "good morning, open Spotify", "good night", "good evening", "how do I say good morning in French",
    "remind me tomorrow morning to eat", "this morning", "morning routine", "brief me on the war",
    "what is a briefing",
])
def test_other_messages_are_left_alone(text):
    assert not is_briefing_request(text)


def test_misheard_arc_gets_a_strict_second_listen():
    asked = []
    assert find_command("Or, good morning.", check=lambda s: asked.append(s) or True) == "good morning."
    assert asked == [STRICT]
    assert find_command("Ah, good morning.", check=lambda _: False) is None
    assert find_command("Ah, good morning everyone.", check=lambda _: True) is None


def test_the_greeting_follows_the_clock():
    said = {hour: greeting(datetime(2026, 12, 31, hour, 5), "Sam") for hour in range(24)}
    assert said[7].startswith("Good morning, Sam. It's 7:05 AM on Thursday, December 31. ")
    assert said[0].startswith("Good morning, Sam. It's 12:05 AM")
    assert said[12].startswith("Good afternoon, Sam. It's 12:05 PM")
    assert said[23].startswith("Good evening, Sam.")
    for hour, text in said.items():
        lines = [lines for start, lines in briefing._REMARKS if start <= hour][-1]
        assert text.endswith(tone.at_level(lines))
    assert greeting(datetime(2026, 12, 31, 7)).startswith("Good morning. ")


# Weather


def test_weather(sky):
    weather = Weather(sky.transport)
    assert weather.today(PORTLAND) == (
        "In Portland, Maine, it's minus 4 degrees with light snow. Today's high is 30 and the "
        "low is minus 8, with an 80% chance of snow."
    )
    search, forecast = sky.requests
    assert dict(search.params) == {"name": PORTLAND, "count": "1"}
    assert forecast.params["temperature_unit"] == "fahrenheit"
    weather.today(PORTLAND)
    assert len(sky.requests) == 3  # The place is only looked up once.


def test_celsius_elsewhere_and_no_comma_needed(sky):
    sky.places = {"paris, france": {
        "name": "Paris", "latitude": 48.9, "longitude": 2.3, "country_code": "FR",
        "admin1": "Île-de-France",
    }}
    sky.forecast["daily"]["precipitation_probability_max"] = [0]
    sky.forecast["daily"]["weather_code"] = [3]
    said = Weather(sky.transport).today("Paris France")
    assert said.startswith("In Paris, Île-de-France, it's")
    assert said.endswith("with no rain expected.")
    assert sky.requests[-1].params["temperature_unit"] == "celsius"


def test_missing_parts_are_left_out(sky):
    sky.forecast["current"]["weather_code"] = 1234
    sky.forecast["daily"]["precipitation_probability_max"] = [None]
    assert Weather(sky.transport).today(PORTLAND) == (
        "In Portland, Maine, it's minus 4 degrees. Today's high is 30 and the low is minus 8."
    )
    sky.forecast["daily"]["temperature_2m_max"] = [None]
    assert Weather(sky.transport).today(PORTLAND).endswith("degrees.")


@pytest.mark.parametrize("change, message", [
    ({"error": httpx.ConnectError("no")}, "can't reach the weather service"),
    ({"error": httpx.ReadTimeout("slow")}, "can't reach the weather service"),
    ({"status": 429}, "usable answer"), ({"forecast": []}, "usable answer"),
    ({"forecast": {"current": {"temperature_2m": None}, "daily": {}}}, "usable answer"),
    ({"places": {}}, "couldn't find “Portland, Maine”"),
])
def test_weather_problems_are_told(sky, change, message):
    for name, value in change.items():
        setattr(sky, name, value)
    with pytest.raises(ToolError, match=message):
        Weather(sky.transport).today(PORTLAND)


def test_a_hanging_connection_is_given_up(monkeypatch):
    monkeypatch.setattr(weather_module, "LONGEST", 0.05)
    slow = httpx.MockTransport(lambda _: time.sleep(0.5) or httpx.Response(200, json={}))
    with pytest.raises(ToolError, match="too long"):
        Weather(slow).today(PORTLAND)


# The whole briefing


class Battery:
    def __init__(self, percent=80.0, plugged_in=False):
        self.state = SystemSnapshot(1, 1, 1, 1, percent, plugged_in)

    def read(self):
        return self.state


def brief(sky, reminders=None, battery=None, place=PORTLAND):
    tool = briefing_tool(
        reminders or Reminders(), Weather(sky.transport), battery or Battery(), lambda: place
    )
    return tool.run().split("\n\n")


def test_everything_together(sky):
    weather, reminders, battery = brief(sky)
    assert weather.startswith("In Portland")
    assert reminders == "You have no reminders."
    assert battery == "The battery is at 80% and not plugged in."


@pytest.mark.parametrize("battery, said", [
    (Battery(55.4, True), ["The battery is at 55% and plugged in."]),
    (Battery(12), ["The battery is at 12% and not plugged in, so do find the charger."]),
    (Battery(None, None), []),
])
def test_battery(sky, battery, said):
    assert brief(sky, battery=battery)[2:] == said


def test_the_rest_works_offline(sky):
    sky.error = httpx.ConnectError("no")
    weather, reminders, battery = brief(sky)
    assert "can't reach" in weather
    assert reminders and battery


def test_nothing_is_sent_without_a_town(sky):
    assert brief(sky, place="")[0] == "For the weather, add your town in Settings."
    assert sky.requests == []


def test_todays_reminders(monkeypatch):
    now = datetime(2026, 12, 31, 7, 0)
    monkeypatch.setattr(time, "time", now.timestamp)
    reminders = Reminders()
    tomorrow = When((now + timedelta(days=1, hours=2)).timestamp())
    reminders.add("reminder", "to call my mum", tomorrow)
    assert briefing._reminders(reminders, now) == (
        "You have no reminders today. Next is your reminder to call your mum tomorrow at 9:00 AM."
    )
    reminders.add("timer", "pizza", When(now.timestamp() + 600, 600))
    reminders.add("reminder", "to eat", When((now + timedelta(hours=10)).timestamp()))
    assert briefing._reminders(reminders, now) == (
        "Today you have your pizza timer, with 10 minutes left and your reminder to eat at 5:00 PM."
    )
    for _ in range(5):
        reminders.add("reminder", "to rest", When((now + timedelta(hours=11)).timestamp()))
    assert briefing._reminders(reminders, now).endswith("and 2 more.")


def test_settings(tmp_path):
    assert Settings.from_dict({"place": " Portland "}).place == "Portland"
    assert Settings.from_dict({"place": 3}).place == ""


# In the window


def test_briefing_in_the_window(app, window, ollama, sky):
    window.settings_button.click()
    window.settings_panel.place.setText(f" {PORTLAND} ")
    window.settings_panel.save_button.click()
    assert json.loads(window._store.path.read_text("utf-8"))["place"] == PORTLAND
    window.settings_button.click()
    assert window.settings_panel.place.text() == PORTLAND
    window.settings_panel.cancel_button.click()

    window.reminders.set("timer", "pizza", "10 minutes")
    before = len(ollama.requests)
    send(window, "good morning")
    wait_for(app, lambda: len(shown(window)) == 2 and window.ring.state is AIState.READY)
    reply = shown(window)[1][1]
    assert re.match(r"Good (morning|afternoon|evening)\. It's ", reply)
    assert "In Portland, Maine" in reply and "your pizza timer" in reply
    assert len(ollama.requests) == before  # without the AI

    send(window, "do I need an umbrella?")
    wait_for(app, lambda: len(shown(window)) == 4)
    request = ollama.requests[-1]
    result, = [m for m in request["messages"] if m.get("tool_name") == TOOL]
    assert "chance of snow" in result["content"]
    assert TOOL not in [t["function"]["name"] for t in request["tools"]]


def test_spoken(app, window, fake_voice):
    window._save_settings(dataclasses.replace(window.settings, speak_replies="always"))
    send(window, "good morning")
    wait_for(app, lambda: any("no reminders" in said for said in fake_voice.said))
    assert any(said.startswith("Good ") for said in fake_voice.said)
