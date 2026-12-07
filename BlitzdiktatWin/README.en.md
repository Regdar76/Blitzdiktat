# Blitzdiktat for Windows

> 🌐 [Deutsch](README.md) · **English**

Windows version of [Blitzdiktat](../README.en.md) — same idea, same workflows, a native Windows experience via the system tray.

The [Windows installer](https://github.com/Regdar76/Blitzdiktat/releases/tag/win-v2.2.3) includes Whisper Small and requires no Python installation. See the [Windows 2.2.3 release notes](https://github.com/Regdar76/Blitzdiktat/releases/tag/win-v2.2.3) for fixes to dictation, data retention and minutes.

## What it does

| Workflow | Shortcut (default) | Description |
|---|---|---|
| 🎙️ **Blitzdiktat** | `Ctrl+Shift+R` | Record speech → insert text |
| ✨ **Blitzdiktat+** | `Ctrl+Shift+T` | Record → transcribe → improve |
| 🔥 **Blitzdiktat $%&!** | `Ctrl+Shift+D` | Frustration in → calm message out |
| 😊 **Blitzdiktat :)** | `Ctrl+Shift+E` | Record text → add emojis |
| 📋 **Blitzdiktat Protokoll** | `Ctrl+Shift+P` | Record or import a meeting → generate structured minutes |
| 📝 **Blitzdiktat Notiz** | `Ctrl+Shift+N` | Dictate into the notes window, edit text and draft emails |

All shortcuts are freely configurable in the settings.

### Blitzdiktat Protokoll

Records a meeting, a discussion or a site meeting and automatically turns it into structured minutes in German — no matter which language was spoken. The minutes start with a summary that even outsiders can understand immediately, and below it contain the date, topic, participants, points discussed, decisions, open tasks with owners and deadlines, as well as — if mentioned during the conversation — the next appointment (insofar as it can be inferred from the content). The result is inserted into the most recently active window and additionally saved as a `.pdf`.

Long transcripts are processed in sections. The workflow accepts audio files and text transcripts, including UTF-16 text files.

## Notes and email editing

Use the notes window to dictate or paste text. You can proofread, rewrite selected text, draft an email and export the result as TXT or PDF. The draft stays available when you reopen the notes window.

## Requirements for running from source

- Windows 11 (Windows 10 probably works too)
- Python 3.11 or newer
- For local transcription: `pip install faster-whisper`
- For text editing and minutes: an OpenAI API key or an OpenAI-compatible server such as LM Studio
- For online transcription: an OpenAI API key with access to `whisper-1`
- A microphone

## Installation

```bat
git clone https://github.com/Regdar76/Blitzdiktat.git
cd Blitzdiktat\BlitzdiktatWin
pip install -r requirements.txt
```

Recommended: use a virtual environment:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Starting

```bat
run.bat
```

Or directly:

```bat
python main.py
```

On first launch the main window opens automatically. To use OpenAI, add your key in Settings. It is stored in the Windows Credential Manager. For local text AI, see the provider settings below.

## Usage

**Shortcuts (hold mode):**
Hold the shortcut → speak → release → the text is transcribed and inserted into the most recently active window.

**Tray icon:**
- Left- or right-click → menu with all workflows and settings.
- The color shows the status: blue = ready, red = recording, yellow = processing, green = done.

**Main window:**
Click a workflow button → recording starts. Click again → recording stops and processing begins.

## Project structure

```
BlitzdiktatWin/
  main.py              Entry point
  app_state.py         Central app state
  services/
    credentials_service.py          Windows Credential Manager
    audio_recorder.py               Microphone recording (sounddevice)
    transcription_service.py        Dispatcher: local or online
    local_transcription_service.py  Offline transcription (faster-whisper)
    llm_service.py                  OpenAI or a compatible text AI server
    hotkey_service.py               Global shortcuts (pynput)
    paste_service.py                Clipboard + Ctrl+V simulation
    transcript_store.py             Stores transcripts and minutes PDFs
  features/
    workflows/         Transcription, TextImprovement, DampfAblassen, EmojiText, Protokoll, Notiz
    tray/              System tray icon (pystray)
    ui/                Main window + settings window (customtkinter)
  requirements.txt
  run.bat
```

## Local transcription

Offline transcription via `faster-whisper` is fully implemented and is the default mode. On first use the app automatically downloads the chosen model and stores it in:

```
%APPDATA%\Blitzdiktat\whisper_models\
```

Available models: tiny, base, small (default, recommended), medium, large-v3.

See [../docs/local-models.en.md](../docs/local-models.en.md) for details.

## Local AI for writing

In Settings, choose OpenAI or your own compatible server for text processing. For example, use LM Studio on the same computer at `http://localhost:1234/v1`. When transcription and text processing both run locally, dictation, writing workflows and minutes work offline without an OpenAI key. Connecting to a compatible server on another computer sends the text to that server.

## Saved transcripts and recordings

All workflow outputs are automatically saved as a `.txt` file:

```
%LOCALAPPDATA%\Blitzdiktat\Transkriptionen\
```

Minutes also get a formatted PDF with the same result identifier. Finished WAV recordings are stored under `%LOCALAPPDATA%\Blitzdiktat\Audioaufnahmen`. Recordings, transcripts and minutes PDFs are automatically cleaned up after 14 days.

## Privacy

```
Local transcription:    Your PC → faster-whisper on the device (no network)
Online transcription:   Your PC → OpenAI Audio Transcriptions API
Text rewriting:         Your PC → OpenAI or the configured compatible server
```

No backend of our own. The API key is stored in the Windows Credential Manager.
Read [../docs/privacy.en.md](../docs/privacy.en.md) before using it with sensitive content.

## License

MIT — same as the main project. See [../LICENSE](../LICENSE).
