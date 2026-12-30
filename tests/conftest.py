"""Shared fixtures, including a stand-in Ollama server on a real local port."""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent.parent))


class FakeOllama:
    """Speaks the parts of the Ollama API that A.R.C. uses, over HTTP."""

    def __init__(self, port: int = 0) -> None:
        self.models = ["qwen3.5:4b"]
        self.reply = ["Hello", " there"]
        self.thoughts: list[str] = []
        self.delay = 0.0
        self.error: tuple[int, str] | None = None
        self.break_after: int | None = None  # drop the connection after N pieces
        self.done_reason = "stop"
        self.supports_thinking = True
        self.requests: list[dict] = []
        self.client_left = threading.Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send_json(self, status, data):
                body = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.send_json(200, {"models": [{"name": n} for n in fake.models]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append(body)
                if body["think"] and not fake.supports_thinking:
                    self.send_json(400, {"error": '"m" does not support thinking'})
                    return
                if fake.error:
                    self.send_json(fake.error[0], {"error": fake.error[1]})
                    return
                self.send_response(200)
                self.end_headers()
                try:
                    for text in fake.thoughts:
                        self.line({"message": {"content": "", "thinking": text}, "done": False})
                    for index, text in enumerate(fake.reply):
                        if index == fake.break_after:
                            return
                        self.line({"message": {"content": text}, "done": False})
                        time.sleep(fake.delay)
                    self.line({
                        "message": {"content": ""}, "done": True,
                        "done_reason": fake.done_reason,
                        "eval_count": 50, "eval_duration": 1_000_000_000,
                    })
                except OSError:
                    fake.client_left.set()

            def line(self, data):
                self.wfile.write(json.dumps(data).encode() + b"\n")
                self.wfile.flush()

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.host = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def ollama():
    fake = FakeOllama()
    yield fake
    fake.close()
