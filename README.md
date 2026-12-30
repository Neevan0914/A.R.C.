# A.R.C.

**Apparently Really Clever**: a personal desktop assistant for Windows 11. Its AI runs on your own computer through [Ollama](https://ollama.com), so your conversations stay on your machine.

![The A.R.C. window](docs/screenshot.png)

## What works today

- Typed conversations with a local AI model, streamed as they are written. A.R.C. remembers the conversation until you start a new chat or close the app.
- A Stop button that makes the model stop generating straight away.
- Live CPU, memory and battery readings.
- Computer control, by asking in your own words (see below).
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

## What comes next

1. **Voice:** speech recognition, spoken replies you can interrupt, the "Arc" trigger and a voice visualizer.
2. **Polish** and a full install guide.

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
| Replies are slow, or Ollama runs out of memory | Lower "Conversation memory" in Settings, and turn off "Think before answering". |

Settings and the log file are in `%APPDATA%\ARC`. The log never contains your conversations.

## How the code is organized

| Folder | Purpose |
|---|---|
| `main.py` | Starts the app |
| `core/` | The AI brain: Ollama client, conversation memory, tool checks and confirmations |
| `computer/` | The actions: apps, files, websites, windows, media, system information |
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
