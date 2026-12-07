# ⚡ Blitzdiktat

[![CI](https://github.com/Regdar76/Blitzdiktat/actions/workflows/ci.yml/badge.svg)](https://github.com/Regdar76/Blitzdiktat/actions/workflows/ci.yml)

> 🌐 [Deutsch](README.md) · **English**

Speech in. Text out. — Dictation and writing assistant for **Windows, Android and macOS**.

Blitzdiktat turns speech into text and can insert it directly into the target app. On Windows, Whisper transcribes on the device. Text editing, email proofreading and meeting minutes can use OpenAI or a compatible server such as LM Studio.

> Private project by Thorben Meier. No hosted backend or embedded API key. On Windows, writing workflows also support a compatible server of your choice.

![Blitzdiktat for Windows — local dictation](docs/screenshots/local-mode.png)

## 📥 Download

Ready-made packages are available on the [**Releases page**](https://github.com/Regdar76/Blitzdiktat/releases):

- **Windows:** [Windows installer 2.2.3](https://github.com/Regdar76/Blitzdiktat/releases/tag/win-v2.2.3) for Windows 10/11. It includes Whisper Small and requires no Python installation.
- **Android:** `Blitzdiktat-Android-<version>.apk` — signed APK (Android 8.0+)
- **macOS:** currently built from source — see [BlitztextMac/README.md](BlitztextMac/README.en.md)

## What's new in Windows 2.2.3

- **Local AI for writing:** Refine text, edit emails and create minutes with LM Studio or a compatible server of your choice. When Whisper and the AI server both run on the same PC, these workflows work offline without an OpenAI key.
- **Notes window and email editor:** Press `Ctrl+Shift+N` to dictate or paste text. Proofread it, rewrite it or draft an email, then export the result as TXT or PDF.
- **Minutes and dictation:** Long meetings are processed in sections. Text imports support UTF-16. Dictation keeps its original target window, and finished recordings survive the next dictation.

[Windows 2.2.3 release notes](https://github.com/Regdar76/Blitzdiktat/releases/tag/win-v2.2.3)

## The Workflows

| Workflow | Function | Windows | Android | macOS |
|---|---|:-:|:-:|:-:|
| 🎙️ **Blitzdiktat** | Dictation → text (local, no API key) | ✅ | ✅ | ✅ |
| ✨ **Blitzdiktat+** | Dictation → linguistically refined text | ✅ | ✅ | ✅ |
| 🔥 **Blitzdiktat $%&!** | Frustration in → calm, factual message out | ✅ | ✅ | ✅ |
| 😊 **Blitzdiktat :)** | Text → with fitting emojis | ✅ | ✅ | ✅ |
| 📋 **Blitzdiktat Protokoll** | Meeting → structured minutes (+ PDF) | ✅ | ✅ | — |
| 📝 **Blitzdiktat Notiz** | Dictate, edit text and draft emails | ✅ | — | — |

Text rewriting requires a configured provider. Windows supports OpenAI and compatible servers. Android and macOS use OpenAI.

## The Three Apps

| App | Platform | Technology | Highlights |
|---|---|---|---|
| **[Blitzdiktat for Windows](BlitzdiktatWin/README.en.md)** | Windows 10/11 | Python, customtkinter, pystray | System tray app, global hotkeys (hold to dictate), inserts directly into the most recently active window. Local transcription via `faster-whisper` (tiny–large-v3). |
| **[Blitzdiktat for Android](BlitzdiktatAndroid/README.en.md)** | Android 8.0+ | Kotlin, Jetpack Compose | App with workflow cards **plus its own dictation keyboard (IME)** — a mic key in every app. History, minutes PDF, vocabulary learning. On-device speech recognition. |
| **[Blitztext for macOS](BlitztextMac/README.en.md)** | macOS | Swift, SwiftUI | Menu bar app with global hotkeys. Local transcription via WhisperKit, key stored in the Keychain. |

## Shared Principles

- **Local dictation:** Windows and macOS can dictate with an installed Whisper model without an API key. In the current Android source, on-device recognition requires Android 12 or later, a supported service and the appropriate language pack. Online recognition requires an explicit setting.
- **Data flow:** The app connects directly to the selected provider. On Android, the system speech service may process audio online if the option is enabled in Settings.
- **Keys kept securely:** Windows Credential Manager / Android Keystore (EncryptedSharedPreferences) / macOS Keychain.
- **History:** Windows and Android save transcripts and minutes PDFs locally. Windows also keeps completed WAV recordings. These files are automatically cleaned up after 14 days.
- **Vocabulary:** Proper names and technical terms can be stored and are learned automatically so they're spelled correctly (Windows + Android).

```
Local transcription:    Device → Whisper/device recognition on the device (no network)
Online transcription:   Device → OpenAI (Windows, macOS) or the Android system speech service (opt-in)
Text workflows:         Device → OpenAI or a compatible server of your choice (Windows)
```

Before using with sensitive content: read [docs/privacy.md](docs/privacy.en.md).

## Project Structure

```
BlitzdiktatWin/      Windows app (Python) — tray, hotkeys, faster-whisper
BlitzdiktatAndroid/  Android app (Kotlin/Compose) + dictation keyboard (IME)
BlitztextMac/        macOS app "Blitztext" (Swift) — menu bar, WhisperKit
docs/                Setup, privacy, local models
.github/workflows/   CI: check-windows, check-android, build-macos
```

## Development

- Setup per platform: see the respective README ([Windows](BlitzdiktatWin/README.en.md) · [Android](BlitzdiktatAndroid/README.en.md) · [macOS](BlitztextMac/README.en.md))
- Conventions and build commands: [CONTRIBUTING.md](CONTRIBUTING.en.md)
- Planned work: [ROADMAP.md](ROADMAP.en.md)
- Security notes: [SECURITY.md](SECURITY.en.md)

## License

Code under the MIT license, see [LICENSE](LICENSE). Names, logos and icons are excluded from it, see [TRADEMARKS.md](TRADEMARKS.en.md).

The **BlitztextMac** app is originally based on the Blitztext app by **Blackboat** ([blackboat.com](https://www.blackboat.com/)) — original project: [github.com/cmagnussen/blitztext-app](https://github.com/cmagnussen/blitztext-app).

> Note: This repository is public. Before every push, verify that no secrets (API keys, signing keys) or sensitive data are included — see [SECURITY.md](SECURITY.en.md).
