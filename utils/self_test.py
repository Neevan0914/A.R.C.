"""`ARC.exe --self-test`: checks that everything the app needs was packed into it."""

from __future__ import annotations

import logging


def run() -> int:
    log = logging.getLogger("arc")
    try:
        import httpx
        import psutil
        import sherpa_onnx
        import sounddevice
        from PySide6.QtGui import QIcon
        from PySide6.QtMultimedia import QMediaFormat
        from PySide6.QtMultimediaWidgets import QVideoWidget  # noqa: F401

        from interface import theme
        from voice import clip_lines
        from voice.clip_listener import ClipSpotter
        from voice.engines import load_engines
        from voice.model_store import ModelStore

        httpx.Client().close()  # loads the certificates for the model download
        sounddevice.query_devices()
        psutil.virtual_memory()
        sherpa_onnx.VadModelConfig()
        for name in ("mic.svg", "mic-on.svg", "check.svg", "chevron.svg"):
            if QIcon(theme.asset(name)).pixmap(24, 24).isNull():
                raise RuntimeError(f"{name} can't be shown")
        playable = QMediaFormat().supportedVideoCodecs(QMediaFormat.ConversionMode.Decode)
        if QMediaFormat.VideoCodec.H264 not in playable:
            raise RuntimeError("clips can't be played")
        ClipSpotter().feed(clip_lines.load("good")[0])
        for key in clip_lines.LINES:
            clip_lines.load(key)
        store = ModelStore()
        if store.missing():
            log.info("Self-test: the speech models are not downloaded, so they were not tested")
        else:
            engines = load_engines(store.folder)
            engines.synthesizer.speak("Hello.", lambda: False)
    except Exception:
        log.exception("Self-test failed")
        return 1
    log.info("Self-test passed")
    return 0
