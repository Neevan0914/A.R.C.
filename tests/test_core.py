import asyncio
from datetime import datetime

import pytest

from conftest import chat_in
from config.settings import Settings, SettingsStore, normalize_host
from core.assistant import Assistant, pick_model, system_prompt
from core.conversation import Conversation
from core.ollama_client import ModelNotFound, OllamaClient, OllamaError, OllamaUnavailable


async def refuse(_):
    raise AssertionError("nothing here should need confirmation")


async def collect(assistant, text, confirm=refuse, notify=lambda _: None):
    try:
        stream = assistant.ask(text, "qwen3.5:4b", confirm, notify)
        return "".join([c.content async for c in stream])
    finally:
        await assistant.close()


def ask(assistant, text, *callbacks):
    return asyncio.run(collect(assistant, text, *callbacks))


def roles(assistant):
    return [m["role"] for turn in assistant.conversation._turns for m in turn]


def test_reply_and_follow_up_share_context(ollama):
    assistant = Assistant(Settings(host=ollama.host))
    assert ask(assistant, "hi") == "Hello there"
    ask(assistant, "and again?")
    sent = ollama.requests[1]["messages"]
    assert chat_in(sent) == ["hi", "Hello there", "and again?"]
    assert sent[0]["role"] == "system"


def test_unanswered_question_is_forgotten(ollama):
    ollama.error = (500, "out of memory")
    assistant = Assistant(Settings(host=ollama.host))
    with pytest.raises(OllamaError, match="out of memory"):
        ask(assistant, "hi")
    assert roles(assistant) == []


def test_partial_reply_is_remembered_when_connection_drops(ollama):
    ollama.break_after = 1
    assistant = Assistant(Settings(host=ollama.host))
    with pytest.raises(OllamaError):
        ask(assistant, "hi")
    assert roles(assistant) == ["user", "assistant"]


def test_missing_model(ollama):
    ollama.error = (404, "model 'qwen3.5:4b' not found")
    with pytest.raises(ModelNotFound, match="ollama pull"):
        ask(Assistant(Settings(host=ollama.host)), "hi")


def test_ollama_not_running(ollama):
    ollama.close()
    with pytest.raises(OllamaUnavailable):
        ask(Assistant(Settings(host=ollama.host)), "hi")


def test_thinking_falls_back_when_unsupported(ollama):
    ollama.supports_thinking = False
    assistant = Assistant(Settings(host=ollama.host, thinking=True))
    assert ask(assistant, "hi") == "Hello there"
    assert [r["think"] for r in ollama.requests] == [True, False]


def test_list_models(ollama):
    async def run():
        client = OllamaClient(ollama.host)
        try:
            return await client.list_models()
        finally:
            await client.close()

    assert asyncio.run(run()) == ["qwen3.5:4b"]


def test_old_turns_are_dropped_to_fit():
    conversation = Conversation()
    for index in range(20):
        conversation.add_turn([
            {"role": "user", "content": f"q{index} " + "x" * 300},
            {"role": "assistant", "content": f"a{index} " + "x" * 300},
        ])
    prompt = conversation.build_prompt("system", [{"role": "user", "content": "latest"}], 1000)
    assert [m["role"] for m in prompt[:2]] == ["system", "user"]
    assert prompt[-1]["content"] == "latest"
    assert 3 < len(prompt) < 15


def test_current_question_is_kept_even_if_huge():
    question = [{"role": "user", "content": "x" * 100_000}]
    assert len(Conversation().build_prompt("system", question, 1000)) == 2


@pytest.mark.parametrize(
    ("wanted", "installed", "expected"),
    [
        ("qwen3.5:4b", ["llama3:8b", "qwen3.5:4b"], "qwen3.5:4b"),
        ("qwen3.5", ["qwen3.5:latest"], "qwen3.5:latest"),
        ("qwen3.5:4b", ["qwen3.5:27b", "qwen3.5:4b-q4_K_M"], "qwen3.5:4b-q4_K_M"),
        ("qwen3.5:4b", ["llama3:8b"], None),
        ("qwen3.5:4b", [], None),
    ],
)
def test_pick_model(wanted, installed, expected):
    assert pick_model(wanted, installed) == expected


def test_system_prompt_is_honest_about_abilities():
    prompt = system_prompt(Settings(user_name="Sam"), datetime(2026, 1, 2, 9, 5), False)
    assert "cannot open apps" in prompt
    assert "Sam" in prompt and "January 02, 2026, 09:05" in prompt


def test_settings_round_trip(tmp_path):
    store = SettingsStore(tmp_path / "new" / "settings.json")
    assert store.load() == Settings()
    changed = Settings(model="llama3:8b", user_name="Zoë", context_size=4096, thinking=True)
    store.save(changed)
    assert store.load() == changed


@pytest.mark.parametrize("content", ["", "{", "[]", '{"context_size": [], "host": "ftp://x"}'])
def test_damaged_settings_use_defaults(tmp_path, content):
    path = tmp_path / "settings.json"
    path.write_text(content)
    assert SettingsStore(path).load() == Settings()


def test_normalize_host():
    assert normalize_host(" localhost ") == "http://localhost:11434"
    assert normalize_host("https://box:9000/") == "https://box:9000"
    for bad in ("", "ftp://x", "http://", "http://x:99999", "http://x/path"):
        with pytest.raises(ValueError):
            normalize_host(bad)


def test_examples_without_tools_have_no_tool_calls():
    from core.assistant import examples

    plain = examples(can_act=False)
    assert [m["role"] for m in plain] == ["user", "assistant"] * 4
    assert not any("tool_calls" in m for m in plain)
    assert any("tool_calls" in m for m in examples(can_act=True))
