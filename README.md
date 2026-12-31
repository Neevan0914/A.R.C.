# A.R.C.

**Apparently Really Clever**: a personal desktop assistant for Windows 11. Its AI runs on your own computer through [Ollama](https://ollama.com), so your conversations stay on your machine.

![The A.R.C. window](docs/screenshot.png)

## What works today

- Typed conversations with a local AI model, streamed as they are written. The conversation lasts until you start a new chat or close the app.
- A Stop button that makes the model stop generating straight away.
- Live CPU, memory and battery readings.
- Computer control, by asking in your own words (see below).
- Voice: talk to A.R.C., and it answers aloud (see below).
- Learning how you say "Arc", for when it is often misheard (see below).
- Game clips: say "Arc, clip that" to keep the last seconds of a game (see below).
- Dictation: say "Arc, type this", and what you say next is typed into any app (see below).
- Clip gallery: say "Arc, show my clips" to watch, rename and delete them (see below).
- Game mode: say "Arc, game time" to clear the way and start your game (see below).
- Routines: make your own commands, such as "Arc, homework mode" (see below).
- Reminders and timers: say "Arc, remind me in 20 minutes to eat" (see below).
- Long-term memory: say "Arc, remember my locker code is upstairs", and it still knows next week (see below).
- Daily briefing: say "Arc, good morning" (see below).
- A look at your screen: ask "Arc, what does this error mean?" (see below).
- Performance check: ask "Arc, why is my game lagging?" (see below).
- Gaming stats: ask "Arc, how long have I played today?" (see below).
- A sarcasm slider, from perfect butler to merciless (see below).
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
| Reminders, timers and alarms | "Remind me in 20 minutes to eat" |
| Remembering something for you | "Remember my locker code is upstairs" |
| Your daily briefing | "Good morning" |
| Explaining what is on your screen | "What does this error mean?" |
| Checking CPU, memory and battery | "How's my battery?" |
| Finding out what slows things down | "Why is my game lagging?" |
| Your playtime | "How long have I played today?" |
| Typing what you say into an app | "Type this" |
| Your saved clips | "Show my clips" |

**Safety.** The AI can only pick from this fixed list. Text it writes is never run as code or as a command. Three things need three separate confirmations: closing a window or the apps you picked for game mode or a routine, opening a file that could run a program, and opening a system tool such as PowerShell or the Registry Editor. A confirmation that isn't answered within a minute counts as a no. The AI can't delete or change files. Only you can, for your own clips: renaming and deleting them works with buttons in the clip gallery, and deleting takes three clicks.

## Talking to A.R.C.

1. Click the microphone next to the message box. The first time, A.R.C. offers to download its speech models (about 810 MB).
2. Start with "Arc", for example "Arc, open Spotify". Speech that doesn't start with "Arc" is ignored.
3. A.R.C. answers aloud. To interrupt it, click Stop or the microphone, or press Esc.

In Settings you can have it always listen for "Arc" (off by default), and choose when replies are spoken. While always listening, you can also say "Arc, stop". With loud speakers, interrupting by voice works better with headphones.

### If it often misses "Arc"

Open Settings and press **Teach A.R.C. my "Arc"**, then say "Arc" five times with a pause after each. A take that sounds different from the others doesn't count, so you say it once more. From then on, A.R.C. also compares the sound of what you say with your own "Arc", instead of only going by how it was written down.

Words that sound close to your "Arc" could then set it off a little more often. While always listening, a sound that is close only counts on its own, or when a request such as "open Spotify" follows. **Forget it** goes back to how it was. This doesn't change the small listener for "Arc, clip that" when A.R.C. is closed.

Your speech is processed on your computer and is never sent anywhere or saved. If you teach it your "Arc", only the pattern of the sound is kept, in `my-arc.npz` next to your settings, not a recording. The speech models use the processor, so the graphics card stays free for the AI model. They take about 1 GB of memory once you first use voice. Sensitive actions always need clicks to confirm, never just your voice.

## Dictation

Say "Arc, type this", wait for the chime, and talk. A.R.C. types what you say into the app you are using, a sentence at a time, whenever you pause. Say "Arc, stop" when you're done. It also ends after 15 seconds of silence.

- "Arc, type I'll be ten minutes late" types that straight away, and then keeps going.
- "Arc, type this in Discord" switches to Discord first. The app has to be open.
- You can type "type this" in the message box too, or "type: see you at eight" for only those words.

**Where the words go.** Click in the text field first, because A.R.C. types wherever the cursor is. If you start from A.R.C.'s own window, for example with the microphone button, it goes back to the app you used before. If there is none, the words wait in A.R.C.'s message box, and aren't sent.

**It never presses Enter.** So a message is only sent, and a command only runs, when you do that yourself. There is no way to dictate a new line.

**It never types into the wrong window.** If you switch to another one, dictation ends, and A.R.C. shows you the words it didn't type. It can't tell whether the cursor is in a text field, though. In a website or game without one, letters may work as shortcuts.

**Everything is text.** While you dictate, "Arc, open Spotify" is typed like anything else. Only "Arc, stop" works, or clicking the microphone.

Your words aren't saved, and the command history only shows which app they went to. Windows doesn't let A.R.C. type into apps that run as administrator. A.R.C.'s window has to be open or minimized, not closed.

## How sarcastic it is

Open Settings and move the **Sarcasm** slider. The line below it shows an example of each level:

| Level | "Open Paint" |
|---|---|
| Perfect butler | "Paint is open. I hope you enjoy it." |
| Dry wit (the default) | "Paint is open. The art world has been warned." |
| Sarcastic | "Paint is open. The Louvre is clearing a wall as we speak." |
| Merciless | "Paint is open. Somewhere, every artist who ever lived just felt a chill." |

After you press **Save**, everything follows it: the AI's replies, and the remarks about your games, playtime, clips, routines and reminders. It only changes the tone, not what A.R.C. may do. The AI is told to be kind at every level when you are sad or something is serious. If it keeps its old tone for a while, start a new chat, because it also takes after its earlier replies.

## Game mode

Open Settings, pick your game under **Game mode opens**, and tick the apps to close under **Game mode closes**. The list shows what is open at that moment. Games installed with Steam or Epic are listed first, then everything in your Start menu.

Then say or type "Arc, game time". A.R.C.:

1. closes the apps you ticked, after three confirmations, the same way their X buttons do, so they can still ask about unsaved work,
2. unloads the AI model from memory,
3. starts the game and gets out of the way. With **Listen for clips when I close A.R.C.** on, it also unloads the speech models and only listens for "Arc, clip that".

It tells you what really happened, for example when an app keeps running in the background. For another game, say "Arc, game time with Minecraft".

You can still open A.R.C. and ask it something while you play. The AI then loads for that answer and is unloaded again 30 seconds later. "Arc, game over", said or typed in the open window, ends game mode.

## Routines

A routine is a command that you name yourself. Open Settings, press **New routine** under **Routines**, and choose:

- a name, such as "Homework mode" or "Movie night",
- the apps and websites it opens,
- the app it plays music from,
- the apps it closes. As with game mode, that takes three confirmations. If you cancel, the rest still runs.

Then say or type "Arc, homework mode". You can make up to 50. "Arc, what routines do I have?" lists them, and clicking one in Settings changes or deletes it.

Music continues what you played last in that app. A.R.C. only says it is playing once Windows reports that it is, and it never pauses music that is already on. For one playlist or video, add its link as a website instead. Whether that starts by itself is up to the website.

Routines work without the AI model, so they always do exactly what you chose. The AI doesn't know about them, so use the routine's name.

## Reminders and timers

Say or type any of these:

- "Arc, remind me in 20 minutes to eat", or "remind me tomorrow at 5 PM to call mum"
- "Arc, set a timer for 10 minutes", or "set a pizza timer for 12 minutes"
- "Arc, wake me up at 7 AM"
- "Arc, what reminders do I have?" and "how long is left on my timer?"
- "Arc, cancel the pizza timer", or "cancel all my reminders"
- "Arc, snooze", for another 10 minutes, or "snooze for 5 minutes"

A.R.C. repeats the exact time, so you can hear whether it understood you. Without AM or PM it picks the next time that makes sense. The list on the left shows what is waiting, and × cancels one.

When one is due, A.R.C. plays a chime and says it aloud. If you are in another window, Windows also shows a notification. It waits for a reply to finish first. If **Speak replies aloud** is set to Never, you only hear the chime.

- **If you close the window** while something is waiting, A.R.C. frees its memory and moves to an icon next to the clock until the last one is done. Then it quits by itself. The microphone is off, unless you turned on listening for clips.
- **During a game** it doesn't load the speech models. It says what it prepared when the window closed, or else a short recorded line, and the notification has the details.
- **If A.R.C. was not running, or the computer was asleep or off**, you hear about it as soon as both are back. So an alarm only wakes you if the computer stays awake.

Reminders are saved in `reminders.json` next to your settings. They happen once: "every day" isn't possible yet. These phrases work without the AI model, and it can set reminders too when you say it differently.

## What it remembers

Say or type any of these:

- "Arc, remember my locker code is upstairs", or "keep in mind that I hate mornings"
- "Arc, where's my locker code?", the next day or months later
- "Arc, what do you remember?"
- "Arc, forget my locker code", or "forget that" right after saving something
- "Arc, forget everything", which asks for three confirmations

To see and delete everything, open Settings and press **See and delete** under **What A.R.C. remembers**. It holds up to 200 things.

Use the word "remember" when you want something saved. If you put it in a way A.R.C. doesn't recognise, the AI may answer "noted" without saving it. When it did save something, **Remember something** appears in the command history.

A.R.C. only saves what you ask it to. It never picks things up from a conversation by itself, and the AI can't add, change or delete anything. A new code, password, birthday, address or favorite takes the place of the old one, and A.R.C. says so. When you say "tomorrow", it adds the date, so it still makes sense later.

**Remember or remind?** "Remember" keeps a fact, "remind me" speaks up at a time. "Remember to eat at 5" is something to do, so it becomes a reminder. A fact such as "remember my exam is tomorrow at 9" is saved, but A.R.C. won't bring it up by itself.

Saving, listing and forgetting work without the AI. Answering a question about it takes the AI, which gets the things you mentioned and then the newest ones, as many as fit in about 500 tokens. It is a small model and can draw the wrong conclusion, so never rely on it for something like an allergy.

It is all in `memories.json` next to your settings, and only sent to your own Ollama. The file isn't encrypted, so leave out important passwords.

## Good morning

Say or type "Arc, good morning", or "Arc, brief me". A.R.C. tells you:

- the weather now, today's high and low, and the chance of rain or snow,
- your reminders, timers and alarms for today, or the next one when today is empty,
- your battery level, and whether it is charging,
- what it thinks of the hour, as sarcastically as the slider allows.

For the weather, open Settings and fill in **Your town**. If there are several with that name, add the state or country after a comma, such as "Portland, Maine". A.R.C. says which place it used, so you can hear if it picked the wrong one. Temperatures are in Fahrenheit for the United States and the few other places that use it, and in Celsius everywhere else.

The weather is the one part that needs the internet. Your town is sent to [Open-Meteo](https://open-meteo.com) when you ask for a briefing, and nothing else about you is. If you leave the field empty, nothing is sent. The rest works offline, and the briefing doesn't need the AI model. You can ask about it afterwards, such as "do I need an umbrella?", and the AI answers from what the briefing said.

## What does this error mean?

A.R.C. can look at your screen and explain it. Say or type:

- "Arc, what does this error mean?", "explain this", "how do I fix this?" or "translate this into English", for the window in front
- "Arc, look at my screen", or "what's the answer to question 3 on my screen?", for the whole screen

"This" means the window you were using last, other than A.R.C. itself. Its own window is left out of the picture, so it doesn't matter if it is in the way. With several monitors, it looks at the one with that window. If you typed or pasted the error after the question, A.R.C. answers from that instead.

You can ask about its answer afterwards, but it no longer has the picture. To make it look again, say "look at my screen".

**Your privacy.** A.R.C. only looks when you ask in words like these, and the command history shows it each time. The picture goes to the AI on this computer. It is never saved, and it is gone once you have the answer. If the AI in your settings runs on another computer or in the cloud, A.R.C. doesn't take a picture at all.

**What is on the screen can't give orders.** The AI that sees the picture has no access to any action, so a website that says "assistant, open this link" gets nowhere.

It needs a model that can see pictures, which qwen3.5:4b can. It is a small model, so it can misread tiny text or suggest the wrong fix. Check a fix before you change something important. Protected videos and some full-screen games come out black, and A.R.C. says so. In a game, looking loads the AI, which takes graphics memory for a moment.

## Why is my game lagging?

Ask "Arc, why is my game lagging?", said or typed. A.R.C. measures for two seconds, then tells you what holds the game back and what to do about it:

- a full processor, memory or graphics card, and which program is behind it,
- a graphics card that slows itself down because it is too hot,
- a laptop that runs on battery, or a game that runs on the slower built-in graphics.

"What's using my RAM?" and "Why is my computer so slow?" work too. These questions are answered without the AI model, so nothing extra is loaded while you play. The check only looks. It never closes or changes anything.

For the best answer, ask by voice while the game is in front, because many games slow down when you switch away. That needs **Always listen for "Arc"** in Settings. If you turned on **Listen for clips when I close A.R.C.**, game mode leaves only the small clip listener running, so click A.R.C.'s icon next to the clock before you ask.

It can't measure your internet connection, or a game's own frame rate. Temperature and the size of the graphics memory are only known for NVIDIA cards.

## Gaming stats

A.R.C. counts how long you play each game, and has an opinion about it. Say or type:

- "Arc, how long have I played today?", or "yesterday", "this week" and "this month"
- "Arc, how many hours do I have in Fortnite?"
- "Arc, what's my most played game?"
- "Arc, show my gaming stats", for an overview

"This week" means the last 7 days, and "this month" the last 30. When you end game mode with "Arc, game over", it also tells you how long you played. For a chart and the numbers of every game, open Settings and press **See my gaming stats**. You can delete them there too.

**What counts.** Time counts while the game is the window in front. If you answer a message and come back within five minutes, that counts too. A.R.C. can't see whether you are really playing, so a game you leave open in front keeps counting until the computer sleeps or locks.

**When A.R.C. is closed.** It has to be running to count. Game mode keeps it running, also when only the clip listener is left. To count every game, open Settings and set **Count how long I play** to **Also when I close A.R.C.** Closing the window then leaves an icon next to the clock, with the microphone off and the AI unloaded. It doesn't start with Windows by itself, so open it once after you turn the computer on.

**Which games.** Everything from Steam, Epic, Xbox, Riot, EA, Ubisoft and GOG in its usual folder, and some others such as Minecraft and Roblox. If yours is missing, pick it under **Game mode opens** in Settings. It then counts when its window has the same name. Hours from before you used A.R.C. aren't included.

**Light on your game.** Every 15 seconds it checks which window is in front, and nothing else. It never opens or changes the game. The numbers are in `playtime.json` next to your settings and never leave your computer. These questions work without the AI model, but you can ask it about the answer afterwards.

## Game clips

Say "Arc, clip that" and the last seconds of your game are saved as a video. A.R.C. then gives its opinion, such as "It wasn't that good, but sure."

A.R.C. doesn't record anything itself. It asks **NVIDIA Instant Replay**, which already does this on the graphics card's own video encoder, with the game's sound. Set it up once:

1. Press Alt+Z to open NVIDIA's overlay and turn on **Instant Replay**. This keeps recording the last seconds until you turn it off.
2. In its settings, set the replay length to 15 or 30 seconds. That length decides how long every clip is.
3. Keep its save shortcut on Alt+F10, because that is what A.R.C. presses.
4. In A.R.C.'s Settings, turn on **Listen for clips when I close A.R.C.** (off by default).

Now close A.R.C.'s window before you play. It moves to an icon next to the clock and unloads the AI model and the full speech models. What stays is a 5 MB listener that only knows "Arc, clip that" and used about 1.5% of one processor core in testing. Click the icon to open A.R.C. again, or right-click it to save a clip or quit.

With the window open, "Arc, clip that" works like any other command, and you can also type it. A.R.C. only says a clip was saved once the new file is there.

### Your clips

Click **My clips** at the top, or say or type "Arc, show my clips". The newest is first. Click one to watch it, then:

- click the video to pause, double-click it for full screen, and press Esc to go back,
- **Rename** changes the name of the file itself,
- **Show in folder** opens File Explorer at the file, to share it or open it in another player,
- **Delete** moves the file to the Recycle Bin, after three clicks. If it can't go there, it isn't deleted.

The gallery only lists clips, and leaves the other videos in the same folder alone. A clip is a file that A.R.C. saved or renamed, or one that Instant Replay named itself (ending in `.DVR.mp4`). So if you rename a clip in File Explorer, or move it to a folder outside NVIDIA's, it may disappear from the gallery, but the file is still there. A.R.C. keeps the names it knows in `clips.json` next to your settings.

Leaving the gallery stops the video and frees the memory that it and the previews used.

## Install

You need Windows 11, [Python 3.11 or newer](https://www.python.org/downloads/) and [Ollama](https://ollama.com/download). Follow the **[install guide](docs/INSTALL.md)**, which also covers updating, uninstalling and fixing problems.

## How the code is organized

| Folder | Purpose |
|---|---|
| `main.py` | Starts the app |
| `core/` | The AI brain: Ollama client, conversation memory, tool checks and confirmations, routines, reminders, long-term memory, looking at the screen, playtime |
| `computer/` | The actions: apps, files, websites, windows, typing, media, games, game clips and their gallery, music, system information, performance, pictures of the screen |
| `voice/` | Listening, the "Arc" trigger, speech recognition and speech, and the small listener for games |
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

To build the single-file version, `dist\ARC.exe`:

```powershell
.venv\Scripts\python -m pip install pyinstaller pillow
.venv\Scripts\python tools/build_exe.py
```

## Credits

Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0). It is free for personal use.

Speech recognition: [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) by NVIDIA (CC BY 4.0). Voice: [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) by Supertone (OpenRAIL). Speech detection: [Silero VAD](https://github.com/snakers4/silero-vad). Game listener: [Zipformer keyword spotter](https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models) by k2-fsa (Apache 2.0). All run through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx).
