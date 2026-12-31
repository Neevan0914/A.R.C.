"""Starting music in an app, and checking that it really plays.

Windows keeps a list of the apps that can play something, the same one that shows on
the volume flyout. Asking an app on that list to play can't pause music that is already
on, which the play/pause key would do.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass

from computer.games import Game, GameLibrary
from computer.windows_api import WindowsDesktop
from core.tools import ToolError

START_SECONDS = 16.0  # an app that has to open first takes a while
KEY_AFTER_SECONDS = 10.0
PAUSE_SECONDS = 0.7

# A fixed script. The app to play is passed in the environment, never as code.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($operation, $type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
  if (-not $task.Wait(4000)) { throw 'No answer' }
  $task.Result
}
$type = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$manager = Await ($type::RequestAsync()) $type
$found = @(foreach ($session in $manager.GetSessions()) {
  $app = $session.SourceAppUserModelId
  if ($env:ARC_PLAY -and $app -eq $env:ARC_PLAY) {
    Await ($session.TryPlayAsync()) ([bool]) | Out-Null
  }
  @{ app = $app; status = [string]$session.GetPlaybackInfo().PlaybackStatus }
})
ConvertTo-Json -Compress -InputObject $found
"""


@dataclass(frozen=True)
class Session:
    app: str  # an id such as Spotify.exe
    playing: bool


def media_sessions(play: str = "") -> list[Session]:
    """The apps that can play something now. First asks the one called `play` to do so."""
    try:
        output = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            capture_output=True, timeout=9, check=True, env={**os.environ, "ARC_PLAY": play},
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
        rows = json.loads(output.decode("utf-8-sig"))
        return [Session(str(row["app"]), row["status"] == "Playing") for row in rows]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        raise ToolError("Windows did not say what is playing.") from exc


def _belongs(session: Session, game: Game) -> bool:
    found = session.app.casefold()
    if game.app and found == game.app.app_id.casefold():
        return True
    return "".join(filter(str.isalnum, game.name.casefold())) in found.replace(" ", "")


class MusicPlayer:
    def __init__(
        self, library: GameLibrary, desktop: WindowsDesktop,
        sessions: Callable[..., list[Session]] = media_sessions,
    ) -> None:
        self._library, self._desktop, self._sessions = library, desktop, sessions

    def start(self, name: str) -> str:
        """Open the app if needed and make it play. Says so only once it does."""
        game = self._library.find(name)
        failed = ToolError(f"{game.name} is open, but it didn't start playing. Press play there.")

        def mine(sessions: list[Session]) -> Session | None:
            own = [s for s in sessions if _belongs(s, game)]
            return next((s for s in own if s.playing), own[0] if own else None)

        try:
            session = mine(self._sessions())
        except ToolError:
            session = None  # The app can still be opened.
        if session and session.playing:
            return f"{game.name} was already playing."
        if session is None:
            self._library.open(game)

        began, pressed, everything = time.monotonic(), False, []
        while (waited := time.monotonic() - began) < START_SECONDS:
            try:
                everything = self._sessions(session.app if session else "")
            except ToolError as exc:
                raise failed from exc
            session = mine(everything)
            # With the key, the app may show up under a name that isn't recognised.
            if (session and session.playing) or (pressed and any(s.playing for s in everything)):
                return f"{game.name} is playing."
            if not everything and not pressed and waited >= KEY_AFTER_SECONDS:
                # Some apps only join the list once they play. With nothing on it, the
                # key can't pause anything.
                self._desktop.press_media_key("play_pause")
                pressed = True
            time.sleep(PAUSE_SECONDS)
        raise failed
