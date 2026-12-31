"""Developer tool: builds dist/ARC.exe, the whole app in one file. Run it on Windows.

    python -m pip install -r requirements.txt pyinstaller pillow
    python tools/build_exe.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))


def main() -> None:
    import PyInstaller.__main__
    from PySide6.QtWidgets import QApplication

    from interface.icon import app_icon

    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    app = QApplication(sys.argv[:1])  # drawing the icon needs one
    icon = build / "arc.png"
    app_icon().pixmap(256, 256).save(str(icon))
    del app
    PyInstaller.__main__.run([
        str(ROOT / "main.py"),
        "--name=ARC", "--onefile", "--windowed", "--noconfirm", "--clean",
        f"--icon={icon}",
        f"--add-data={ROOT / 'voice' / 'models.json'}:voice",
        f"--add-data={ROOT / 'voice' / 'clip'}:voice/clip",
        f"--add-data={ROOT / 'interface' / 'assets'}:interface/assets",
        # Both load their own libraries, which PyInstaller can't see in the code.
        "--collect-all=sherpa_onnx",
        "--collect-all=sounddevice",
        "--collect-all=_sounddevice_data",
        f"--distpath={ROOT / 'dist'}", f"--workpath={build}", f"--specpath={build}",
    ])


if __name__ == "__main__":
    main()
