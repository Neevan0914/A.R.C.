"""Answers "Arc, how long have I played today?".

Recognised and answered here and not by the AI, so that nothing extra is loaded during a
game and the numbers are always the real ones.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from computer.apps import NotFound, find_best
from core import tone
from core.app_closer import join
from core.game_mode import CALL
from core.playtime import GameTime, Playtime
from core.tools import Tool, ToolError

TOOL = "gaming_stats"
MAX_LISTED = 3  # games in one spoken answer
NOW = "this game"  # the one that is being played, or was last

_CALL = re.compile(CALL, re.IGNORECASE)
_LAST = r"(?:in |over |during )?(?:the |this )?(?:last|past)"
# How each period is said, how many days it takes, and how A.R.C. calls it.
_PERIODS = (
    (r"(?:so far )?today(?: so far)?", 1, "today"),
    (r"yesterday", 1, "yesterday"),
    (rf"(?:so far )?this week(?: so far)?|{_LAST} (?:week|(?:7|seven) days)", 7,
     "in the last 7 days"),
    (rf"(?:so far )?this month(?: so far)?|{_LAST} (?:month|(?:30|thirty) days)", 30,
     "in the last 30 days"),
    (r"in total|altogether|overall|all together|ever|(?:of )?all time|so far|in my life|already",
     0, "in total"),
)
_WHEN = "|".join(period for period, _, _ in _PERIODS)
_END = rf"(?: (?P<when>{_WHEN}))?(?: please)?"
_HAVE = r"(?:have i|i have|i['’]ve|did i|was i|am i|do i|i)"
_GAMES = r"(?:(?:my |any |the )?(?:video ?|computer ?|pc ?)?games?|gaming)"
_NAMED = r"(?: (?P<game>[^?!]+?))??"  # a period is not taken for a name

# Forms that can only be about playing.
_PLAYED = re.compile(
    rf"how (?:long|much|many hours)(?: time)? {_HAVE} (?:been )?(?:play(?:ed|ing)?|gam(?:ed|ing))"
    rf"{_NAMED}{_END}", re.I,
)
# Forms that are only about a game when it is one that was counted.
_SPENT = re.compile(
    rf"how (?:long|much time|many hours) (?:do i have|{_HAVE}) (?:been |spen[dt] |put |got )?(?:playing |on |in |into )+"
    rf"(?P<game>[^?!]+?){_END}", re.I,
)
_STATS = re.compile(
    r"(?:(?:what(?:['’]s| is| are)|show(?: me)?|tell me|give me|read(?: me)?|open|how are|check) )?"
    r"(?:my |the )?(?:(?:gaming|games?|playing) (?:stats|statistics)|play ?time|gaming time)"
    rf"(?: (?:in|on|for|of) (?P<game>[^?!]+?))??{_END}", re.I,
)
_MOST = re.compile(
    r"(?:what(?:['’]s| is) my (?:most[- ]played|top) game|(?:what|which) game (?:do|did|have) i "
    r"play(?:ed)? (?:the )?most|what(?:['’]s| is) the game i play(?:ed)? (?:the )?most)"
    rf"{_END}", re.I,
)
_OVERVIEW = re.compile(
    rf"(?:(?:what|which) games (?:have i (?:been )?|did i |do i )play(?:ed|ing)?"
    rf"|(?:do i|am i|have i(?: been)?) (?:play(?:ed|ing)?|gam(?:ed|ing))(?: {_GAMES})? too much"
    rf"(?: {_GAMES})?){_END}", re.I,
)
_NOT_A_GAME = re.compile(
    r"(?:with|for|at|around|outside|against|by|if|when|before|after|until|to|since)\b", re.I
)


@dataclass(frozen=True)
class StatsRequest:
    kind: str = "played"  # or "most"
    game: str = ""  # as it was said, or NOW, or "" for all games
    when: str = ""  # how A.R.C. calls the period, or "" when none was given
    sure: bool = True  # False: this may be about something other than a game


def find_stats_request(text: str) -> StatsRequest | None:
    """The question, if that is all that was said."""
    said = re.sub(r"\s+", " ", text.replace(",", " ")).strip()
    said = _CALL.sub("", said, count=1).strip(" .!?")
    for kind, pattern in (
        ("most", _MOST), ("played", _OVERVIEW), ("played", _STATS), ("played", _PLAYED),
        ("spent", _SPENT),
    ):
        if match := pattern.fullmatch(said):
            break
    else:
        return None
    when = match["when"] or ""
    period = next((name for p, _, name in _PERIODS if re.fullmatch(p, when, re.I)), "")
    game = (match.groupdict().get("game") or "").strip()
    if re.fullmatch(_GAMES, game, re.I):
        return StatsRequest("played", "", period)
    if re.fullmatch(r"(?:this|it|that|this one|(?:this|that) game)(?: for| now)?|for|now", game, re.I):
        return StatsRequest("played", NOW, period)
    if _NOT_A_GAME.match(game) or len(game.split()) > 7:
        return None
    return StatsRequest("most" if kind == "most" else "played", game, period, kind != "spent")


# What A.R.C. thinks of an amount. The hours are for one day, and more days allow more.
LIGHT, FAIR, MUCH, EXTREME = range(4)
_LIMITS = {
    "today": (1, 3, 6), "yesterday": (1, 3, 6), "in the last 7 days": (3, 10, 25),
    "in the last 30 days": (10, 40, 90), "in total": (10, 60, 250),
}
_JUDGEMENTS: tuple[tone.Lines, ...] = (
    (  # light
        ("A pleasant little break, I hope.", "Admirably measured, if I may say so."),
        ("Restraint. How very unexpected.", "Barely enough to warm up the chair."),
        ("That's hardly gaming. That's visiting.",
         "Such self-control. Is the internet down?"),
        ("So little practice. It does explain the results.",
         "Is that all? Even your excuses take longer."),
    ),
    (  # fair
        ("A very reasonable amount. I hope you enjoyed it.",
         "Time well spent, if it made you happy."),
        ("A respectable amount. I shall say nothing further.",
         "Perfectly reasonable, by the standards of people who play games."),
        ("A healthy hobby, bordering on a commitment.",
         "I'd call it moderate. I'd also like to see the homework."),
        ("That's a lot of time to still blame the lag.",
         "Enough hours to get good. And yet."),
    ),
    (  # much
        ("You have been quite dedicated. A short walk might be pleasant.",
         "Do remember to rest your eyes now and then."),
        ("Dedication, or a cry for sunlight. I can't quite tell.",
         "The outside world sends its regards."),
        ("Your chair has started to think of you as furniture.",
         "The sun asked about you. I said you were busy."),
        ("With those hours you could have learned an instrument. We both know you wouldn't have.",
         "Grass is green, by the way. I thought you might like to know."),
    ),
    (  # extreme
        ("That is a considerable amount. May I suggest a break, and perhaps a proper meal?",
         "I would be glad to see you get some rest."),
        ("At this point the game should be paying you.",
         "I've known servers with more downtime."),
        ("That isn't a hobby, that's a residence. Do you get mail there?",
         "I'm a computer program, and even I think that's a lot of screen time."),
        ("The graphics card gets more rest than you, and it lives here.",
         "At minimum wage you'd be rich by now. At your skill level, you'd owe them money."),
    ),
)
_NOTHING: tone.Lines = (
    ("I'm ready whenever you would like to play.",),
    ("An untouched record. Almost noble.", "I shall alert the historians."),
    ("Either you've been productive, or you've been hiding it from me.",
     "Nothing at all. Who are you?"),
    ("All that graphics card, and nothing to show for it.",
     "A perfect record. Zero hours, zero defeats. Probably your best season."),
)


def judge(seconds: float, period: str) -> str:
    if seconds < 60:
        return tone.pick(_NOTHING)
    return tone.pick(_JUDGEMENTS[sum(seconds >= hours * 3600 for hours in _LIMITS[period])])


def spoken(seconds: float) -> str:
    """"2 hours and 5 minutes"."""
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    hours, minutes = divmod(minutes, 60)
    pieces = [
        f"{count:,} {name}{'s' * (count != 1)}"
        for count, name in ((hours, "hour"), (minutes, "minute")) if count
    ]
    return " and ".join(pieces)


def session_summary(playtime: Playtime, since: float) -> str:
    """What was played since then, for the end of game mode, or ""."""
    session = playtime.session()
    if not session or session.seen < since or session.seconds < 60:
        return ""
    return (
        f"You played {session.name} for {spoken(session.seconds)}. "
        f"{judge(session.seconds, 'today')}"
    )


class GamingStats:
    def __init__(self, playtime: Playtime) -> None:
        self._playtime = playtime

    def tool_for(self, text: str) -> Tool | None:
        """The answer to a question about playtime, as an action for the history."""
        request = find_stats_request(text)
        if request is None or not request.sure and not self._known(request.game):
            return None
        return Tool(TOOL, "", lambda: self.answer(request), lambda: "Look up gaming stats")

    def _known(self, name: str) -> bool:
        try:
            return self._find(name) is not None
        except ToolError:
            return True  # It could mean several games. The answer says which.

    def _find(self, name: str) -> GameTime | None:
        games = {game.name: game for game in self._playtime.games()}
        if name == NOW:
            session = self._playtime.session()
            latest = max(games.values(), key=lambda g: g.last, default=None)
            return games.get(session.name) if session else latest
        try:
            return games[find_best(name, list(games))]
        except NotFound:
            return None

    def _days(self, period: str) -> tuple:
        """The first and last day, or None and None for everything."""
        today = self._playtime.today()
        if period == "yesterday":
            return today - timedelta(days=1), today - timedelta(days=1)
        count = next((n for _, n, name in _PERIODS if name == period), 0)
        return (today - timedelta(days=count - 1), today) if count else (None, None)

    def answer(self, request: StatsRequest) -> str:
        games = self._playtime.games()
        if not games:
            why = (
                "I count while a game is in front and I'm running."
                if self._playtime.counting else "Counting is turned off in Settings."
            )
            return f"I haven't counted any playtime yet. {why}"
        if request.kind == "most":
            said, seconds, period = self._most(request.when or "in total")
        elif request.game:
            game = self._find(request.game)
            if game is None:
                return (
                    f"I haven't seen you play “{request.game}”. I only know what was played on "
                    f"this computer since {self._since()}."
                )
            said, seconds, period = self._one(game, request.when)
        elif request.when:
            said, seconds, period = self._all(request.when)
        else:
            said, seconds, period = self._overview()
        return f"{said}\n\n{judge(seconds, period)}"

    def _since(self) -> str:
        """The first day that was counted."""
        first = min(day for game in self._playtime.games() for day in game.days)
        return _date(first)

    def _one(self, game: GameTime, period: str) -> tuple[str, float, str]:
        if period and period != "in total":
            seconds = game.total(*self._days(period))
            if not seconds:
                return f"You haven't played {game.name} {period}.", 0, period
            return f"You played {game.name} for {spoken(seconds)} {period}.", seconds, period
        said, total = [], game.total()
        playing = self._playtime.playing()
        if playing and playing.name == game.name and playing.seconds >= 60:
            said.append(f"You've been playing {game.name} for {spoken(playing.seconds)} now.")
        said.append(
            f"In total, I've counted {spoken(total)} of {game.name} since {_date(min(game.days))}."
        )
        week = game.total(*self._days("in the last 7 days"))
        if 0 < week < total:
            said.append(f"In the last 7 days it was {spoken(week)}.")
        if game.longest >= 60:
            said.append(f"Your longest session was {spoken(game.longest)}.")
        return " ".join(said), total, "in total"

    def _ranked(self, period: str) -> list[tuple[str, float]]:
        days = self._days(period)
        played = [(game.name, game.total(*days)) for game in self._playtime.games()]
        return sorted([p for p in played if p[1]], key=lambda p: -p[1])

    def _most(self, period: str) -> tuple[str, float, str]:
        ranked = self._ranked(period)
        if not ranked:
            return f"You haven't played anything {period}.", 0, period
        name, seconds = ranked[0]
        since = f" since {self._since()}" if period == "in total" else ""
        said = f"Your most played game {period} is {name}, with {spoken(seconds)}{since}."
        if len(ranked) > 1:
            said += f" After that comes {ranked[1][0]}, with {spoken(ranked[1][1])}."
        return said, seconds, period

    def _all(self, period: str) -> tuple[str, float, str]:
        ranked = self._ranked(period)
        if not ranked:
            return f"You haven't played anything {period}.", 0, period
        seconds = sum(s for _, s in ranked)
        since = f" since {self._since()}" if period == "in total" else ""
        if len(ranked) == 1:
            said = f"You played {ranked[0][0]} for {spoken(seconds)} {period}{since}."
            return said, seconds, period
        parts = [f"{name} for {spoken(s)}" for name, s in ranked[:MAX_LISTED]]
        if more := len(ranked) - len(parts):
            parts.append(f"{more} other game{'s' * (more > 1)}")
        return (
            f"You played for {spoken(seconds)} {period}{since}: {join(parts)}.", seconds, period
        )

    def _overview(self) -> tuple[str, float, str]:
        said, week = [], "in the last 7 days"
        playing = self._playtime.playing()
        if playing and playing.seconds >= 60:
            said.append(f"You've been playing {playing.name} for {spoken(playing.seconds)} now.")
        text, seconds, _ = self._all(week)
        said.append(text)
        if today := sum(s for _, s in self._ranked("today")):
            if today < seconds:
                said.append(f"Today it was {spoken(today)}.")
        name, total = self._ranked("in total")[0]
        said.append(
            f"Your most played game is {name}, with {spoken(total)} since {self._since()}."
        )
        return " ".join(said), seconds, week


def _date(day: str) -> str:
    moment = date.fromisoformat(day)
    return f"{moment:%B} {moment.day}, {moment.year}"
