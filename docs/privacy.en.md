# Privacy Notes

> 🌐 [Deutsch](privacy.md) · **English**

Blitzdiktat does not operate a hosted backend. When OpenAI is selected for processing, the device sends data directly to OpenAI.

- audio during online transcription on Windows or macOS
- transcribed or entered text in the writing workflows
- stored terms (vocabulary) and prompt context, if configured
- result texts for automatic vocabulary learning (term extraction); with purely local dictation this is skipped — nothing leaves the device there

Local transcription uses Faster Whisper on Windows and WhisperKit on macOS. **Windows** can use a compatible server for text processing and vocabulary learning. Text stays on the computer when the server runs there. If the server runs on another machine, the text is sent to that machine.

**Android** uses on-device speech recognition by default. This requires Android 12 or later, a supported recognition service and an available language pack. When online speech recognition is allowed in Settings, the Android speech service may process audio online. This setting also applies to the dictation keyboard. Text rewriting still uses OpenAI.

API usage, costs and data handling go through your own OpenAI account.

## Local data

**Windows**

- OpenAI key in the Windows Credential Manager
- settings in `%APPDATA%\Blitzdiktat\settings.json` (plaintext JSON — do not write any secrets into prompt/context fields)
- Whisper models in `%APPDATA%\Blitzdiktat\whisper_models\`
- finished WAV recordings in `%LOCALAPPDATA%\Blitzdiktat\Audioaufnahmen`, automatically removed after 14 days. Uninstalling keeps them unless deletion is explicitly confirmed.
- transcripts (`.txt`) and minutes PDFs in `%LOCALAPPDATA%\Blitzdiktat\Transkriptionen\`, automatic cleanup after 14 days
- learned vocabulary in `%APPDATA%\Blitzdiktat\vocabulary.json`

**Android**

- OpenAI key and settings in `EncryptedSharedPreferences` (AES-256, key in the Android Keystore)
- transcripts/PDFs in app-internal storage (`files/Transkriptionen/`), cleanup after 14 days
- learned vocabulary in `files/vocabulary.txt`
- the dictation keyboard writes results directly into the target app's input field — from there its rules apply

**macOS**

- OpenAI key in the Keychain
- WhisperKit models and app data in the Application Support directory, with a cleanup service

## Clipboard (Windows)

Workflow results go through the clipboard (simulated `Ctrl+V`). As long as the content sits there, other processes and clipboard managers can see or retain it.

## Sensitive content

Only dictate confidential or regulated content once you have reviewed the code, the OpenAI settings and your own legal requirements — the apps are experiments, not audited software.
