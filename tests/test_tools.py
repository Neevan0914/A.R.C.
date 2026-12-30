import asyncio
import sys

import pytest

from computer.apps import App, find_best
from computer.web import clean_url, web_search
from config.settings import Settings
from core.assistant import MAX_TOOL_ROUNDS, Assistant
from core.tools import ToolBox, ToolError, ToolStatus
from test_core import ask, roles


def execute(tools, name, arguments, answers=()):
    """Run one tool. Returns its result, the statuses, and how often it asked."""
    events, asked, answers = [], [], list(answers)

    async def confirm(request):
        asked.append(request.step)
        return answers.pop(0)

    result = asyncio.run(ToolBox(tools).execute(name, arguments, confirm, events.append))
    return result, [e.status for e in events], asked


def test_unknown_tools_and_bad_arguments_never_run(tools, started, desktop):
    for name, arguments in [
        ("delete_everything", {}),
        ("open_app", {}),
        ("open_app", {"name": ["Notepad"]}),
        ("open_app", "Notepad"),
        ("control_media", {"action": "explode"}),
        ("open_file", {"number": True, "action": "open"}),
    ]:
        result, statuses, _ = execute(tools, name, arguments)
        assert result.startswith("FAILED") and statuses == [ToolStatus.FAILED]
    assert started == [] and desktop.log == []


@pytest.mark.parametrize("answers", [[False], [True, False], [True, True, False]])
def test_any_refusal_stops_a_sensitive_action(tools, started, answers):
    result, statuses, asked = execute(tools, "open_app", {"name": "powershell"}, answers)
    assert result.startswith("NOT DONE") and statuses[-1] is ToolStatus.CANCELLED
    assert asked == list(range(1, len(answers) + 1)) and started == []


def test_three_confirmations_allow_a_sensitive_action(tools, started):
    _, statuses, asked = execute(tools, "open_app", {"name": "powershell"}, [True] * 3)
    assert asked == [1, 2, 3] and started == ["Windows PowerShell"]
    assert statuses == [ToolStatus.CONFIRMING, ToolStatus.RUNNING, ToolStatus.DONE]


def test_unanswered_confirmation_is_a_refusal(tools, started, monkeypatch):
    monkeypatch.setattr("core.tools.CONFIRM_TIMEOUT", 0.05)

    async def never(_):
        await asyncio.sleep(60)

    result = asyncio.run(
        ToolBox(tools).execute("open_app", {"name": "powershell"}, never, lambda _: None)
    )
    assert result.startswith("NOT DONE") and started == []


def test_app_matching():
    names = ["Google Chrome", "Visual Studio Code", "Visual Studio 2022", "Word", "WordPad",
             "Spotify", "Uninstall Spotify"]
    assert find_best("chrome", names) == "Google Chrome"
    assert find_best("VS Code", names) == "Visual Studio Code"
    assert find_best("word", names) == "Word"
    assert find_best("spotfy", names) == "Spotify"
    assert find_best("uninstall spotify", names) == "Uninstall Spotify"
    with pytest.raises(ToolError, match="more than one"):
        find_best("visual studio", names)
    with pytest.raises(ToolError, match="Nothing called"):
        find_best("photoshop", names)


def test_system_tools_are_sensitive():
    for name in ("Command Prompt", "Terminal", "Registry Editor", "Run", "Uninstall Spotify"):
        assert App(name, "x").sensitive, name
    for name in ("Notepad", "Google Chrome", "Spotify"):
        assert not App(name, "x").sensitive, name


def test_files_open_only_from_a_search(tools, started):
    assert execute(tools, "open_file", {"number": 1, "action": "open"})[0].startswith("FAILED")
    listing = execute(tools, "search_files", {"query": "RESUME"})[0]
    assert "Found 3 files" in listing and "notes" not in listing
    numbers = {line.split(". ", 1)[1].split(" (")[0]: int(line.split(".")[0])
               for line in listing.split("\n")[1:]}
    execute(tools, "open_file", {"number": numbers["Resume 2026.pdf"], "action": "open"})
    assert started == ["Resume 2026.pdf"]
    # A program asks first; no answers are given here, so refuse it.
    result, _, asked = execute(
        tools, "open_file", {"number": numbers["resume tool.exe"], "action": "open"}, [False]
    )
    assert asked == [1] and result.startswith("NOT DONE") and len(started) == 1


def test_window_and_media_actions(tools, desktop):
    execute(tools, "manage_window", {"title": "spotify", "action": "switch_to"})
    execute(tools, "manage_window", {"title": "notepad", "action": "snap_left"})
    execute(tools, "control_media", {"action": "volume_up"})
    assert desktop.log == [
        ("focus", "Spotify Premium"), ("snap", "left", "Untitled - Notepad"),
        ("key", "volume_up", 5),
    ]
    assert "Spotify Premium" in execute(tools, "list_windows", {})[0]


def test_cpu_is_measured_and_not_a_first_reading_of_zero(tools, monkeypatch):
    monkeypatch.setattr(
        "psutil.cpu_percent", lambda interval=None: 37.0 if interval else 0.0
    )
    assert "CPU 37%" in execute(tools, "get_system_info", {})[0]


def test_web_addresses(monkeypatch):
    assert clean_url("github.com/a?b=1") == "https://github.com/a?b=1"
    for bad in ("file:///c:/x", "javascript:alert(1)", "https://", "https://a b.com",
                "https://user@evil.com", "notasite", "https://x.com:99999", 'https://a.com/"x'):
        with pytest.raises(ToolError):
            clean_url(bad)
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    web_search("cats & dogs")
    assert opened == ["https://www.google.com/search?q=cats+%26+dogs"]


def test_ai_uses_a_tool_and_remembers_it(ollama, tools, started):
    ollama.tool_rounds = [[("open_app", {"name": "Spotify"})]]
    assistant = Assistant(Settings(host=ollama.host), ToolBox(tools))
    assert ask(assistant, "open spotify") == "Hello there"
    assert started == ["Spotify"]
    assert ollama.requests[1]["messages"][-1] == {
        "role": "tool", "tool_name": "open_app",
        "content": "Asked Windows to open Spotify.",
    }
    assert roles(assistant) == ["user", "assistant", "tool", "assistant"]


def test_silent_model_shows_the_real_result(ollama, tools):
    ollama.tool_rounds, ollama.reply = [[("open_app", {"name": "Spotify"})]], []
    assistant = Assistant(Settings(host=ollama.host), ToolBox(tools))
    assert ask(assistant, "open spotify") == "Asked Windows to open Spotify."


def test_tool_loop_ends(ollama, tools, started):
    ollama.tool_rounds = [[("open_app", {"name": "Spotify"})]] * 50
    ask(Assistant(Settings(host=ollama.host), ToolBox(tools)), "loop")
    assert len(started) == MAX_TOOL_ROUNDS
    assert "tools" not in ollama.requests[-1]


def test_model_without_tools_can_still_chat(ollama, tools):
    ollama.supports_tools = False
    assistant = Assistant(Settings(host=ollama.host), ToolBox(tools))
    assert ask(assistant, "hi") == "Hello there"
    assert "can only chat" in ollama.requests[-1]["messages"][0]["content"]


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_real_windows_lists():
    from computer.apps import list_start_apps
    from computer.windows_api import WindowsDesktop

    assert len(list_start_apps()) > 5
    assert isinstance(WindowsDesktop().windows(), list)
