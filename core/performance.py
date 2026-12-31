"""Answers "Arc, why is my game lagging?".

The question is recognised here and the answer is worked out here, not by the AI. The
AI would first have to load, into the very memory that the game is short of.
"""

from __future__ import annotations

import re

from computer.performance import AI, APP, GB, MB, SELF, WINDOWS, Program, Reading
from core import tone
from core.app_closer import app_label
from core.game_mode import CALL

TOOL = "check_performance"

_PLAY = r"(?:l[ae]gg(?:ing|y)|stutter(?:ing|y)|chopp(?:y|ing)|freez(?:ing|y))"  # often heard as "legging"
_BAD = rf"(?:{_PLAY}|(?:(?:running|going) (?:so |very |really )?)?(?:slow(?:ly)?|bad(?:ly)?|poorly|terribl[ey]))"
_SURELY = r"(?:l[ae]gg(?:ing|y)|stuttering)"  # nothing but a computer does these
_VERY = r"(?:(?:so|really|very|this|still|suddenly|kind of|being|getting) )*"
_MINE = (
    r"(?:it|this|everything|(?:the|my|this) (?:\w+ )?"
    r"(?:game|pc|computer|laptop|fps|frame ?rate))"
)
_PARTS = r"(?:cpu|processor|ram|memory|gpu|graphics card|vram|graphics memory|video memory)"
_QUESTION = re.compile(
    CALL + r"(?:"
    rf"why(?:['’]?s| is| are)? {_MINE} {_VERY}{_BAD}"
    r"|why(?:['’]?s| is) (?!.*\b(?:internet|wi-?fi|connection|network|video|phone|tv)\b)"
    rf"(?:[\w'’:-]+ ){{1,5}}?{_VERY}{_SURELY}"
    rf"|why am i {_VERY}{_SURELY}"
    r"|why (?:do i have|am i getting|is there) (?:so much |such |all this )?"
    r"(?:lag|low fps|bad fps|(?:a )?low frame ?rate)"
    rf"|(?:my|the) game(?:['’]?s| is| keeps) {_VERY}{_PLAY}"
    rf"|what(?:['’]?s| is) (?:making|causing) (?:{_MINE} (?:to )?)?(?:the |my |this )?"
    r"(?:lag|stutter|slow)(?:s|ging|ing)?"
    rf"|what(?:['’]?s| is) (?:using|eating|hogging|taking)(?: up)?(?: all)?(?: of)? "
    rf"(?:my |the )?{_PARTS}"
    r"|(?:run a |do a )?performance check|check (?:the |my )?(?:game['’]?s )?performance"
    r")(?: (?:right )?now| so much| today| again| please)*[\s.!?]*",
    re.IGNORECASE,
)

_BUTLER = ("I hope that helps. I'm happy to check again at any time.",)
_QUIPS: dict[str, tone.Lines] = {
    "battery": (
        _BUTLER,
        ("Electricity remains the leading cause of performance.",
         "Even I need to be plugged in to be this charming."),
        ("The charger is that long thing with the plug. You may have met.",
         "Electricity. All the best computers use it."),
        ("I ran a full diagnosis to tell you to plug it in. Let that sink in.",
         "The cable was right there. It has been right there all along."),
    ),
    "wrong_card": (
        _BUTLER,
        ("An expensive graphics card is sitting this one out. It must be lovely.",),
        ("You bought a racehorse and hitched up the donkey.",),
        ("All that money for a graphics card, and you're using it as ballast.",),
    ),
    "heat": (
        _BUTLER,
        ("At least your hands are warm.", "It isn't lag, it's a sauna."),
        ("On the bright side, you could fry an egg on it.",
         "It's a laptop, not a radiator, though I see the confusion."),
        ("You aren't playing a game, you're slow-cooking a computer.",
         "When did you last clean those vents? No, don't tell me."),
    ),
    "vram": (
        _BUTLER,
        ("Those textures had better be worth it.",),
        ("Every pebble in high definition. Truly, the heart of any game.",),
        ("Ultra textures, so you can lose in exquisite detail.",),
    ),
    "ram": (
        _BUTLER,
        ("One day we'll discuss what all of that is open for.",
         "Memory, much like patience, is finite."),
        ("Closing things is free, you know. I checked.",
         "I'm sure every last bit of that is essential."),
        ("You don't close programs, do you? You collect them.",
         "This isn't multitasking. It's hoarding."),
    ),
    "cpu": (
        _BUTLER,
        ("It is doing its best, and its best is busy.",),
        ("The processor would like a word, once it has a moment.",),
        ("The processor would file a complaint, but you've left it no time to write one.",),
    ),
    "gpu_shared": (
        _BUTLER,
        ("Sharing is a virtue, though not in the middle of a match.",),
        ("A bold moment to teach the graphics card about sharing.",),
        ("One graphics card, two jobs, and a player who wonders why. Marvellous.",),
    ),
    "gpu": (
        _BUTLER,
        ("The card is giving it everything. The game simply wants more.",
         "Rarely has so much silicon been so sincerely busy."),
        ("Everything on ultra, and now we're surprised. How novel.",
         "The card is trying. Do lower your expectations, or at least the shadows."),
        ("The card is at its limit. I'd say the same of the player, but I'm being polite.",
         "Maximum settings, minimum mercy. The poor thing never stood a chance."),
    ),
    "none": (
        _BUTLER,
        ("The computer pleads not guilty.", "I hesitate to raise other theories."),
        ("The computer is fine. I'll let you work out who that leaves.",
         "Blaming the lag was a good plan while it lasted."),
        ("The computer is innocent. The suspect list is now one person long.",
         "It isn't the lag. I'm so sorry you had to find out this way."),
    ),
}


def is_lag_question(text: str) -> bool:
    return _QUESTION.fullmatch(text.strip().replace(",", "")) is not None


def _name(program: Program) -> str:
    if program.kind == SELF:
        return "A.R.C. itself"
    if program.kind == AI:
        return "my own AI"
    return program.label or app_label(program.name)


def _start(text: str) -> str:
    return text[:1].upper() + text[1:]


def _gb(size: float) -> str:
    return f"{size / GB:.1f} GB"


def _advice(program: Program) -> str:
    """What to do about a program that takes too much. Only an app is worth closing."""
    if program.kind == AI:
        return "Say “Arc, game time” and I'll unload it."
    if program.kind == SELF:
        return "Closing my window would help, much as it pains me."
    if program.kind == WINDOWS:
        return "That is part of the system, so let it finish instead of closing it."
    return f"Closing {_name(program)} would help."


def _most(programs: list[Program], what: str, at_least: float) -> Program | None:
    top = max(programs, key=lambda p: getattr(p, what), default=None)
    return top if top and getattr(top, what) >= at_least else None


def causes(r: Reading) -> list[tuple[str, str]]:
    """What holds the game back, worst first, as a key and an explanation."""
    found = []
    game = r.game.label if r.game else ""
    # What the desktop holds is mostly shared with the programs that it shows.
    others = [p for p in r.others if p.name not in ("dwm.exe", "csrss.exe")]

    if r.on_battery:
        found.append(("battery", "The laptop is running on battery, which slows down the "
                      "graphics card and the processor a lot. Plug it in."))
    if r.wrong_card:
        found.append(("wrong_card", f"{game} seems to run on the slower built-in graphics, "
                      "while the NVIDIA card has nothing to do. In Windows Settings, open "
                      "System, Display, Graphics, and set the game to High performance."))
    card = r.nvidia
    if card and card.too_hot and (r.gpu or 0) >= 50 and not r.wrong_card:
        found.append(("heat", f"The graphics card is at {card.celsius} degrees Celsius and is "
                      "slowing itself down to cool off. Clear the vents, raise the back of "
                      "the laptop, or turn the fans up."))
    if card and card.total and card.used / card.total >= 0.92 and not r.wrong_card:
        text = f"Graphics memory is nearly full, at {_gb(card.used)} of {_gb(card.total)}."
        if top := _most(others, "vram", 300 * MB):
            text += f" {_start(_name(top))} holds about {_gb(top.vram)} of it. {_advice(top)}"
        elif game:
            text += f" Hardly anything else uses it, so lower the texture quality in {game}."
        found.append(("vram", text))
    if r.ram_used / r.ram_total >= 0.88:
        text = f"Memory is nearly full, at {_gb(r.ram_used)} of {_gb(r.ram_total)}."
        users = sorted((p for p in others if p.ram >= 500 * MB and p.kind != WINDOWS),
                       key=lambda p: -p.ram)[:2]
        if users:
            names = " and ".join(f"{_name(p)} with {_gb(p.ram)}" for p in users)
            besides = f"Besides {game}, the" if game else "The"
            text += f" {besides} biggest users are {names}." if len(users) > 1 else (
                f" {besides} biggest user is {names}.")
            text += " " + _advice(users[0])
        elif game:
            text += f" {game} uses {_gb(r.game.ram)} of it."
        found.append(("ram", text))
    if r.cpu >= 85:
        text = f"The processor is {r.cpu:.0f}% busy."
        if top := _most(others, "cpu", 10):
            text += f" {_start(_name(top))} uses {top.cpu:.0f}% of it. {_advice(top)}"
        elif game:
            text += (f" That is mostly {game}, so lower settings such as view distance, "
                     "crowds and physics.")
        found.append(("cpu", text))
    if r.gpu is not None and r.gpu >= 90:
        if top := _most(others, "gpu", 15):
            found.append(("gpu_shared", f"The graphics card is {r.gpu:.0f}% busy, and "
                          f"{_name(top)} uses {top.gpu:.0f}%. {_advice(top)}"))
        elif game and r.gpu >= 95:
            found.append(("gpu", f"The graphics card is {r.gpu:.0f}% busy, nearly all of it "
                          f"with {game}. Nothing is wrong, it just can't go faster. Lower the "
                          "resolution or the graphics settings, or turn on DLSS if the game "
                          "has it."))
    return found


def _nothing(r: Reading) -> str:
    said = ["Nothing is running out right now."]
    if r.game and r.busiest_core >= 95:
        said.append("One processor core is at its limit, though, and that can hold a game "
                    "back while the others rest.")
    if top := _most([p for p in r.others if p.kind == APP], "ram", 500 * MB):
        besides = f"Besides {r.game.label}, " if r.game else ""
        said.append(_start(f"{besides}{_name(top)} uses the most memory, {_gb(top.ram)}."))
    if r.game:
        said.append("If you play online, it may be the connection, which I can't measure.")
        if not r.game_in_front:
            said.append("The game wasn't in front when I looked, and many games slow down "
                        "then. Ask by voice while you play for a better answer.")
    return " ".join(said)


def explain(r: Reading) -> str:
    """The whole answer: the reasons, the numbers, and a remark."""
    said = []
    if not r.game:
        said.append("I don't see a game at work right now, so this is about the computer. "
                    "If yours is minimized, ask me by voice while you play.")
    found = causes(r)
    if found:
        said.append(found[0][1])
        said += [f"Also: {text[0].lower() + text[1:] if text.startswith('The ') else text}"
                 for _, text in found[1:2]]
    else:
        said.append(_nothing(r))
    numbers = [f"processor {r.cpu:.0f}%", f"memory {_gb(r.ram_used)} of {_gb(r.ram_total)}"]
    if r.gpu is None:
        numbers.append("and I couldn't read the graphics card")
    else:
        numbers.append(f"graphics card {r.gpu:.0f}%")
        if r.nvidia:
            numbers[-1] += f" at {r.nvidia.celsius} degrees Celsius"
    said.append(f"In numbers: {', '.join(numbers)}.")
    said.append(tone.pick(_QUIPS[found[0][0] if found else "none"]))
    return "\n\n".join([" ".join(said[:-2]), said[-2], said[-1]])
