# A.R.C.

**Apparently Really Clever**: a personal desktop assistant for Windows 11. Its AI runs on your own computer through [Ollama](https://ollama.com), so your conversations stay on your machine.

![The A.R.C. window](docs/screenshot.png)

## What works today

- Typed conversations with a local AI model, streamed as they are written. A.R.C. remembers the conversation until you start a new chat or close the app.
- A Stop button that makes the model stop generating straight away.
- Live CPU, memory and battery readings.
- Computer control, by asking in your own words (see below).
- Voice: talk to A.R.C., and it answers aloud (see below).
- A command history that lists every action, and whether it worked.
- An animated ring that shows what the AI is really doing: for example processing, thinking, acting or responding.
- Settings for the model, your name, conversation memory, thinking and the Ollama address.

## What it can do on your computer

| Ask for | Example |
|---|---|
| Opening an app from your Start menu | "Open Spotify" |
| Opening a website or a web search | "Search the web for pasta recipes" |
| Finding a file by name, then opening it | "Find my resume", then "open the first one" |
| Managing windows | "Snap Chrome to the left" |
| Controlling media and volume | "Pause the music" |
| Checking CPU, memory and battery | "How's my battery?" |

**Safety.** The AI can only pick from this fixed list. Text it writes is never run as code or as a command. Three things need three separate confirmations: closing a window, opening a file that could run a program, and opening a system tool such as PowerShell or the Registry Editor. A confirmation that isn't answered within a minute counts as a no. A.R.C. can't delete or change files.

## Talking to A.R.C.

1. Click the microphone next to the message box. The first time, A.R.C. offers to download its speech models (about 810 MB).
2. Start with "Arc", for example "Arc, open Spotify". Speech that doesn't start with "Arc" is ignored.
3. A.R.C. answers aloud. To interrupt it, click Stop or the microphone, or press Esc.

In Settings you can have it always listen for "Arc" (off by default), and choose when replies are spoken. While always listening, you can also say "Arc, stop". With loud speakers, interrupting by voice works better with headphones.

Your speech is processed on your computer and is never sent anywhere or saved. The speech models use the processor, so the graphics card stays free for the AI model. They take about 1 GB of memory once you first use voice. Sensitive actions always need clicks to confirm, never just your voice.

## What comes next

Polish, more testing, and a full install guide.

## Set up on Windows 11

You need [Python 3.11 or newer](https://www.python.org/downloads/) and [Ollama](https://ollama.com/download).

1. Download the model (a few GB). Skip this if you already have it.

   ```powershell
   ollama pull qwen3.5:4b
   ```

2. Get the code. Paste this into PowerShell:

   ```powershell
   cd $HOME
   curl.exe -fL -o arc.zip https://github.com/Neevan0914/A.R.C./archive/refs/heads/main.zip
   Expand-Archive arc.zip -DestinationPath .
   Rename-Item "A.R.C.-main" ARC
   ```

   Use `curl.exe` and not `Invoke-WebRequest`, which drops the dot at the end of the repository name.

3. Open the `ARC` folder in your user folder and double-click **Start ARC**. The first start installs what A.R.C. needs, which can take a few minutes.

The first reply is slower because Ollama has to load the model.

## If something goes wrong

| What you see | What to do |
|---|---|
| `No module named 'PySide6'` | Start A.R.C. with **Start ARC**, not with `py main.py`. |
| "Can't reach Ollama" | Start the Ollama app. A.R.C. reconnects by itself within 10 seconds. |
| "The model … is not installed" | Pick an installed model in Settings, or run the `ollama pull` command shown. |
| "The microphone could not be opened" | Connect a microphone, and allow desktop apps to use it in Windows Settings > Privacy & security > Microphone. |
| Replies are slow, or Ollama runs out of memory | Lower "Conversation memory" in Settings, and turn off "Think before answering". |

Settings and the log file are in `%APPDATA%\ARC`. The log never contains your conversations. The speech models are in `%LOCALAPPDATA%\ARC\models`.

## How the code is organized

| Folder | Purpose |
|---|---|
| `main.py` | Starts the app |
| `core/` | The AI brain: Ollama client, conversation memory, tool checks and confirmations |
| `computer/` | The actions: apps, files, websites, windows, media, system information |
| `voice/` | Listening, the "Arc" trigger, speech recognition and speech |
| `interface/` | The PySide6 window |
| `config/` | Settings |
| `utils/` | Background tasks and logging |
| `tests/` | Automated tests, using a stand-in Ollama server |

To start A.R.C. from PowerShell and see its messages, or to run the tests:

```powershell
cd $HOME\ARC
.venv\Scripts\python main.py
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

## Credits

Speech recognition: [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) by NVIDIA (CC BY 4.0). Voice: [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) by Supertone (OpenRAIL). Speech detection: [Silero VAD](https://github.com/snakers4/silero-vad). All run through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx).
