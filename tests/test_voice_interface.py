import dataclasses

from interface.status_ring import AIState
from interface.voice_controller import MicState
from ui_helpers import app, send, shown, wait_for, window  # noqa: F401
from voice.model_store import ModelFile


def ready(window):
    return window.ring.state is AIState.READY and window._request is None


def use(window, **changes):
    window._save_settings(dataclasses.replace(window.settings, **changes))


def test_spoken_command_gets_a_spoken_reply(app, window, ollama, fake_voice):
    ollama.reply = ["Sure. ", "It is **sunny** today."]
    fake_voice.heard = ["Arc, how is the weather?"]
    window.conversation.box.setPlainText("half-typed")
    window.conversation.mic_button.click()
    wait_for(app, lambda: len(fake_voice.said) == 1 and ready(window))
    assert shown(window) == [
        ("user", "how is the weather?"), ("assistant", "Sure. It is **sunny** today."),
    ]
    assert fake_voice.said == ["Sure. It is sunny today."]
    assert window.conversation.box.toPlainText() == "half-typed"
    assert window.voice.mic is MicState.OFF


def test_typed_message_is_answered_silently(app, window, fake_voice):
    window.voice.prepare_voice()
    send(window, "hi")
    wait_for(app, lambda: ready(window) and len(shown(window)) == 2)
    assert fake_voice.said == []


def test_always_speak_setting(app, window, fake_voice):
    use(window, speak_replies="always")
    wait_for(app, lambda: window.voice._speaker is not None and ready(window))
    send(window, "hi")
    wait_for(app, lambda: fake_voice.said == ["Hello there"])


def test_speech_without_arc_is_not_sent(app, window, ollama, fake_voice):
    fake_voice.heard = ["Open Spotify"]
    window.conversation.mic_button.click()
    wait_for(app, lambda: shown(window))
    assert shown(window)[0][0] == "error" and "Open Spotify" in shown(window)[0][1]
    assert ollama.requests == []


def test_mic_button_again_cancels(app, window):
    button = window.conversation.mic_button
    button.click()
    wait_for(app, lambda: window.voice.mic is MicState.ONCE)
    assert button.isChecked() and window.ring.state is AIState.LISTENING
    button.click()
    wait_for(app, lambda: window.voice.mic is MicState.OFF)
    assert not button.isChecked() and ready(window)


def test_speech_can_be_interrupted(app, window, fake_voice):
    fake_voice.hold, fake_voice.heard = True, ["Arc, tell me a story"]
    window.conversation.mic_button.click()
    wait_for(app, lambda: window.ring.state is AIState.SPEAKING)
    assert window.conversation.send_button.text() == "Stop"
    window.conversation.send_button.click()
    wait_for(app, lambda: ready(window))
    assert window.conversation.send_button.text() == "Send"


def test_always_listening(app, window, ollama, fake_voice):
    assert window.voice.mic is MicState.OFF, "it must be off by default"
    use(window, always_listen=True)
    wait_for(app, lambda: window.voice.mic is MicState.ALWAYS)
    fake_voice.heard = ["Just talking to a friend."]
    wait_for(app, lambda: not fake_voice.heard)
    fake_voice.heard = ["Arc, hello"]
    wait_for(app, lambda: ready(window) and len(shown(window)) == 2)
    assert [r["messages"][-1]["content"] for r in ollama.requests] == ["hello"]
    assert window.voice.mic is MicState.ALWAYS
    use(window, always_listen=False)
    wait_for(app, lambda: window.voice.mic is MicState.OFF)


def test_saying_stop_silences_without_asking_the_ai(app, window, ollama, fake_voice):
    use(window, always_listen=True)
    fake_voice.hold, fake_voice.heard = True, ["Arc, tell me a story"]
    wait_for(app, lambda: window.ring.state is AIState.SPEAKING)
    fake_voice.heard = ["Arc, stop."]
    wait_for(app, lambda: ready(window))
    assert len(ollama.requests) == 1


def test_own_voice_is_not_a_command(app, window, ollama, fake_voice):
    ollama.reply = ["Arc can open apps for you."]
    use(window, always_listen=True)
    fake_voice.heard = ["Arc, what can you do?"]
    wait_for(app, lambda: fake_voice.said and ready(window))
    fake_voice.heard = ["Arc can open apps for you."]
    wait_for(app, lambda: not fake_voice.heard)
    for _ in range(20):
        app.processEvents()
    assert len(ollama.requests) == 1


def test_confirmation_is_announced_but_needs_clicks(app, window, ollama, fake_voice, desktop):
    ollama.tool_rounds = [[("manage_window", {"title": "notepad", "action": "close"})]]
    fake_voice.heard = ["Arc, close Notepad"]
    window.conversation.mic_button.click()
    wait_for(app, window.confirm_card.isVisible)
    wait_for(app, lambda: "Please confirm that on the screen." in fake_voice.said)
    assert desktop.log == []


def test_missing_models_are_offered_first(app, window, fake_voice):
    fake_voice.missing.append(ModelFile("a.onnx", "https://models.test/a", 5_000_000, "0"))
    window.conversation.mic_button.click()
    assert window.voice_card.isVisible() and "5 MB" in window.voice_card.text.text()
    assert window.voice.mic is MicState.OFF
    assert not window.conversation.mic_button.isChecked()
