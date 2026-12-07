# Datenschutz-Notizen

> 🌐 **Deutsch** · [English](privacy.en.md)

Blitzdiktat betreibt kein Backend. Wenn OpenAI für die Verarbeitung gewählt ist, sendet das Gerät Daten direkt an OpenAI.

- Audio bei der Online-Transkription unter Windows oder macOS
- transkribierten oder eingegebenen Text bei den Schreib-Workflows
- hinterlegte Begriffe (Vokabular) und Prompt-Kontext, falls konfiguriert
- Ergebnis-Texte für das automatische Vokabular-Lernen (Begriffs-Extraktion); beim rein lokalen Diktat wird das übersprungen — dort verlässt nichts das Gerät

Die lokale Transkription verwendet unter Windows Faster Whisper und unter macOS WhisperKit. **Windows** kann für die Textverarbeitung und das Vokabularlernen statt OpenAI einen eigenen kompatiblen Server verwenden. Läuft dieser Server auf demselben Rechner, bleibt der Text dort. Bei einem Server auf einem anderen Rechner wird der Text dorthin übertragen.

**Android** verwendet standardmäßig die geräteinterne Spracherkennung. Sie setzt Android 12 oder neuer, einen unterstützten Erkennungsdienst und ein verfügbares Sprachpaket voraus. Wenn „Online-Spracherkennung erlauben“ aktiviert ist, kann der Android-Sprachdienst das Audio online verarbeiten. Diese Einstellung gilt auch für die Diktat-Tastatur. Die Textüberarbeitung verwendet weiterhin OpenAI.

API-Nutzung, Kosten und Datenhandling laufen über das eigene OpenAI-Konto.

## Lokale Daten

**Windows**

- OpenAI-Key im Windows Credential Manager
- Einstellungen in `%APPDATA%\Blitzdiktat\settings.json` (Klartext-JSON — keine Geheimnisse in Prompts/Kontext-Felder schreiben)
- Whisper-Modelle in `%APPDATA%\Blitzdiktat\whisper_models\`
- fertige WAV-Aufnahmen in `%LOCALAPPDATA%\Blitzdiktat\Audioaufnahmen`, automatische Bereinigung nach 14 Tagen; beim Deinstallieren bleiben sie ohne ausdrückliche Löschbestätigung erhalten
- Transkripte (`.txt`) und Protokoll-PDFs in `%LOCALAPPDATA%\Blitzdiktat\Transkriptionen\`, automatische Bereinigung nach 14 Tagen
- Gelerntes Vokabular in `%APPDATA%\Blitzdiktat\vocabulary.json`

**Android**

- OpenAI-Key und Einstellungen in `EncryptedSharedPreferences` (AES-256, Schlüssel im Android Keystore)
- Transkripte/PDFs im app-internen Speicher (`files/Transkriptionen/`), Bereinigung nach 14 Tagen
- Gelerntes Vokabular in `files/vocabulary.txt`
- Die Diktat-Tastatur schreibt Ergebnisse direkt ins Eingabefeld der Ziel-App — ab dort gelten deren Regeln

**macOS**

- OpenAI-Key in der Keychain
- WhisperKit-Modelle und App-Daten im Application-Support-Verzeichnis, mit Aufräum-Service

## Zwischenablage (Windows)

Workflow-Ergebnisse laufen über die Zwischenablage (simuliertes `Ctrl+V`). Solange der Inhalt dort liegt, können andere Prozesse und Clipboard-Manager ihn sehen oder aufbewahren.

## Sensible Inhalte

Vertrauliche oder regulierte Inhalte nur diktieren, wenn Code, OpenAI-Einstellungen und die eigenen rechtlichen Anforderungen geprüft sind — die Apps sind Experimente, keine auditierte Software.
