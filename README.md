# ⚡ Blitzdiktat

[![CI](https://github.com/Regdar76/Blitzdiktat/actions/workflows/ci.yml/badge.svg)](https://github.com/Regdar76/Blitzdiktat/actions/workflows/ci.yml)

> 🌐 **Deutsch** · [English](README.en.md)

Sprache rein. Text raus. — Diktier- und Schreibassistent für **Windows, Android und macOS**.

Blitzdiktat wandelt Sprache in Text um und fügt ihn auf Wunsch direkt in die Zielanwendung ein. Auf Windows transkribiert Whisper lokal. Für Textüberarbeitung, E-Mail-Lektorat und Besprechungsprotokolle stehen OpenAI und eigene kompatible KI-Server wie LM Studio zur Wahl.

> Privates Projekt von Thorben Meier. Kein gehostetes Backend und kein eingebetteter API-Key. Windows kann für Text-KI auch einen eigenen kompatiblen Server verwenden.

![Blitzdiktat für Windows — lokales Diktat](docs/screenshots/local-mode.png)

## 📥 Download

Fertige Pakete gibt es auf der [**Releases-Seite**](https://github.com/Regdar76/Blitzdiktat/releases):

- **Windows:** [Windows-Installer 2.2.3](https://github.com/Regdar76/Blitzdiktat/releases/tag/win-v2.2.3) für Windows 10/11. Das Paket enthält Whisper Small und benötigt keine Python-Installation.
- **Android:** `Blitzdiktat-Android-<version>.apk` — signierte APK (Android 8.0+)
- **macOS:** aktuell Build aus dem Quellcode — siehe [BlitztextMac/README.md](BlitztextMac/README.md)

## Neuerungen in Windows 2.2.3

- **Lokale Text-KI:** Text verbessern, E-Mails überarbeiten und Protokolle mit LM Studio oder einem eigenen kompatiblen Server erstellen. Wenn Whisper und der KI-Server auf demselben Rechner laufen, funktioniert das ohne Internet und OpenAI-Schlüssel.
- **Notizfenster und E-Mail-Lektor:** Mit `Strg+Umschalt+N` diktieren oder vorhandenen Text einfügen. Anschließend lässt er sich korrigieren, umformulieren oder als E-Mail entwerfen und als TXT oder PDF exportieren.
- **Protokolle und Diktat:** Lange Besprechungen werden abschnittsweise verarbeitet. Der Import unterstützt UTF-16-Textdateien. Ein laufendes Diktat behält sein Zielfenster, und fertige Aufnahmen bleiben beim nächsten Diktat erhalten.

[Versionshinweise zu Windows 2.2.3](https://github.com/Regdar76/Blitzdiktat/releases/tag/win-v2.2.3)

## Die Workflows

| Workflow | Funktion | Windows | Android | macOS |
|---|---|:-:|:-:|:-:|
| 🎙️ **Blitzdiktat** | Diktat → Text (lokal, ohne API-Key) | ✅ | ✅ | ✅ |
| ✨ **Blitzdiktat+** | Diktat → Text sprachlich verbessern | ✅ | ✅ | ✅ |
| 🔥 **Blitzdiktat $%&!** | Frust rein → ruhige, sachliche Nachricht raus | ✅ | ✅ | ✅ |
| 😊 **Blitzdiktat :)** | Text → mit passenden Emojis | ✅ | ✅ | ✅ |
| 📋 **Blitzdiktat Protokoll** | Besprechung → strukturiertes Protokoll (+ PDF) | ✅ | ✅ | — |
| 📝 **Blitzdiktat Notiz** | Diktieren, Text überarbeiten und E-Mails entwerfen | ✅ | — | — |

Textüberarbeitung erfordert eine konfigurierte Text-KI. Windows unterstützt OpenAI und eigene kompatible Server, Android und macOS nutzen OpenAI.

## Die drei Apps

| App | Plattform | Technik | Besonderheiten |
|---|---|---|---|
| **[Blitzdiktat für Windows](BlitzdiktatWin/README.md)** | Windows 10/11 | Python, customtkinter, pystray | System-Tray-App, globale Hotkeys (halten zum Diktieren), fügt direkt ins zuletzt aktive Fenster ein. Lokale Transkription via `faster-whisper` (tiny–large-v3). |
| **[Blitzdiktat für Android](BlitzdiktatAndroid/README.md)** | Android 8.0+ | Kotlin, Jetpack Compose | App mit Workflow-Karten **plus eigene Diktat-Tastatur (IME)** — Mikro-Taste in jeder App. Verlauf, Protokoll-PDF, Vokabular-Lernen. On-Device-Spracherkennung. |
| **[Blitztext für macOS](BlitztextMac/README.md)** | macOS | Swift, SwiftUI | Menüleisten-App mit globalen Hotkeys. Lokale Transkription via WhisperKit, Key in der Keychain. |

## Gemeinsame Prinzipien

- **Lokales Diktat:** Windows und macOS können mit einem installierten Whisper-Modell ohne API-Key diktieren. Im aktuellen Android-Quellcode erfordert die geräteinterne Erkennung Android 12 oder neuer, einen unterstützten Dienst und ein passendes Sprachpaket. Online-Erkennung ist dort eine ausdrückliche Einstellung.
- **Datenfluss:** Die App spricht direkt mit dem gewählten Anbieter. Auf Android kann der Systemdienst Audio online verarbeiten, wenn diese Option in den Einstellungen freigegeben ist.
- **Keys sicher verwahrt:** Windows Credential Manager / Android Keystore (EncryptedSharedPreferences) / macOS Keychain.
- **Verlauf:** Windows und Android speichern Transkripte und Protokoll-PDFs lokal. Windows bewahrt auch fertige WAV-Aufnahmen auf. Diese Dateien werden nach 14 Tagen automatisch bereinigt.
- **Vokabular:** Eigennamen und Fachbegriffe lassen sich hinterlegen und werden automatisch dazugelernt, damit sie korrekt geschrieben werden (Windows + Android).

```
Lokale Transkription:   Gerät → Whisper/Geräte-Erkennung auf dem Gerät (kein Netzwerk)
Online-Transkription:   Gerät → OpenAI (Windows, macOS) oder Android-Systemdienst (nach Freigabe)
Text-Workflows:         Gerät → OpenAI oder eigener kompatibler Server (Windows)
```

Vor dem Einsatz mit sensiblen Inhalten: [docs/privacy.md](docs/privacy.md) lesen.

## Projektstruktur

```
BlitzdiktatWin/      Windows-App (Python) — Tray, Hotkeys, faster-whisper
BlitzdiktatAndroid/  Android-App (Kotlin/Compose) + Diktat-Tastatur (IME)
BlitztextMac/        macOS-App "Blitztext" (Swift) — Menüleiste, WhisperKit
docs/                Setup, Datenschutz, lokale Modelle
.github/workflows/   CI: check-windows, check-android, build-macos
```

## Entwicklung

- Setup je Plattform: siehe jeweiliges README ([Windows](BlitzdiktatWin/README.md) · [Android](BlitzdiktatAndroid/README.md) · [macOS](BlitztextMac/README.md))
- Konventionen und Build-Befehle: [CONTRIBUTING.md](CONTRIBUTING.md)
- Geplante Arbeit: [ROADMAP.md](ROADMAP.md)
- Sicherheitsnotizen: [SECURITY.md](SECURITY.md)

## Lizenz

Code unter MIT-Lizenz, siehe [LICENSE](LICENSE). Namen, Logos und Icons sind davon ausgenommen, siehe [TRADEMARKS.md](TRADEMARKS.md).

Die **BlitztextMac**-App basiert ursprünglich auf der Blitztext-App von **Blackboat** ([blackboat.com](https://www.blackboat.com/)) — Originalprojekt: [github.com/cmagnussen/blitztext-app](https://github.com/cmagnussen/blitztext-app).

> Hinweis: Dieses Repository ist öffentlich. Vor jedem Push prüfen, dass keine Secrets (API-Keys, Signing-Keys) oder sensiblen Daten enthalten sind — siehe [SECURITY.md](SECURITY.md).
