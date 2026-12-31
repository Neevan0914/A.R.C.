"""Long-term memory: "Arc, remember my locker code is upstairs".

Only what the user asks for is saved, in their own words. The phrases are recognised here
and not by the AI, so nothing it reads or makes up can end up in the memory. The AI does
get to see what is saved, so it can answer "where's my locker code?" weeks later.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from core import tone
from core.app_closer import join
from core.conversation import estimate_tokens, key_words
from core.game_mode import CALL
from core.reminders import find_request, yours
from core.tools import Tool, ToolError

log = logging.getLogger(__name__)

MAX_MEMORIES = 200
MAX_LENGTH = 300
MAX_LISTED = 10  # more than this is too much to listen to

# None of these is about the thing itself, because that may be sad or serious.
_SAVED: tone.Lines = (
    ("", "It is safe with me."),
    ("", "", "It's in good hands, figuratively speaking.", "Unlike most people, I mean that."),
    ("", "I'll add it to the archive of things you'd rather not carry around.",
     "One of us was going to have to."),
    ("Your own memory was never a serious candidate.",
     "Now it's stored somewhere reliable, for a change.",
     "I give it a day before you ask me for it."),
)
_FORGOTTEN: tone.Lines = (
    ("As you wish.",),
    ("", "It never happened.", "Forgetting on command. Do try it sometime."),
    ("Gone. You make it look so easy, I had to try.", "What were we talking about?"),
    ("Gone. Now I know as much about it as you do.",
     "Forgetting things is usually your department."),
)
_EMPTY: tone.Lines = (
    ("I shall be glad to, whenever you like.",),
    ("My mind is, for once, clear.",),
    ("I'm choosing not to take it personally.",),
    ("Either nothing about you is worth noting, or you forgot to tell me.",),
)
_SERIOUS = re.compile(
    r"\b(?:died|dead|death|dying|die|passed away|killed|funeral|grave|cancer|hospital|surgery"
    r"|sick|ill|illness|disease|allerg\w+|asthma|diabet\w+|epilep\w+|seizures?|depress\w+"
    r"|anxi\w+|panic|suicid\w+|divorc\w+|broke up|hurt|scared|afraid|emergency|medicine"
    r"|medication|insulin|miss(?:es)?)\b", re.I,
)

_CALL = re.compile(CALL, re.I)
_LEAD = (
    r"(?:(?:and|also|but|oh|so|now|please|just|can you|could you|would you|will you|you can"
    r"|i need you to|i want you to|you should|you need to)[\s,]+)*"
)
_KEEP = (
    r"(?:remember|memori[sz]e|(?:keep|bear) in mind"
    r"|(?:don['’]?t|do not|never)(?: you)?(?: ever)?(?: let me)? forget"
    r"|(?:make|take) (?:a )?(?:mental )?note(?: of)?|note(?= that\b)"
    r"|for future reference|(?:i want you to )?know(?=.* for (?:later|next time|the future)$))"
)
_SAVE = re.compile(
    rf"(?P<lead>{_LEAD})(?:(?P<keep>{_KEEP})(?: for (?:me|later|next time|the future))?"
    # "Remind" that was meant as, or heard instead of, "remember".
    r"|remind(?= (?:that |my |our |the )(?!.* to ).*\b(?:is|are)\b))"
    r"\b[\s,:]*(?P<rest>.*)", re.I | re.S,
)
# "My cat is called Milo, remember that."
_SAVE_AFTER = re.compile(
    rf"(?P<rest>(?:my|our|the|i|we|i['’]m|i['’]ve|[\w-]+['’]s)\b.+?)(?:\s*[,.;!]\s*|\s+(?:and|so)\s+){_LEAD}"
    r"(?:(?:remember|memori[sz]e|save|don['’]?t forget|do not forget) (?:that|it|this)"
    r"|keep (?:that|it|this) in (?:mind|(?:your )?memory))(?: for (?:me|later|next time))?",
    re.I | re.S,
)
_THAT = re.compile(r"(?:(?:this|the following)\b\s*(?:[,:]\s*|$))?(?:that\b[\s,:]*)?", re.I)
# Reminiscing, and questions such as "remember when we won?"
_TALK = re.compile(
    r"(?:who|what|when|where|why|how|which|if|about|last (?:time|night|week|year))\b"
    r"|(?:me|him|her|us|them|you|anything|nothing|everything|correctly|right)$"
    r"|(?:the|that|this|those) (?:\w+ )?\w+ (?:when|where|we|i|you|from)\b(?!.*\b(?:is|are|was)\b)",
    re.I,
)
_IMPERATIVE = r"(?:always|never|not to|call me|address me|speak|talk to me|answer|reply|be|use|say)\b"
_ONLY_A_NAME = re.compile(r"(?:my|our|the)(?: [^\W\d][\w'’-]*){1,2}", re.I)
_VERB = re.compile(
    r"\b(?:is|are|am|was|were|has|have|had|will|won['’]t|can|can['’]t|could|do|does|don['’]t"
    r"|doesn['’]t|did|didn['’]t|like|likes|love|loves|hate|hates|prefer|prefers|want|wants"
    r"|need|needs|live|lives|work|works|play|plays|go|goes|got|get|gets|start|starts|put|left"
    r"|parked|lent|owe|owes|use|uses|broke|bought|lost|won|know|knows|think|thinks|call|calls"
    r"|isn['’]t|aren['’]t|wasn['’]t|told|said|gave|moved|bites?|eats?|drinks?|sleeps?|[a-z]{3,}ed)\b"
    r"|\b(?:i|you|we|they|he|she|it)['’](?:m|re|ve|ll|d|s)\b|\w['’]s (?:in|on|at|upstairs"
    r"|downstairs|called|named|under|behind|not)\b", re.I,
)
_LOWER = {
    "our", "the", "his", "her", "we", "he", "she", "they", "it", "it's", "this", "that",
    "there", "there's", "a", "an", "every", "on", "in", "at", "today", "tonight", "tomorrow",
    "yesterday", "always", "never", "not", "call", "address", "speak", "talk", "answer",
    "reply", "be", "use", "say", "if", "when", "their", "all", "no", "some",
}

_EVERYTHING = re.compile(
    r"(?:absolutely |literally )?(?:everything|all|(?:all )?(?:of )?(?:(?:my|your|the|those) )?"
    r"memories|(?:all (?:of )?)?your (?:whole |entire |long[ -]term )?memory|all of (?:it|them))"
    r"(?: (?:that )?(?:you(?:['’]ve| have)?(?: ever)? (?:know|remember|remembered|saved|stored|got)"
    r"|i(?:['’]ve| have)?(?: ever)? told you|in your memory))?(?: (?:about|of) me)?", re.I,
)
_FORGET = re.compile(
    rf"{_LEAD}(?:(?P<forget>forget|stop remembering|(?:don['’]?t|do not) remember)"
    r"|(?:delete|remove|erase|clear|wipe)(?=.*\b(?:memories|your memory|(?:the|that|this) memory"
    r"|you (?:know|remember)|told you)\b))\s(?P<rest>.+)", re.I | re.S,
)
_IT = re.compile(r"(?:it|that|this|that one|the last one|what i (?:just )?said)(?: again)?", re.I)
_YOU_KNOW = r"you(?:['’]ve| have)? (?:know|remember|remembered|saved|stored)"
_LIST = re.compile(
    rf"{_LEAD}(?:(?:(?:tell|show) me )?what (?:do you remember|have you (?:remembered|saved|stored))"
    r"(?: (?:about|for) me)?"
    r"|(?:(?:tell|show) me )?what (?:do )?you know about me"
    rf"|(?:tell|show|read|list)(?: me)? (?:everything|all|what)(?: that)? {_YOU_KNOW}(?: about me)?"
    r"|(?:tell|show|read|list)(?: me)? (?:all )?(?:of )?(?:my|your|the) memories"
    r"|what(?:['’]s| is) in your (?:long[ -]term )?memory|what are (?:my|your) memories"
    r"|what (?:did i|have i) (?:tell|ask|told|asked) you to remember"
    r"|do you remember anything(?: about me)?)", re.I,
)
_ABOUT = re.compile(
    rf"{_LEAD}(?:(?:tell|show) me )?(?:what|everything) (?:do )?you "
    r"(?:remember about|know about (?=my\b|our\b))\s*(?P<about>.+)", re.I,
)

# Things that have one value, so a new one takes the place of the old one.
_ONE_VALUE = re.compile(
    r"\b(?:code|combination|combo|password|passcode|pin|number|address|birthday|age|name"
    r"|nickname|gamertag|username|e-?mail|size|height|weight)(?=$| (?:for|of|to|on|at|in)\b)"
    r"|\bfavou?rite\b", re.I,
)
_SUBJECT = re.compile(
    r"((?:my|our|the|[\w-]+['’]s) .+?) (?:is|are)\b|((?:my|our|the) .+)['’]s ", re.I,
)
_DAYS = {"yesterday": -1, "today": 0, "tonight": 0, "tomorrow": 1}
_DAY = re.compile(r"\b(yesterday|today|tonight|tomorrow)\b(?!['’])", re.I)
_COMING = re.compile(
    r"\b(?:today|tonight|tomorrow|next (?:week|month|\w+day)|(?:on|this) (?:mon|tues|wednes"
    r"|thurs|fri|satur|sun)day|at \d{1,2}(?::\d\d)?(?: ?[ap]\.?m)?)\b", re.I,
)
_DEPENDS_ON_DATE = re.compile(
    r"\b(?:next|this|last|ago|in|now|currently|week|month|year|\w+day|years? old|i['’]?a?m \d+)\b",
    re.I,
)


@dataclass(frozen=True)
class Memory:
    id: int
    text: str
    saved: float

    @property
    def words(self) -> set[str]:
        return key_words(self.text)

    def told(self) -> str:
        """As A.R.C. says it: "your locker code is upstairs"."""
        if re.search(r"\b(?:you|your|yours)\b", self.text, re.I):
            return f"“{self.text}”"  # turning "I" into "you" would mix up who is who
        first, _, rest = self.text.partition(" ")
        text = f"{first.lower()} {rest}" if first.lower() in _LOWER else self.text
        return yours(text).rstrip(" .!?")


@dataclass(frozen=True)
class MemoryRequest:
    """What the user wants, taken from what they said."""

    action: str  # "save", "forget", "forget all", "forget last", "list" or "what"
    text: str = ""


def _capital(text: str) -> str:
    """Leaves words such as "iPhone" and links as they are."""
    first = text.split(" ")[0]
    return text[0].upper() + text[1:] if re.fullmatch(r"[^\W\dA-Z]+(?:['’][a-z]+)?", first) else text


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", _CALL.sub("", text.strip(), count=1))
    return re.sub(r"[\s,]+please(?=[\s.!?]*$)", "", text, flags=re.I).strip()


def as_reminder(text: str) -> str:
    """"Remember to eat at 5" said as "remind me to eat at 5", or "" if it isn't one."""
    match = _SAVE.fullmatch(_clean(text).rstrip(" .!?,"))
    if not match or not match["keep"]:
        return ""
    rest = match["rest"]
    if starts := re.match(r"(?:for )?me (?=to\b|in\b|at\b|on\b|about\b|tomorrow\b|tonight\b)", rest, re.I):
        return f"remind me {rest[starts.end():]}"  # "Remind me", misheard
    said = f"remind me {rest}"
    request = find_request(said)
    if not request:
        return ""
    if re.match(r"to\s", rest, re.I):
        if re.match(rf"to {_IMPERATIVE}", rest, re.I) and request.action != "set":
            return ""  # "Remember to always call me Captain"
        return said
    return said if request.action == "set" and request.about.startswith("to ") else ""


def find_memory_request(text: str) -> MemoryRequest | None:
    """The request, or None when the message is about something else."""
    text = _clean(text)
    shouts = re.search(r"\w(!+)$", text)  # may belong to a password
    asks = text.endswith("?")
    text = text.rstrip(" .!?,")
    if _LIST.fullmatch(text):
        return MemoryRequest("list")
    if match := _ABOUT.fullmatch(text):
        return MemoryRequest("list", match["about"])
    if match := _FORGET.fullmatch(text):
        rest = match["rest"]
        if _EVERYTHING.fullmatch(rest):
            return MemoryRequest("forget all")
        if _IT.fullmatch(rest):
            return MemoryRequest("forget last")
        if re.match(r"to\b|me\b|you\b", rest, re.I) or not key_words(rest):
            return None
        return MemoryRequest("forget", rest)
    after = _SAVE_AFTER.fullmatch(text)
    if after and not asks and _VERB.search(after["rest"]) and not _SAVE.match(text):
        return MemoryRequest("save", after["rest"])
    match = _SAVE.fullmatch(text)
    if not match or as_reminder(text):
        return None
    rest = match["rest"]
    if _TALK.match(rest):
        return None
    rest = rest[_THAT.match(rest).end():].strip(" ,:")
    rest = re.sub(r"^to (?=" + _IMPERATIVE + ")", "", rest, flags=re.I)
    unclear = rest.lower() in ("", "this", "it", "that")
    if asks and (not match["lead"] or unclear or _ONLY_A_NAME.fullmatch(rest)):
        return None  # "Remember my locker code?" asks for it.
    rest = re.sub(r"[\s,]+for (?:later|next time|the future)$", "", rest, flags=re.I)
    if unclear and not re.match("remember|memori", match["keep"] or "", re.I):
        return None  # "Don't forget it!"
    if unclear or _ONLY_A_NAME.fullmatch(rest) and not _VERB.search(rest):
        return MemoryRequest("what", "" if unclear else rest)
    return MemoryRequest("save", rest + (shouts[1] if shouts else ""))


def _with_dates(text: str, now: datetime) -> str:
    """"Tomorrow" means nothing next week, so the date is added."""
    def dated(match: re.Match) -> str:
        day = now + timedelta(days=_DAYS[match[1].lower()])
        return f"{match[1]} ({day:%A, %B} {day.day})"

    return _DAY.sub(dated, text, count=1)


def _subject(text: str) -> str:
    match = _SUBJECT.match(text)
    subject = match[1] or match[2] if match else ""
    if not _ONE_VALUE.search(subject):
        return ""
    return " ".join(re.findall(r"\w+", subject.lower()))


class Memories:
    """Everything the user asked A.R.C. to remember. Used from several threads."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._all: list[Memory] = []
        self._forgotten: list[Memory] = []  # still to be taken out of the conversation
        self._just_saved: int | None = None  # what "forget that" is about
        self._next_id = 1
        self._unreadable = False
        self._load()

    def all(self) -> list[Memory]:
        """Oldest first."""
        with self._lock:
            return list(self._all)

    # Changes. If one can't be saved to the disk, it isn't made.

    def add(self, text: str) -> tuple[Memory, Memory | None, bool]:
        """Returns the memory, the one it replaced, and whether it is new."""
        text = " ".join(text.split())
        if len(text) > MAX_LENGTH:
            raise ToolError("That is too long for me to remember. Try it in fewer words.")
        text = _with_dates(_capital(text), datetime.now())
        with self._lock:
            for memory in self._all:
                if memory.text.casefold() == text.casefold():
                    return memory, None, False
            subject = _subject(text)
            old = next((m for m in self._all if subject and _subject(m.text) == subject), None)
            if len(self._all) - bool(old) >= MAX_MEMORIES:
                raise ToolError(
                    f"I already remember {MAX_MEMORIES} things, which is all I can hold. "
                    "Delete some in Settings first."
                )
            memory = Memory(self._next_id, text, time.time())
            self._store([m for m in self._all if m is not old] + [memory])
            self._next_id += 1
            if old:
                self._forgotten.append(old)
            return memory, old, True

    def remove(self, ids: Iterable[int]) -> None:
        ids = set(ids)
        with self._lock:
            gone = [m for m in self._all if m.id in ids]
            self._store([m for m in self._all if m.id not in ids])
            self._forgotten += gone

    def take_forgotten(self) -> list[Memory]:
        with self._lock:
            forgotten, self._forgotten = self._forgotten, []
            return forgotten

    # For the AI

    def for_prompt(self, question: str, token_budget: int) -> list[str]:
        """What fits: first what the question mentions, then the newest."""
        asked = key_words(question)
        chosen = {}
        for memory in sorted(
            self.all(), key=lambda m: (len(m.words & asked), m.saved, m.id), reverse=True
        ):
            line = memory.text
            if _DEPENDS_ON_DATE.search(line):
                saved = datetime.fromtimestamp(memory.saved)
                line += f" [said on {saved:%B} {saved.day}, {saved.year}]"
            token_budget -= estimate_tokens(line)
            if token_budget < 0:
                break
            chosen[memory.id] = line
        return [chosen[i] for i in sorted(chosen)]

    # Requests in the user's own words. Each action returns what really happened.

    def take_just_saved(self) -> int | None:
        """What the last message saved, if it did."""
        just_saved, self._just_saved = self._just_saved, None
        return just_saved

    def find(self, text: str, just_saved: int | None = None) -> MemoryRequest | None:
        request = find_memory_request(text)
        if request is None:
            return None
        if request.action == "forget last":
            found = [m for m in self.all() if m.id == just_saved]
            return MemoryRequest("forget", found[0].text) if found else None
        if request.action == "list" and request.text and not self._about(request.text):
            return None  # The AI may know, from this conversation.
        if request.action == "forget" and not self._about(request.text):
            # "Forget the homework, let's play" isn't about the memory.
            clear = re.match(r"(?:my|our|that|about my|what i|the memory|that memory)\b", request.text, re.I)
            if not clear or len(request.text.split()) > 9:
                return None
        return request

    def _about(self, text: str) -> list[Memory]:
        words = key_words(text)
        return [m for m in self.all() if words and words <= m.words]

    def tool_for(self, request: MemoryRequest) -> tuple[Tool, dict] | None:
        """The action for a request, and how the AI would have asked for it.

        The AI itself never gets these tools."""
        text = request.text
        if request.action == "save":
            return Tool(
                "remember", "", lambda: self.save(text), lambda: "Remember something"
            ), {"what": text}
        if request.action == "list":
            return Tool("list_memories", "", lambda: self.describe(text), lambda: "List memories"), {}
        if request.action in ("forget", "forget all"):
            every = request.action == "forget all"
            found = self.all() if every else self._about(text)
            many = every or re.match(r"(?:everything|all)\b", text, re.I) and len(found) > 1
            reason = None
            if many and found:
                count = "the one thing" if len(found) == 1 else f"{len(found)} things"
                reason = f"This deletes {count} I remember, and it can't be undone."
            return Tool(
                "forget", "", lambda: self.forget(found, bool(many)),
                lambda: "Forget everything" if every else "Forget something",
                risk=lambda: reason,
            ), {}
        return None

    @staticmethod
    def reply(request: MemoryRequest) -> str:
        """The answer to a request that can't be done as it is."""
        if request.text:
            return f"What about {yours(request.text)}? Say it in one go, such as “remember {request.text} is …”."
        return "Remember what? Say it in one go, such as “remember my bike is in the garage”."

    def save(self, text: str) -> str:
        memory, old, new = self.add(text)
        self._just_saved = memory.id
        told = memory.told()
        if not new:
            return f"I already remember that: {told}." if told[0] != "“" else "I already remember that."
        if told[0] == "“":
            said = "I'll remember that."
        elif re.match(_IMPERATIVE, told, re.I):
            said = f"I'll remember {'' if told.startswith('not to') else 'to '}{told}."
        else:
            said = f"I'll remember{' that' if _VERB.search(memory.text) else ':'} {told}."
        if old:
            said += f" That replaces “{old.text}”."
        if _COMING.search(memory.text):
            return f"{said} I won't bring it up by myself, though. For that, say “remind me”."
        quip = "" if _SERIOUS.search(memory.text) else tone.pick(_SAVED)
        return f"{said} {quip}".rstrip()

    def describe(self, about: str = "") -> str:
        found = self._about(about) if about else self.all()
        if not found:
            return f"You haven't asked me to remember anything yet. {tone.pick(_EMPTY)}"
        if len(found) == 1:
            return f"I remember one thing: {found[0].told()}."
        rows = [m.told() for m in found[-MAX_LISTED:]]
        said = "I remember:\n" + "\n".join(f"- {_capital(row)}" for row in rows)
        if more := len(found) - len(rows):
            said += f"\n\nThose are the newest. There are {more} more, all in Settings."
        return said

    def forget(self, found: list[Memory], every: bool) -> str:
        if not found:
            raise ToolError(
                "I have nothing saved about that, so there is nothing to forget." if self.all()
                else "I don't remember anything yet, so there is nothing to forget."
            )
        if len(found) > 1 and not every:
            raise ToolError(f"Which one? I remember that {join([m.told() for m in found[:5]])}.")
        self.remove(m.id for m in found)
        if len(found) > 1:
            return f"I've forgotten all {len(found)} things. {tone.pick(_FORGOTTEN)}".rstrip()
        quip = "" if _SERIOUS.search(found[0].text) else tone.pick(_FORGOTTEN)
        return f"I've forgotten “{found[0].text}”. {quip}".rstrip()

    # Saving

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
            log.error("The memories could not be read: %s", exc)
            self._unreadable = True
            return
        except ValueError as exc:
            # Kept aside, so that saving something new doesn't destroy what is in it.
            log.error("The memories are damaged: %s", exc)
            try:
                os.replace(self._path, self._path.with_suffix(".damaged"))
            except OSError:
                self._unreadable = True
            return
        for row in rows[:MAX_MEMORIES]:
            text, saved = (row.get("text"), row.get("saved")) if isinstance(row, dict) else (0, 0)
            if (
                isinstance(text, str) and text.strip() and type(saved) in (int, float)
                and 0 < saved < 32503680000  # the year 3000, which every system can show
            ):
                text = " ".join(text.split())[:MAX_LENGTH + 50]
                self._all.append(Memory(self._next_id, text, saved))
                self._next_id += 1

    def _store(self, memories: list[Memory]) -> None:
        if self._unreadable:
            raise ToolError(
                "I can't read my memory file, so I'm leaving it alone. Restarting me may help."
            )
        if self._path is not None:
            rows = [{k: v for k, v in asdict(m).items() if k != "id"} for m in memories]
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                temp = self._path.with_suffix(".tmp")
                temp.write_text(json.dumps(rows, indent=2, ensure_ascii=False), "utf-8")
                os.replace(temp, self._path)
            except OSError as exc:
                log.error("Could not save the memories: %s", exc)
                raise ToolError("I couldn't save my memory file, so nothing has changed.") from exc
        self._all = memories
