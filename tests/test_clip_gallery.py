"""The page with the saved clips, with a real three-second video."""

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QFile, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from computer import clip_library
from computer.clip_library import ClipLibrary, is_gallery_request, title_problem
from core.tools import ToolError
from interface import clip_gallery
from interface.clip_gallery import when
from ui_helpers import send, shown, wait_for

VIDEO = Path(__file__).parent / "data" / "clip.mp4"
HADES = "Hades II 2026.12.31 - 20.15.04.02.DVR.mp4"


@pytest.mark.parametrize("text", [
    "show my clips", "Arc, show me my clips.", "open the clip gallery", "my clips",
    "Can you show me all my game clips please?", "where are my clips?", "watch my clips",
    "what clips do I have", "clip gallery",
])
def test_gallery_requests(text):
    assert is_gallery_request(text)


@pytest.mark.parametrize("text", [
    "clip that", "show my gaming stats", "open Clipchamp", "delete my clips",
    "show me clips of cats on YouTube", "where are my paper clips", "find my clips folder",
])
def test_other_requests(text):
    assert not is_gallery_request(text)


# Which files are clips, and what may happen to them


@pytest.fixture
def videos(library, desktop, tmp_path):
    """Two clips and two videos that A.R.C. must leave alone."""
    desktop.videos = tmp_path / "Videos"
    game = desktop.videos / "Hades II"
    game.mkdir(parents=True, exist_ok=True)
    names = (game / HADES, desktop.videos / "saved.mp4", desktop.videos / "Birthday.mp4",
             game / "Hades II 2026.12.31 - 20.15.04.02.mp4")
    for age, path in enumerate(names):
        shutil.copyfile(VIDEO, path)
        os.utime(path, (1_790_000_000 - age * 60,) * 2)
    library.add(desktop.videos / "saved.mp4")
    return desktop.videos


def test_only_clips_are_listed(library, videos):
    first, second = library.clips()
    assert (first.title, first.game, first.path.name) == ("Hades II", "Hades II", HADES)
    assert (second.title, second.game) == ("saved", "")
    assert first.size == VIDEO.stat().st_size


def test_a_new_clip_is_remembered_whatever_its_name(tools, library, desktop):
    save = next(tool for tool in tools if tool.name == "save_clip")
    save.run()
    assert [clip.game for clip in library.clips()] == ["Some Game"]


def test_a_renamed_clip_stays_in_the_gallery(library, videos, tmp_path):
    target = library.rename(library.clips()[0], " My best run.MP4 ")
    assert target == videos / "Hades II" / "My best run.mp4" and target.exists()
    again = ClipLibrary(tmp_path / "clips.json", lambda: [videos])
    assert [clip.title for clip in again.clips()] == ["My best run", "saved"]
    library.rename(library.clips()[0], "my best run")  # only the capitals
    assert library.clips()[0].path.name == "my best run.mp4"


def test_renaming_never_replaces_a_video(library, videos):
    clip = library.clips()[1]
    with pytest.raises(ToolError, match="already a video"):
        library.rename(clip, "Birthday")
    assert clip.path.exists() and len(library.clips()) == 2


@pytest.mark.parametrize("title", [
    "", "a/b", "..\\up", "what?", "ends.", "CON", "nul.old", "x" * 101, "tab\tbed",
])
def test_names_windows_refuses(title):
    assert title_problem(title)


def test_normal_names_are_fine():
    assert not any(map(title_problem, ("Clutch 1v4!", "Ça va", "v2.0 run", "console", "🔥")))


def test_a_failed_rename_changes_nothing(library, videos, monkeypatch):
    def busy(*_):
        raise PermissionError(13, "in use")

    before = library.clips()
    monkeypatch.setattr(Path, "rename", busy)
    with pytest.raises(ToolError, match="Another program"):
        library.rename(before[0], "Other")
    assert library.clips() == before
    assert "Other" not in (library._path).read_text("utf-8")


def test_deleting(library, videos, monkeypatch):
    clip = library.clips()[1]
    library.delete(clip)  # with the real Recycle Bin
    assert not clip.path.exists() and [c.title for c in library.clips()] == ["Hades II"]
    with pytest.raises(ToolError, match="isn't there"):
        library.delete(clip)


    class NoBin(QFile):
        def moveToTrash(self):
            return False

    monkeypatch.setattr(clip_library, "QFile", NoBin)
    with pytest.raises(ToolError, match="not moved"):
        library.delete(library.clips()[0])
    assert len(library.clips()) == 1


@pytest.mark.parametrize("text", ["{", "{}", '[1, "x.txt", "relative.mp4"]', '["C:\\u0000.mp4"]'])
def test_a_damaged_list_is_ignored(tmp_path, text):
    path = tmp_path / "clips.json"
    path.write_text(text)
    library = ClipLibrary(path, lambda: [])
    assert library.clips() == []
    library.add(tmp_path / "new.mp4")
    assert json.loads(path.read_text()) == [str(tmp_path / "new.mp4")]


def test_when():
    now = datetime(2027, 1, 1, 9)
    assert when(datetime(2027, 1, 1, 0, 5).timestamp(), now) == "Today, 12:05 AM"
    assert when(datetime(2026, 12, 31, 14, 22).timestamp(), now) == "Yesterday, 2:22 PM"
    assert when(datetime(2026, 3, 4, 12).timestamp(), now) == "Mar 4, 2026, 12:00 PM"


# The page itself


@pytest.fixture
def gallery(app, window, videos, monkeypatch):
    monkeypatch.setattr(clip_gallery, "PAUSE_MS", 0)
    window.clips_button.click()
    wait_for(app, lambda: window.gallery.list.count() == 2)
    return window.gallery


def click(gallery, row):
    area = gallery.list.visualItemRect(gallery.list.item(row))
    QTest.mouseClick(
        gallery.list.viewport(), Qt.MouseButton.LeftButton, pos=area.center()
    )


def test_previews_and_playing(app, gallery):
    wait_for(app, lambda: len(gallery._previews) == 2)
    assert not any(preview.isNull() for preview in gallery._previews.values())
    assert gallery.count.text() == "2 clips, 1 MB"
    click(gallery, 0)
    player = gallery.player
    wait_for(app, lambda: player.playing and player.player.position() > 200)
    assert gallery.name.text() == "Hades II" and player.time.text().endswith("/ 0:03")
    player.play_button.click()
    assert not player.playing and player.play_button.text() == "Play"
    player.seek.setSliderPosition(2000)
    player.seek.sliderMoved.emit(2000)
    wait_for(app, lambda: player.player.position() >= 2000)
    player.toggle()
    wait_for(app, lambda: not player.playing)  # the end
    gallery.all_button.click()
    assert gallery.clip is None and player.player.source().isEmpty()


def test_renaming_while_it_plays(app, gallery, videos):
    click(gallery, 0)
    wait_for(app, lambda: gallery.player.player.position() > 100)
    gallery.rename_button.click()
    assert gallery.name_box.text() == "Hades II"
    gallery.name_box.setText("a?b")
    gallery.save_button.click()
    assert "doesn't allow ?" in gallery.error.text() and gallery.name_box.isVisible()
    gallery.name_box.setText("Final boss")
    QTest.keyClick(gallery.name_box, Qt.Key.Key_Return)
    assert (videos / "Hades II" / "Final boss.mp4").exists(), gallery.error.text()
    assert gallery.name.text() == "Final boss" and not gallery.name_box.isVisible()
    assert not gallery.error.text()
    gallery.all_button.click()
    wait_for(app, lambda: gallery.list.item(0).text() == "Final boss")


def test_deleting_takes_three_clicks(app, gallery, videos, monkeypatch):
    click(gallery, 0)
    wait_for(app, lambda: gallery.player.player.position() > 100)
    path = gallery.clip.path
    gallery.delete_button.click()
    gallery.delete_button.click()
    assert gallery.delete_button.text() == "Click 1 more time" and path.exists()
    gallery.step_back()  # and it has to start again
    wait_for(app, lambda: gallery.list.count() == 2)
    click(gallery, 0)
    assert gallery.delete_button.text() == "Delete"
    monkeypatch.setattr(clip_gallery, "PAUSE_MS", 60_000)
    for _ in range(5):
        gallery.delete_button.click()
    assert path.exists(), "quick clicks must not confirm"
    monkeypatch.setattr(clip_gallery, "PAUSE_MS", 0)
    gallery.delete_button.click()
    gallery.delete_button.click()
    assert not path.exists() and (videos / "Birthday.mp4").exists()
    wait_for(app, lambda: gallery.list.count() == 1)


def test_a_broken_video(app, gallery, videos):
    (videos / "saved.mp4").write_bytes(b"not a video")
    gallery.refresh()
    wait_for(app, lambda: gallery.count.text() == "2 clips, 1 MB" and len(gallery._previews) >= 2)
    click(gallery, 0)  # changing it made it the newest
    wait_for(app, lambda: "can't be played" in gallery.error.text())


def test_asking_for_it(app, window, videos, ollama, fake_voice):
    send(window, "Arc, show my clips")
    wait_for(app, lambda: window.gallery.list.count() == 2)
    assert window._in_gallery and ollama.requests == []
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert not window._in_gallery and window.gallery.list.count() == 0
    fake_voice.heard = ["Arc, open my clips."]
    window.conversation.mic_button.click()
    wait_for(app, lambda: window._in_gallery)
    assert ollama.requests == []
    window._on_command("hi")  # anything else is answered in the chat
    assert not window._in_gallery
    wait_for(app, lambda: shown(window)[-1] == ("assistant", "Hello there"))


def test_a_new_clip_appears(app, window, gallery):
    window._on_command("clip that")
    wait_for(app, lambda: gallery.list.count() == 3)
    assert window._in_gallery


def test_no_clips(app, window):
    window.clips_button.click()
    wait_for(app, lambda: window.gallery.empty.isVisible())
    assert not window.gallery.list.isVisible()
    window.clips_button.click()
    assert not window._in_gallery and window.clips_button.text() == "My clips"


def test_closing_during_a_clip(app, window, gallery):
    click(gallery, 0)
    wait_for(app, lambda: gallery.player.playing)
    window.close()
    assert not window.isVisible() and not gallery.player.playing


def test_show_in_folder(gallery, app, monkeypatch):
    opened = []
    monkeypatch.setattr(clip_gallery.subprocess, "Popen", lambda command: opened.append(command))
    click(gallery, 0)
    gallery.folder_button.click()
    path = gallery.clip.path
    assert opened == [
        f'explorer.exe /select,"{path}"' if sys.platform == "win32"
        else ["xdg-open", str(path.parent)]
    ]
