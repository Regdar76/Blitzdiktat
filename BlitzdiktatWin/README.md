# Blitzdiktat für Windows

> 🌐 **Deutsch** · [English](README.en.md)

Windows-Version von [Blitzdiktat](../README.md) — gleiche Idee, gleiche Workflows, native Windows-Erfahrung über das System-Tray.

## Was es macht

| Workflow | Tastenkürzel (Standard) | Beschreibung |
|---|---|---|
| 🎙️ **Blitzdiktat** | `Ctrl+Shift+R` | Sprache aufnehmen → Text einfügen |
| ✨ **Blitzdiktat+** | `Ctrl+Shift+T` | Aufnehmen → transkribieren → verbessern |
| 🔥 **Blitzdiktat $%&!** | `Ctrl+Shift+D` | Frust rein → ruhige Nachricht raus |
| 😊 **Blitzdiktat :)** | `Ctrl+Shift+E` | Text aufnehmen → Emojis hinzufügen |
| 📋 **Blitzdiktat Protokoll** | `Ctrl+Shift+P` | Besprechung aufnehmen → strukturiertes Protokoll erzeugen |

Alle Tastenkürzel sind in den Einstellungen frei konfigurierbar.

### Blitzdiktat Protokoll

Nimmt eine Besprechung, ein Meeting oder eine Baubesprechung auf und erstellt daraus automatisch ein strukturiertes Protokoll auf Deutsch — egal in welcher Sprache gesprochen wurde. Das Protokoll beginnt mit einer Zusammenfassung, die auch Außenstehende sofort verstehen, und enthält darunter Datum, Thema, Teilnehmer, besprochene Punkte, Entscheidungen, offene Aufgaben mit Verantwortlichen und Deadlines sowie — falls im Gespräch genannt — den nächsten Termin (soweit aus dem Inhalt erkennbar). Das Ergebnis wird in das zuletzt aktive Fenster eingefügt und zusätzlich als `.pdf` gespeichert.

## Voraussetzungen

- Windows 11 (Windows 10 funktioniert wahrscheinlich auch)
- Python 3.11 oder neuer
- Für lokale Transkription: `pip install faster-whisper`
- Für Textverbesserung, Dampf ablassen, Emojis und Protokoll: OpenAI API Key mit Zugriff auf `gpt-4o-mini` und `gpt-4o` — oder eine lokale KI (siehe „Lokale KI für die Textverarbeitung")
- Für Online-Transkription: OpenAI API Key mit Zugriff auf `whisper-1`
- Mikrofon

## Installation

```bat
git clone https://github.com/Regdar76/Blitzdiktat.git
cd Blitzdiktat\BlitzdiktatWin
pip install -r requirements.txt
```

Empfohlen: virtuelle Umgebung verwenden:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Starten

```bat
run.bat
```

Oder direkt:

```bat
python main.py
```

Beim ersten Start öffnet sich das Hauptfenster automatisch. Dort oder über „Einstellungen" den OpenAI API Key eintragen — er wird sicher im Windows Credential Manager gespeichert.

## Bedienung

**Tastenkürzel (Haltenmodus):**
Tastenkürzel gedrückt halten → sprechen → loslassen → Text wird transkribiert und in das zuletzt aktive Fenster eingefügt.

**Tray-Icon:**
- Links- oder Rechtsklick → Menü mit allen Workflows und Einstellungen.
- Farbe zeigt Status: blau = bereit, rot = Aufnahme, gelb = Verarbeitung, grün = fertig.

**Hauptfenster:**
Workflow-Schaltfläche klicken → Aufnahme startet. Nochmals klicken → Aufnahme stoppt und Verarbeitung beginnt.

**Blitzdiktat Notiz (Strg+Umschalt+N):**
Der Text erscheint nicht im Zielfenster, sondern in einem kleinen Notiz-Fenster. Dort lässt sich weiter diktieren (hängt an), jeder beliebige Text einfügen (Strg+V oder „Einfügen"), mit „Verbessern", „Beruhigen" und „Emojis" überarbeiten (bei Markierung nur der markierte Teil, sonst der ganze Text) und mit ↶ zurücknehmen. „Kopieren" legt den Text in die Zwischenablage, „Exportieren" speichert ihn als Textdatei oder PDF. Der Entwurf bleibt bis zum nächsten Öffnen erhalten. Das Fenster öffnet sich auch über den Pfeil an der Kachel im Hauptfenster.

**Vokabular (Einstellungen → Gelerntes Vokabular):**
Namen und Fachbegriffe in der richtigen Schreibweise, ein Begriff pro Zeile. Sie wirken doppelt: als Hinweis an die Spracherkennung und als Korrektur nach dem Diktat. Steht „Thorben" in der Liste, wird ein erkanntes „Torben" ersetzt. Den Text korrigieren nur Begriffe, die mit „Speichern" bestätigt wurden: Was Blitzdiktat nach einem Diktat selbst dazulernt (auch falsch Erkanntes), ist bis dahin nur Hinweis für die Spracherkennung. Angeglichen werden nur großgeschriebene Wörter ab fünf Buchstaben, die sich durch th/t, ph/f, y/i oder C/K am Wortanfang (vor a, o, u, l, r) unterscheiden – gröbere Regeln würden normale Wörter verfälschen. Für alles andere eine eigene Ersetzung eintragen: `falsch -> richtig`. Wer eine falsche Schreibweise aus der Liste löscht, während die richtige stehen bleibt, bekommt automatisch eine solche Ersetzung; die App lernt die falsche Form dann nicht wieder dazu.

**Windows-Start (Einstellungen → Windows-Start):**
Blitzdiktat startet nach der Installation mit Windows, damit die Tastenkürzel sofort funktionieren. Der Schalter stellt das ab oder wieder an; ein Update ändert die Wahl nicht. Es läuft immer nur eine Instanz – ein zweiter Start zeigt das Fenster der laufenden.

## Projektstruktur

```
BlitzdiktatWin/
  main.py              Einstiegspunkt
  app_state.py         Zentraler App-State
  services/
    credentials_service.py          Windows Credential Manager
    audio_recorder.py               Mikrofonaufnahme (sounddevice)
    transcription_service.py        Dispatcher: lokal oder online
    local_transcription_service.py  Offline-Transkription (faster-whisper)
    llm_service.py                  OpenAI Chat Completions
    hotkey_service.py               Globale Tastenkürzel (pynput)
    paste_service.py                Zwischenablage + Ctrl+V Simulation
    transcript_store.py             Speichert Transkripte und Protokoll-PDFs
  features/
    workflows/         Transcription, TextImprovement, DampfAblassen, EmojiText, Protokoll
    tray/              System-Tray-Icon (pystray)
    ui/                Hauptfenster + Einstellungsfenster (customtkinter)
  requirements.txt
  run.bat
```

## Lokale Transkription

Offline-Transkription via `faster-whisper` ist vollständig implementiert und ist der Standard-Modus. Beim ersten Einsatz lädt die App das gewählte Modell automatisch herunter und speichert es in:

```
%APPDATA%\Blitzdiktat\whisper_models\
```

Verfügbare Modelle: tiny, base, small (Standard, empfohlen), medium, large-v3.

Siehe [../docs/local-models.md](../docs/local-models.md) für Details.

## Lokale KI für die Textverarbeitung

Seit 2.2.0 lässt sich in den Einstellungen unter „KI für die Textverarbeitung" zwischen **Online (OpenAI)** und **Eigener Server** umschalten. „Eigener Server" ist jeder OpenAI-kompatible Server, z. B. [LM Studio](https://lmstudio.ai) auf demselben Rechner (`http://localhost:1234/v1`). Dann laufen Blitzdiktat+, $%&!, :) und Protokoll ohne Internet und ohne API Key.

Das Setup richtet das gleich mit ein. Es zeigt eine einzige Seite („Bereit zur Installation"), auf der steht, was heruntergeladen wird und welche Bedingungen dafür gelten (LM Studio: lmstudio.ai/terms, Gemma: Apache 2.0); nach dem Klick auf „Installieren" läuft alles ohne weitere Fragen. Sind weniger als 13 GB frei, lässt das Setup die lokale KI weg. Das Setup

- lädt LM Studio von der Adresse des Herstellers und installiert es, falls es noch fehlt,
- lädt das Modell Gemma 4 E2B (3,4 GB, Apache 2.0) von Hugging Face in den Modellordner von LM Studio,
- stellt Blitzdiktat auf „Eigener Server" mit diesem Modell.

Beides wird beim Installieren heruntergeladen (zusammen ca. 4,1 GB) und per SHA-256 geprüft; im Setup selbst ist es nicht enthalten. Scheitert ein Download, wird Blitzdiktat trotzdem installiert, und die App holt die Einrichtung beim Start nach. Den Server von LM Studio startet Blitzdiktat bei Bedarf selbst – aber nur auf dessen üblichem Port 1234; auf anderen Ports dieses Rechners (z. B. Ollama) greift Blitzdiktat nicht ein.

**Automatische Einrichtung:** Beim Start prüft Blitzdiktat selbst, ob die lokale KI bereit ist, und holt nach, was fehlt – ohne Zutun des Anwenders: Fehlt LM Studio, lädt es die feste Version (Prüfsumme geprüft) und installiert sie still. Dann wird der Server gestartet. Ist das eingestellte Modell vorhanden, bleibt es dabei; sonst nimmt Blitzdiktat das beste schon installierte Modell, das auf dem Rechner läuft, und lädt nur dann etwas herunter, wenn noch gar keines da ist (Gemma 4 E2B). Ein größeres Modell holt die Automatik nie von sich aus – das geht auf Wunsch unter „Erweitert“. Solange die Einrichtung läuft (auch das Laden des Spracherkennungs-Modells), ist Blitzdiktat gesperrt: Das Hauptfenster zeigt eine Ladeansicht mit Fortschrittsbalken, Tastenkürzel, Kacheln und die KI-Einstellungen sind gesperrt, und erst danach ist alles bedienbar. Scheitert die Einrichtung (z. B. ohne Internet), wird die Sperre aufgehoben und der Fehler angezeigt. Eine manuelle Wahl unter „Erweitert" schaltet die Automatik aus; „Automatisch einrichten" schaltet sie wieder ein. Ohne Zutun ändert die Automatik nichts, wenn die Textverarbeitung online über OpenAI läuft (Schlüssel hinterlegt) oder die Adresse nicht auf LM Studio auf diesem Rechner zeigt (anderer Rechner, oder ein anderes Programm wie Ollama auf einem anderen Port). Ist LM Studio schon installiert – auch als Ausgabe „Bionic“ –, wird es nicht noch einmal installiert.

**Deinstallation:** Hat Blitzdiktat LM Studio mit installiert, fragt die Deinstallation, ob es samt Sprachmodellen ebenfalls entfernt werden soll (Vorgabe: nein). Ohne Rückfrage wird nichts davon gelöscht.

**Hardware-Test und Modellwahl (unter „Erweitert"):** In den Einstellungen unter „KI für die Textverarbeitung" liest „Hardware prüfen und Modell empfehlen" Arbeitsspeicher, Prozessor und Grafikkarte aus und empfiehlt das beste Modell, das darauf noch flott läuft (Gemma 4 E2B, Gemma 4 E4B oder Qwen 3.5 9B). Fehlende Modelle lädt Blitzdiktat nach Rückfrage selbst herunter („Herunterladen und verwenden"). „Tempo messen" lässt jedes installierte Modell ein Beispiel-Diktat bearbeiten und wählt nach den echten Zeiten das beste vor.

**Selbststart:** Läuft LM Studio nicht, startet Blitzdiktat den Server selbst: zuerst über `lms`, hilft das nicht, öffnet es LM Studio im Hintergrund und startet den Server dann erneut. Das gewählte Modell wird mit 8192 Tokens Kontextlänge geladen. Gelingt der Start nicht, nennt die Fehlermeldung den Grund.

Lokale Modelle sind langsamer und machen mehr Fehler als OpenAI: auf dem Prozessor etwa 10–25 Sekunden je Diktat, ein Protokoll auch Minuten. Lokal erstellte Protokolle tragen deshalb einen Prüfhinweis.

## Gespeicherte Transkripte

Alle Workflow-Ausgaben werden automatisch als `.txt`-Datei gespeichert:

```
%LOCALAPPDATA%\Blitzdiktat\Transkriptionen\
```

Protokoll-Ausgaben werden zusätzlich als formatiertes `.pdf` im selben Ordner gespeichert. Dateien, die älter als 14 Tage sind, werden automatisch bereinigt.

## Datenschutz

```
Lokale Transkription:   Dein PC → faster-whisper auf dem Gerät (kein Netzwerk)
Online-Transkription:   Dein PC → OpenAI Audio Transcriptions API
Text-Rewriting:         Dein PC → OpenAI Chat Completions API
Text-Rewriting lokal:   Dein PC → eigener Server, z. B. LM Studio auf dem Gerät (kein Netzwerk)
```

Kein eigenes Backend. Der API Key liegt im Windows Credential Manager.
Lies [../docs/privacy.md](../docs/privacy.md) vor dem Einsatz mit sensiblen Inhalten.

## Lizenz

MIT — gleich wie das Hauptprojekt. Siehe [../LICENSE](../LICENSE).
