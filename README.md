# A.R.C.

**Apparently Really Clever**: a personal desktop assistant for Windows 11. Its AI runs on your own computer through [Ollama](https://ollama.com), so your conversations stay on your machine.

![The A.R.C. window](docs/screenshot.png)

## What works today

- Typed conversations with a local AI model, streamed as they are written. A.R.C. remembers the conversation until you start a new chat or close the app.
- A Stop button that makes the model stop generating straight away.
- Live CPU, memory and battery readings.
- An animated ring that shows what the AI is really doing: ready, processing, thinking, responding or offline.
- Settings for the model, your name, conversation memory, thinking and the Ollama address.

## What comes next

1. **Computer control:** opening apps and websites, file search, media and window control, with a command history. Sensitive actions will ask for confirmation three times.
2. **Voice:** speech recognition, spoken replies you can interrupt, the "Arc" trigger and a voice visualizer.
3. **Polish** and a full install guide.

A.R.C. can't do these yet, and it will say so if you ask.

## Set up on Windows 11

You need [Python 3.11 or newer](https://www.python.org/downloads/) and [Ollama](https://ollama.com/download).

1. Download the model (a few GB). Skip this if you already have it.

   ```powershell
   ollama pull qwen3.5:4b
   ```

2. Get the code and install what it needs.

   ```powershell
   git clone https://github.com/Neevan0914/A.R.C. ARC
   cd ARC
   py -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

   The clone goes into a folder named `ARC` because Windows folder names can't end with a dot.

3. Start A.R.C.

   ```powershell
   .venv\Scripts\python main.py
   ```

The first reply is slower because Ollama has to load the model.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Can't reach Ollama" | Start the Ollama app. A.R.C. reconnects by itself within 10 seconds. |
| "The model … is not installed" | Pick an installed model in Settings, or run the `ollama pull` command shown. |
| Replies are slow, or Ollama runs out of memory | Lower "Conversation memory" in Settings, and turn off "Think before answering". |

Settings and the log file are in `%APPDATA%\ARC`. The log never contains your conversations.

## How the code is organized

| Folder | Purpose |
|---|---|
| `main.py` | Starts the app |
| `core/` | The AI brain: Ollama client, conversation memory, prompts |
| `computer/` | System information (computer control comes next) |
| `interface/` | The PySide6 window |
| `config/` | Settings |
| `utils/` | Background tasks and logging |
| `tests/` | Automated tests, using a stand-in Ollama server |

Run the tests with:

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```
