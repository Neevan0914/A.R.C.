"""Counts how long each game is played.

Every 15 seconds it looks which window is in front, and nothing else, so that a game
doesn't notice. Time counts while the game is in front. Up to five minutes elsewhere, such
as answering a message, still belong to it once the player is back.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from core.tools import ToolError

log = logging.getLogger(__name__)

INTERVAL = 15.0
AWAY = 5 * 60  # a longer break ends the session. The computer being asleep is a break too.
SAVE_EVERY = 5 * 60  # while playing. It also saves as soon as the game isn't in front.
MAX_GAMES = 1000


@dataclass(frozen=True)
class GameTime:
    name: str
    days: dict[str, float] = field(default_factory=dict)  # seconds for each date
    longest: float = 0.0  # the longest session, in seconds
    last: float = 0.0  # when it was last played, in seconds since 1970

    def total(self, first: date | None = None, last: date | None = None) -> float:
        """Seconds played, from the first through the last day."""
        start, end = str(first or ""), str(last or "9999")
        return sum(s for day, s in self.days.items() if start <= day <= end)


@dataclass(frozen=True)
class Session:
    name: str
    seconds: float
    seen: float  # when the game was last in front


class Playtime:
    def __init__(
        self, path: Path | None, look: Callable[[], str], now: Callable[[], float] = time.time
    ) -> None:
        """`look` returns the name of the game in front, or ""."""
        self._path, self._look, self._now = path, look, now
        self._games: dict[str, GameTime] = {}
        self._session: Session | None = None
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._unreadable = False
        self._changed, self._saved_at = False, now()
        self._load()

    # Counting

    @property
    def counting(self) -> bool:
        return self._thread is not None

    def start(self) -> None:
        if self._thread:
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(self._stop,), name="arc-playtime", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread:
            thread.join(timeout=2)
        with self._lock:
            self._session = None
            self._save_if_changed()

    def _run(self, stop: threading.Event) -> None:
        failed = False
        while not stop.wait(INTERVAL):
            try:
                self.tick()
                failed = False
            except Exception:
                if not failed:  # once, not every 15 seconds
                    log.exception("Counting playtime failed")
                failed = True

    def tick(self) -> None:
        name = self._look()
        with self._lock:
            now, session = self._now(), self._session
            if not name:
                self._save_if_changed()
                return
            away = now - session.seen if session else 0
            if not session or session.name != name or abs(away) > AWAY:
                self._session = Session(name, 0, now)
                return
            passed = max(0.0, away)  # the clock may have been set back
            self._session = session = Session(name, session.seconds + passed, now)
            game = self._games.get(name) or GameTime(name)
            today = str(datetime.fromtimestamp(now).date())
            self._games[name] = replace(
                game, days={**game.days, today: game.days.get(today, 0) + passed},
                longest=max(game.longest, session.seconds), last=now,
            )
            self._changed = True
            if abs(now - self._saved_at) >= SAVE_EVERY:
                self._save_if_changed()

    # What was counted

    def session(self) -> Session | None:
        """The latest session since A.R.C. started."""
        with self._lock:
            return self._session

    def playing(self) -> Session | None:
        """The session that is going on."""
        session = self.session()
        return session if session and self._now() - session.seen <= AWAY else None

    def games(self) -> list[GameTime]:
        """Most played first."""
        with self._lock:
            return sorted(self._games.values(), key=lambda g: (-g.total(), g.name.casefold()))

    def week(self) -> list[tuple[date, float]]:
        """Each of the last seven days, oldest first, with the seconds played."""
        today, games = self.today(), self.games()
        days = [today - timedelta(days=back) for back in range(6, -1, -1)]
        return [(day, sum(g.total(day, day) for g in games)) for day in days]

    def today(self) -> date:
        return datetime.fromtimestamp(self._now()).date()

    def remove(self, names: Iterable[str]) -> None:
        with self._lock:
            before = self._games
            names = set(names)
            self._games = {n: g for n, g in before.items() if n not in names}
            if not self._save():
                self._games = before
                raise ToolError("I couldn't save the change, so nothing was deleted.")
            if self._session and self._session.name in names:
                self._session = None

    # Saving

    def _save_if_changed(self) -> None:
        if self._changed:
            self._save()

    def _save(self) -> bool:
        self._saved_at = self._now()  # also when it fails, so it isn't tried all the time
        if self._path is None or self._unreadable:
            return self._path is None
        rows = [asdict(game) for game in self._games.values()]
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._path.with_suffix(".tmp")
            temp.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
            os.replace(temp, self._path)
        except OSError as exc:
            log.error("Could not save the playtime: %s", exc)
            return False
        self._changed = False
        return True

    def _load(self) -> None:
        if self._path is None:
            return
        try:
            rows = json.loads(self._path.read_text("utf-8"))
            if not isinstance(rows, list):
                raise ValueError("not a list")
        except FileNotFoundError:
            return
        except OSError as exc:
            log.error("The playtime could not be read: %s", exc)
            self._unreadable = True  # so that it is not written over either
            return
        except ValueError as exc:
            log.error("The playtime is damaged: %s", exc)
            try:
                os.replace(self._path, self._path.with_suffix(".damaged"))
            except OSError:
                self._unreadable = True
            return
        for row in rows[:MAX_GAMES]:
            if game := _game(row):
                self._games[game.name] = game


def _seconds(value: object, most: float) -> float:
    return float(value) if type(value) in (int, float) and 0 < value <= most else 0.0


def _game(row: object) -> GameTime | None:
    """A game from the file, without anything that makes no sense."""
    if not isinstance(row, dict) or not isinstance(row.get("days"), dict):
        return None
    name, days = row.get("name"), {}
    for day, seconds in row["days"].items():
        try:
            usable = str(date.fromisoformat(day)) == day
        except ValueError:
            continue
        if usable and (seconds := _seconds(seconds, 90000)):  # a day can have 25 hours
            days[day] = seconds
    if not isinstance(name, str) or not name.strip() or not days:
        return None
    year_3000 = 32503680000  # which every system can show
    return GameTime(
        name.strip()[:200], days, _seconds(row.get("longest"), year_3000),
        _seconds(row.get("last"), year_3000),
    )
