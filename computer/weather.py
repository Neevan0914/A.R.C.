"""Today's weather, from open-meteo.com. Only the place from the settings is sent there."""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass

import httpx

from core.tools import ToolError

log = logging.getLogger(__name__)

SEARCH = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = 4.0  # seconds for each step of a request
LONGEST = 8.0  # for everything together, so a bad connection can't hold up a briefing

# The countries and territories that use Fahrenheit.
_FAHRENHEIT = set("US PR GU VI AS MP BS BZ KY PW FM MH LR".split())
# WMO weather codes, for after "with".
_SKY = {
    0: "a clear sky", 1: "a mostly clear sky", 2: "some clouds", 3: "an overcast sky",
    45: "fog", 48: "freezing fog", 51: "a light drizzle", 53: "a drizzle",
    55: "a heavy drizzle", 56: "a freezing drizzle", 57: "a freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "light snow", 80: "light showers",
    81: "showers", 82: "heavy showers", 85: "snow showers", 86: "heavy snow showers",
    95: "a thunderstorm", 96: "a thunderstorm and hail", 97: "a heavy thunderstorm",
    99: "a thunderstorm and heavy hail",
}
_SNOW = {71, 73, 75, 77, 85, 86}


@dataclass(frozen=True)
class Place:
    name: str  # with its region, so that the wrong Portland is noticed
    latitude: float
    longitude: float
    fahrenheit: bool


def _number(value: object) -> float | None:
    return value if type(value) in (int, float) else None


def _degrees(value: float) -> str:
    """Rounded, and with a minus that is read aloud."""
    rounded = round(value)
    return f"minus {-rounded}" if rounded < 0 else str(rounded)


class Weather:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport  # for the tests
        self._found: tuple[str, Place] | None = None  # the latest place that was looked up

    def today(self, wanted: str) -> str:
        """A sentence or two about the weather now and today."""
        answer: queue.SimpleQueue[str | ToolError] = queue.SimpleQueue()

        def ask() -> None:
            try:
                answer.put(self._today(wanted))
            except ToolError as exc:
                answer.put(exc)

        # Looking up an address has no time limit of its own, so it is left behind if needed.
        threading.Thread(target=ask, name="arc-weather", daemon=True).start()
        try:
            result = answer.get(timeout=LONGEST)
        except queue.Empty:
            raise ToolError("I couldn't get the weather. The service took too long.") from None
        if isinstance(result, ToolError):
            raise result
        return result

    def _today(self, wanted: str) -> str:
        try:
            with httpx.Client(timeout=TIMEOUT, transport=self._transport) as client:
                place = self._find(client, wanted)
                data = self._get(client, FORECAST, {
                    "latitude": place.latitude,
                    "longitude": place.longitude,
                    "current": "temperature_2m,weather_code",
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                             "precipitation_probability_max",
                    "temperature_unit": "fahrenheit" if place.fahrenheit else "celsius",
                    "timezone": "auto",
                    "forecast_days": 1,
                })
                return self._describe(place, data)
        except httpx.TransportError as exc:
            log.info("No weather: %s", exc)
            raise ToolError(
                "I couldn't get the weather, because I can't reach the weather service. The "
                "internet may be down."
            ) from exc
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError,
                AttributeError) as exc:
            log.warning("No weather: %r", exc)
            raise ToolError("The weather service isn't giving a usable answer now.") from exc

    @staticmethod
    def _get(client: httpx.Client, url: str, query: dict) -> dict:
        response = client.get(url, params=query)
        response.raise_for_status()
        return response.json()

    def _find(self, client: httpx.Client, wanted: str) -> Place:
        if self._found and self._found[0] == wanted:
            return self._found[1]
        names = [wanted]
        if "," not in wanted and " " in wanted:
            # The service only knows "Phoenix AZ" as "Phoenix, AZ".
            names.append(", ".join(wanted.rsplit(maxsplit=1)))
        for name in names:
            results = self._get(client, SEARCH, {"name": name, "count": 1}).get("results")
            if results:
                break
        else:
            raise ToolError(
                f"I couldn't find “{wanted}” for the weather. In Settings, try only the town, "
                "or add the full state or country after a comma."
            )
        found = results[0]
        region = found.get("admin1") or found.get("country")
        name = found["name"] if region in (None, found["name"]) else f"{found['name']}, {region}"
        place = Place(
            str(name)[:80], float(found["latitude"]), float(found["longitude"]),
            found.get("country_code") in _FAHRENHEIT,
        )
        self._found = wanted, place
        return place

    @staticmethod
    def _describe(place: Place, data: dict) -> str:
        now, today = data["current"], data["daily"]
        said = f"In {place.name}, it's {_degrees(now['temperature_2m'])} degrees"
        if sky := _SKY.get(now.get("weather_code")):
            said += f" with {sky}"
        said += "."
        high = _number(today["temperature_2m_max"][0])
        low = _number(today["temperature_2m_min"][0])
        if high is not None and low is not None:
            said += f" Today's high is {_degrees(high)} and the low is {_degrees(low)}"
            chance = _number((today.get("precipitation_probability_max") or [None])[0])
            if chance is not None:
                kind = "snow" if (today.get("weather_code") or [None])[0] in _SNOW else "rain"
                percent = f"{chance:.0f}"
                a = "an" if percent[0] == "8" or percent in ("11", "18") else "a"
                said += (
                    f", with {a} {percent}% chance of {kind}" if chance >= 5
                    else f", with no {kind} expected"
                )
            said += "."
        return said
