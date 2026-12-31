# Installing A.R.C. on Windows 11

Setup takes about 15 minutes, mostly downloads. You need about 6 GB of free disk space for everything, including the AI model.

## 1. Install Python and Ollama

- [Python](https://www.python.org/downloads/) 3.11 or newer. A.R.C. is tested with 3.15.
- [Ollama](https://ollama.com/download), which runs the AI model on your computer.

Then open PowerShell (press Start and type "PowerShell") and download the AI model. Skip this if `ollama list` already shows it.

```powershell
ollama pull qwen3.5:4b
```

This model suits a graphics card with 8 GB of memory. You can choose any other installed model later in A.R.C.'s Settings, but it must support tools to control the computer.

## 2. Download A.R.C.

### As one file

`ARC.exe` holds the whole app, so you don't need Python for it. Put it anywhere and double-click it. You still need Ollama and the AI model from step 1.

To get it, sign in to GitHub, open the newest successful run on the [Tests page](https://github.com/Neevan0914/A.R.C./actions/workflows/tests.yml) and download **ARC** under Artifacts. Unzip it, and skip to step 4.

Windows may say "Windows protected your PC", because the file isn't signed with a paid certificate. If you downloaded it from the page above, choose **More info > Run anyway**.

It takes a few seconds to open, because it unpacks itself each time. To update, replace the file.

### As a folder

Paste this into PowerShell:

```powershell
cd $HOME
curl.exe -fL -o arc.zip https://github.com/Neevan0914/A.R.C./archive/refs/heads/main.zip
Expand-Archive arc.zip -DestinationPath .
Rename-Item "A.R.C.-main" ARC
Remove-Item arc.zip
```

Use `curl.exe`, not `Invoke-WebRequest`. The repository's name ends in a dot, and Windows PowerShell drops that dot from the address.

## 3. Start it

Open the `ARC` folder in your user folder and double-click **Start ARC**. The first start installs what A.R.C. needs, which can take a few minutes. After that it opens within seconds.

To start it from the desktop, right-click **Start ARC** and choose **Show more options > Send to > Desktop (create shortcut)**.

The first reply after a break is slower, because Ollama has to load the model.

## 4. Set up voice (optional)

Click the microphone next to the message box, then **Download**. This gets about 810 MB of speech models, once. Then click the microphone again and say, for example, "Arc, how's my battery?"

To have A.R.C. listen all the time, turn on **Always listen for "Arc"** in Settings.

## Updating

Close A.R.C., then paste this into PowerShell. Your settings, speech models and what A.R.C. remembers are kept.

```powershell
cd $HOME
curl.exe -fL -o arc.zip https://github.com/Neevan0914/A.R.C./archive/refs/heads/main.zip
Expand-Archive arc.zip -DestinationPath arc-update
Copy-Item "arc-update\A.R.C.-main\*" ARC -Recurse -Force
Remove-Item arc.zip, arc-update -Recurse
```

If the new version needs anything else, **Start ARC** installs it the next time you open it.

## Uninstalling

Close A.R.C. and delete these folders. Paste each address into File Explorer's address bar to find it.

- `%USERPROFILE%\ARC`: the app
- `%APPDATA%\ARC`: your settings, reminders, playtime, the list of your clips, what A.R.C. remembers, and the log
- `%LOCALAPPDATA%\ARC`: the speech models

To remove the AI model too, run `ollama rm qwen3.5:4b`.

## Fixing problems

| What you see | What to do |
|---|---|
| "Can't reach Ollama" | Start the Ollama app. A.R.C. reconnects within 10 seconds. |
| "The model … is not installed" | Pick an installed model in Settings, or run the `ollama pull` command shown. |
| Replies are slow, or Ollama runs out of memory | Lower **Conversation memory** in Settings, and turn off **Think before answering**. |
| "A.R.C. could not be set up" | Read the message above it. If Python is missing, install it and try again. |
| `No module named 'PySide6'` | Start A.R.C. with **Start ARC**, not with `py main.py`. |
| "The microphone could not be opened" | Connect a microphone. In Windows Settings, open Privacy & security > Microphone, and let desktop apps use it. |
| A.R.C. doesn't react to "Arc" | Press the microphone first: it then also accepts words that sound like "Arc". Speak right after "Arc", in one go: "Arc, open Spotify". Check that the ring moves when you talk. If it doesn't, Windows is using another microphone: choose yours in Settings > System > Sound. |
| A.R.C. hears itself | Use headphones, or lower the volume. |
| "No new clip appeared" | Press Alt+Z and check that Instant Replay is on and that its save shortcut is Alt+F10. If the game runs as administrator, Windows blocks A.R.C. from pressing the shortcut. |
| Dictated words don't appear | Click in the text field first, then say "Arc, type this". Apps that run as administrator can't be typed into. |
| A clip is missing from **My clips** | It was renamed or moved outside A.R.C., or it was recorded by hand instead of with Instant Replay. The file is still in your video folder. |
| A.R.C. won't quit | It is still listening for clips, counting your playtime or waiting for a reminder. Right-click its icon next to the clock and choose **Quit**. |
| A reminder shows no notification | Windows hides them while Do not disturb is on, which it can turn on by itself during games. You still hear A.R.C. |
| Nothing opens | Run the two lines below and read the message they show. |

```powershell
cd $HOME\ARC
.venv\Scripts\python main.py
```

The log is in `%APPDATA%\ARC\arc.log`. It never contains your conversations.
