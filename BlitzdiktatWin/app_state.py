# Copyright (c) 2026 Thorben Meier. MIT License.
"""
Central app state — mirrors the role of AppState.swift.
Settings are persisted to %APPDATA%\\Blitzdiktat\\settings.json.
"""

import dataclasses
import datetime
import json
import os
import queue
import threading
import time
from dataclasses import dataclass, field, asdict
from typing import Callable, Any

from features.workflows.base_workflow import BaseWorkflow, WorkflowPhase, WorkflowState, WorkflowType
from features.workflows.transcription_workflow import TranscriptionWorkflow
from features.workflows.text_improvement_workflow import TextImprovementWorkflow
from features.workflows.dampf_ablassen_workflow import DampfAblassenWorkflow
from features.workflows.emoji_text_workflow import EmojiTextWorkflow
from features.workflows.notiz_workflow import NotizWorkflow
from features.workflows.protokoll_workflow import ProtokollWorkflow
from services.hotkey_service import HotkeyService
from services import credentials_service, paste_service, vocabulary_service
from services.audio_recorder import find_device_index
from services.transcript_store import save_transcript, save_protocol_as_pdf


# ------------------------------------------------------------------
# Settings dataclasses (JSON-serialisierbar)
# ------------------------------------------------------------------

@dataclass
class TextImprovementSettings:
    system_prompt: str = ""
    custom_terms: list[str] = field(default_factory=list)
    context: str = ""
    tone: str = "neutral"        # formal | neutral | casual
    custom_name: str = ""


@dataclass
class DampfAblassenSettings:
    system_prompt: str = ""
    custom_name: str = ""


@dataclass
class EmojiTextSettings:
    emoji_density: str = "mittel"   # wenig | mittel | viel
    custom_name: str = ""


@dataclass
class ProtokollSettings:
    system_prompt: str = ""
    custom_name: str = ""


@dataclass
class AppSettings:
    language: str = "de"
    has_seen_onboarding: bool = False
    last_seen_version: str = ""
    hotkey_transcription: str = "ctrl+shift+r"
    hotkey_text_improver: str = "ctrl+shift+t"
    hotkey_dampf_ablassen: str = "ctrl+shift+d"
    hotkey_emoji_text: str = "ctrl+shift+e"
    hotkey_protokoll: str = "ctrl+shift+p"
    hotkey_notiz: str = "ctrl+shift+n"
    appearance_mode: str = "System"         # "System" | "Light" | "Dark"
    transcription_backend: str = "local"    # "online" | "local"
    local_whisper_model: str = "small"
    # OpenAI-Modellnamen, leer = eingebauter Standard (siehe llm_service /
    # transcription_service). Nur über settings.json änderbar.
    openai_model_fast: str = ""
    openai_model_quality: str = ""
    openai_transcription_model: str = ""
    # KI für die Textverarbeitung (Blitzdiktat+, $%&!, :), Protokoll, Vokabular):
    # "openai" = OpenAI mit API Key, "custom" = eigener OpenAI-kompatibler
    # Server, z. B. LM Studio auf diesem Rechner.
    llm_provider: str = "openai"
    custom_llm_base_url: str = "http://localhost:1234/v1"
    custom_llm_model: str = ""
    # Stilles "Nachdenken" lokaler Modelle abschalten (nur über settings.json).
    custom_llm_disable_thinking: bool = True
    # Lokale KI automatisch einrichten und das zur Hardware passende Modell wählen
    # (siehe services/local_ai_setup). Eine manuelle Wahl in den Einstellungen schaltet es aus.
    local_ai_auto: bool = True
    selected_microphone: str = ""           # "" = Systemstandard
    text_improvement: TextImprovementSettings = field(default_factory=TextImprovementSettings)
    dampf_ablassen: DampfAblassenSettings = field(default_factory=DampfAblassenSettings)
    emoji_text: EmojiTextSettings = field(default_factory=EmojiTextSettings)
    protokoll: ProtokollSettings = field(default_factory=ProtokollSettings)


# ------------------------------------------------------------------
# Persistence
# ------------------------------------------------------------------

def _settings_path() -> str:
    app_data = os.environ.get("APPDATA", os.path.expanduser("~"))
    folder = os.path.join(app_data, "Blitzdiktat")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "settings.json")


# True, wenn settings.json beim Start nicht lesbar war (die App meldet das dem Nutzer).
LOAD_PROBLEM = False
# True, solange die vorhandene settings.json weder gelesen noch beiseitegelegt werden konnte
# (z. B. von einem anderen Programm gesperrt). Dann wird nichts gespeichert – sonst
# überschrieben Standardwerte die Einstellungen des Nutzers. Jeder Speicherversuch (und
# AppState.retry_blocked_settings) sieht nach, ob die Datei inzwischen wieder lesbar ist.
SAVE_BLOCKED = False
# Name, unter dem eine defekte settings.json aufgehoben wurde (für die Meldung).
BROKEN_COPY = ""
_SAVE_LOCK = threading.Lock()

# Eine gesperrte Datei ist meist nur für einen Augenblick gesperrt (Virenscanner,
# Profil-Abgleich bei der Anmeldung): ein paar Mal kurz erneut lesen, bevor aufgegeben wird.
_READ_ATTEMPTS = 5
_READ_RETRY_S = 0.4

# Ergebnis eines Speicherversuchs.
SAVE_OK = "gespeichert"
SAVE_FAILED = "nicht gespeichert"
# Die Datei war beim Start gesperrt und ist jetzt wieder lesbar: Statt sie mit den
# Standardwerten dieser Sitzung zu überschreiben, wurden die Einstellungen von der Platte
# geladen. Geschrieben wurde nichts.
SAVE_RELOADED = "neu geladen"


def _keep_broken_settings(path: str) -> None:
    """Hebt eine unlesbare settings.json auf, bevor sie mit Standardwerten überschrieben wird.
    Eine frühere .defekt bleibt liegen – sie kann die einzige Kopie der Einstellungen sein."""
    global LOAD_PROBLEM, SAVE_BLOCKED, BROKEN_COPY
    LOAD_PROBLEM = True
    target = path + ".defekt"
    if os.path.exists(target):
        target = f"{path}.defekt-{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}"
    try:
        os.replace(path, target)
        BROKEN_COPY = os.path.basename(target)
    except OSError:
        SAVE_BLOCKED = True


def _read_settings_file(path: str):
    # utf-8-sig: Windows PowerShell 5.1 und manche Editoren setzen eine Kennung (BOM) davor –
    # die Datei galt damit als defekt und alle Einstellungen wurden zurückgesetzt.
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


_HOTKEY_FIELDS = (
    "hotkey_transcription", "hotkey_text_improver", "hotkey_dampf_ablassen",
    "hotkey_emoji_text", "hotkey_protokoll", "hotkey_notiz",
)
_TEXT_FIELDS = _HOTKEY_FIELDS + (
    "language", "last_seen_version", "transcription_backend", "local_whisper_model",
    "openai_model_fast", "openai_model_quality", "openai_transcription_model",
    "llm_provider", "custom_llm_base_url", "custom_llm_model", "selected_microphone",
    "appearance_mode",
)


def _settings_from_data(data) -> AppSettings:
    """Baut die Einstellungen aus dem Inhalt der Datei. Ein Wert der falschen Art (Zahl statt
    Text, von Hand eingetragen) fällt auf den Standard zurück – früher stürzte die App damit
    beim Binden der Tastenkürzel ab."""
    if not isinstance(data, dict):
        raise ValueError("settings.json enthält kein Objekt")
    s = AppSettings()

    def text(value, default: str) -> str:
        return value if isinstance(value, str) else default

    def section(name: str) -> dict:
        value = data.get(name)
        return value if isinstance(value, dict) else {}

    for name in _TEXT_FIELDS:
        setattr(s, name, text(data.get(name), getattr(s, name)))
    s.has_seen_onboarding = bool(data.get("has_seen_onboarding", s.has_seen_onboarding))
    s.custom_llm_disable_thinking = bool(
        data.get("custom_llm_disable_thinking", s.custom_llm_disable_thinking)
    )
    s.local_ai_auto = bool(data.get("local_ai_auto", s.local_ai_auto))

    ti = section("text_improvement")
    terms = ti.get("custom_terms") or []
    s.text_improvement = TextImprovementSettings(
        system_prompt=text(ti.get("system_prompt"), ""),
        custom_terms=[str(t) for t in terms if str(t).strip()] if isinstance(terms, list) else [],
        context=text(ti.get("context"), ""),
        tone=text(ti.get("tone"), "neutral"),
        custom_name=text(ti.get("custom_name"), ""),
    )

    da = section("dampf_ablassen")
    s.dampf_ablassen = DampfAblassenSettings(
        system_prompt=text(da.get("system_prompt"), ""),
        custom_name=text(da.get("custom_name"), ""),
    )

    et = section("emoji_text")
    s.emoji_text = EmojiTextSettings(
        emoji_density=text(et.get("emoji_density"), "mittel"),
        custom_name=text(et.get("custom_name"), ""),
    )

    pr = section("protokoll")
    s.protokoll = ProtokollSettings(
        system_prompt=text(pr.get("system_prompt"), ""),
        custom_name=text(pr.get("custom_name"), ""),
    )
    return s


def _load_settings() -> AppSettings:
    global LOAD_PROBLEM, SAVE_BLOCKED
    path = _settings_path()
    if not os.path.exists(path):
        return AppSettings()
    for attempt in range(_READ_ATTEMPTS):
        try:
            return _settings_from_data(_read_settings_file(path))
        except FileNotFoundError:
            return AppSettings()             # zwischen Nachsehen und Öffnen verschwunden
        except OSError:
            # Nicht lesbar heißt nicht defekt: Die Datei kann nur gerade gesperrt sein.
            if attempt + 1 < _READ_ATTEMPTS:
                time.sleep(_READ_RETRY_S)
        except Exception:
            _keep_broken_settings(path)
            return AppSettings()
    LOAD_PROBLEM = True
    SAVE_BLOCKED = True
    return AppSettings()


def _copy_settings(target: AppSettings, source: AppSettings) -> None:
    """Übernimmt alle Werte in das vorhandene Objekt – Fenster und Hintergrund-Threads
    halten es fest, ein neues Objekt bekämen sie nicht mit."""
    for f in dataclasses.fields(AppSettings):
        setattr(target, f.name, getattr(source, f.name))


def _retry_blocked(s: AppSettings, path: str) -> str:
    """Sieht nach, ob die beim Start gesperrte settings.json wieder zugänglich ist
    (Aufruf nur unter _SAVE_LOCK). Rückgabe:

      SAVE_FAILED    weiterhin gesperrt – nichts anfassen.
      SAVE_RELOADED  wieder lesbar: Die Einstellungen von der Platte gelten ab jetzt (in ``s``
                     übernommen). Was in dieser Sitzung auf Basis der Standardwerte geändert
                     wurde, ist verworfen – sicherer, als die echten Einstellungen des Nutzers
                     mit einem Gemisch aus Standardwerten und Änderungen zu überschreiben.
      "frei"         Die Datei ist weg oder defekt und beiseitegelegt: Speichern ist wieder
                     erlaubt.
    """
    global SAVE_BLOCKED
    if not os.path.exists(path):
        SAVE_BLOCKED = False
        return "frei"
    try:
        loaded = _settings_from_data(_read_settings_file(path))
    except FileNotFoundError:
        SAVE_BLOCKED = False
        return "frei"
    except OSError:
        return SAVE_FAILED
    except Exception:
        SAVE_BLOCKED = False
        _keep_broken_settings(path)          # setzt SAVE_BLOCKED wieder, wenn es nicht geht
        return SAVE_FAILED if SAVE_BLOCKED else "frei"
    _copy_settings(s, loaded)
    SAVE_BLOCKED = False
    return SAVE_RELOADED


def _write_settings(s: AppSettings) -> str:
    """Speichert die Einstellungen. Rückgabe: SAVE_OK, SAVE_FAILED oder SAVE_RELOADED."""
    path = _settings_path()
    # Erst vollständig in eine Nebendatei schreiben, dann ersetzen: Ein Absturz mitten im
    # Schreiben oder zwei Threads zugleich hinterlassen sonst eine halbe settings.json.
    # Die Daten entstehen erst unter der Sperre – sonst könnte von zwei gleichzeitigen
    # Speichervorgängen der ältere Stand zuletzt geschrieben werden.
    with _SAVE_LOCK:
        if SAVE_BLOCKED:
            state = _retry_blocked(s, path)
            if state != "frei":
                return state
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(_settings_data(s), f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
            return SAVE_OK
        except Exception:
            return SAVE_FAILED


def _save_settings(s: AppSettings) -> bool:
    """Speichert die Einstellungen. True = sie stehen jetzt auf der Platte."""
    return _write_settings(s) == SAVE_OK


def _settings_data(s: AppSettings) -> dict:
    data = {
        "language": s.language,
        "has_seen_onboarding": s.has_seen_onboarding,
        "last_seen_version": s.last_seen_version,
        "hotkey_transcription": s.hotkey_transcription,
        "hotkey_text_improver": s.hotkey_text_improver,
        "hotkey_dampf_ablassen": s.hotkey_dampf_ablassen,
        "hotkey_emoji_text": s.hotkey_emoji_text,
        "hotkey_protokoll": s.hotkey_protokoll,
        "hotkey_notiz": s.hotkey_notiz,
        "transcription_backend": s.transcription_backend,
        "local_whisper_model": s.local_whisper_model,
        "openai_model_fast": s.openai_model_fast,
        "openai_model_quality": s.openai_model_quality,
        "openai_transcription_model": s.openai_transcription_model,
        "llm_provider": s.llm_provider,
        "custom_llm_base_url": s.custom_llm_base_url,
        "custom_llm_model": s.custom_llm_model,
        "custom_llm_disable_thinking": s.custom_llm_disable_thinking,
        "local_ai_auto": s.local_ai_auto,
        "selected_microphone": s.selected_microphone,
        "appearance_mode": s.appearance_mode,
        "text_improvement": asdict(s.text_improvement),
        "dampf_ablassen": asdict(s.dampf_ablassen),
        "emoji_text": asdict(s.emoji_text),
        "protokoll": asdict(s.protokoll),
    }
    return data


LOCAL_AI_SETUP_FILE = "lokale_ki_einrichten.json"


def _has_openai_key() -> bool:
    """Ist ein OpenAI-Schlüssel hinterlegt? (Dieselbe Frage stellt local_ai_setup.needs_local_ai.)"""
    try:
        return bool((credentials_service.load_api_key() or "").strip())
    except Exception:
        return False


def _apply_local_ai_setup(s: AppSettings) -> bool:
    """Übernimmt einmalig, was der Installer für die lokale KI eingerichtet hat.

    Der Installer legt dazu eine kleine Datei neben settings.json ab (Anbieter,
    Adresse, Modell). Sie wird beim nächsten Start übernommen und gelöscht – außer die
    Einstellungen ließen sich gerade nicht speichern: Dann bleibt sie für den nächsten Start.
    """
    path = os.path.join(os.path.dirname(_settings_path()), LOCAL_AI_SETUP_FILE)
    if not os.path.exists(path):
        return False
    keep = False
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        model = str(data.get("model", "")).strip()
        if not model:
            return False
        if s.llm_provider == "custom" and s.custom_llm_model.strip():
            # Der Nutzer hat schon einen eigenen Server mit Modell eingerichtet (z. B. vor
            # einem Update): seine Wahl bleibt, die Vorgabe des Setups wird nur verworfen.
            return False
        if _has_openai_key():
            # Wer einen OpenAI-Schlüssel hinterlegt hat, arbeitet online – ein Update stellt
            # ihn nicht ungefragt auf die lokale KI um (gleiche Regel wie die Automatik).
            return False
        if SAVE_BLOCKED:
            keep = True                      # Einstellungen gerade nicht lesbar: später
            return False
        s.llm_provider = "custom"
        s.custom_llm_base_url = str(data.get("base_url", "")).strip() or s.custom_llm_base_url
        s.custom_llm_model = model
        keep = _write_settings(s) != SAVE_OK
        return True
    except Exception:
        return False
    finally:
        if not keep:
            try:
                os.remove(path)
            except OSError:
                pass


# ------------------------------------------------------------------
# AppState
# ------------------------------------------------------------------

AppStateCallback = Callable[["AppState"], None]


def _apply_model_overrides(s: AppSettings) -> None:
    from services import llm_service, transcription_service
    llm_service.set_models(s.openai_model_fast, s.openai_model_quality)
    llm_service.configure_provider(
        s.llm_provider, s.custom_llm_base_url, s.custom_llm_model,
        s.custom_llm_disable_thinking,
    )
    transcription_service.set_transcription_model(s.openai_transcription_model)


def _lm_studio_models_on_disk() -> bool:
    """Liegt schon mindestens ein Sprachmodell im Datenordner von LM Studio?"""
    folder = os.path.join(os.path.expanduser("~"), ".lmstudio", "models")
    try:
        for _root, _dirs, files in os.walk(folder):
            if any(name.lower().endswith(".gguf") for name in files):
                return True
    except OSError:
        pass
    return False


def _local_ai_installed() -> bool:
    """LM Studio und ein Modell sind schon da – der Start muss dann nur noch den Server
    starten und das Modell laden. Rückfall für _setup_needs_download."""
    from services import local_server
    try:
        return bool(local_server.find_app()) and _lm_studio_models_on_disk()
    except Exception:
        return False


def _setup_needs_download(settings: AppSettings) -> bool:
    """Steht eine echte Ersteinrichtung an (LM Studio fehlt, ein Modell muss geladen werden)?
    Die Antwort gehört nach local_ai_setup (``download_pending``); kennt das Modul die Frage
    noch nicht, entscheidet der Blick auf die Platte hier."""
    from services import local_ai_setup
    pending = getattr(local_ai_setup, "download_pending", None)
    if callable(pending):
        try:
            return bool(pending(settings))
        except Exception:
            return True                      # im Zweifel sichtbar und gesperrt, wie bisher
    return not _local_ai_installed()


def _setup_is_installing() -> bool:
    """Lädt oder installiert der laufende Durchgang gerade wirklich etwas? Erkannt an
    local_ai_setup.is_installing() – oder daran, dass ein Fortschritt gemeldet wird."""
    from services import local_ai_setup
    installing = getattr(local_ai_setup, "is_installing", None)
    try:
        if callable(installing) and installing():
            return True
    except Exception:
        pass
    return local_ai_setup.status.progress is not None


class AppState:
    def __init__(self):
        self.settings: AppSettings = _load_settings()
        _apply_local_ai_setup(self.settings)
        _apply_model_overrides(self.settings)
        self.active_workflow: BaseWorkflow | None = None
        self.hotkey_service = HotkeyService()
        # Einmalige Nutzer-Benachrichtigung (z. B. "API Key fehlt") —
        # Abnehmer (Tray) zeigt sie an und setzt sie auf None zurück.
        self.notification: str | None = None
        # Meldungen, die nicht verloren gehen dürfen (Einstellungen nicht lesbar, Kürzel
        # ungültig): Sie warten, bis das Tray-Symbol sie abholt, und werden von einer
        # späteren Benachrichtigung nicht überschrieben.
        self._notices: list[str] = []
        # Dauerhafter Hinweis für die Statuszeile des Hauptfensters (None = keiner).
        self.status_notice: str | None = None
        # Kürzel aus den Einstellungen, die nicht gebunden wurden ("Funktion: Grund").
        self.hotkey_problems: list[str] = []
        # Ergebnis des letzten Speicherns (SAVE_OK, SAVE_FAILED, SAVE_RELOADED).
        self.last_save: str = SAVE_OK
        # True: Die lokale KI ist schon eingerichtet und startet nur (Server, Modell laden).
        # Das läuft still im Hintergrund, die App ist dabei nicht gesperrt.
        self._setup_quiet = False
        self._subscribers: list[AppStateCallback] = []
        self._target_hwnd: int = 0
        # Empfänger für diktierten Text der Notiz (das Notiz-Fenster); wird aus einem
        # Hintergrund-Thread aufgerufen.
        self.note_listener: Callable[[str], None] | None = None
        self._lock = threading.Lock()
        # Hotkey-Events (Press/Release) laufen über eine Queue durch genau
        # einen Worker-Thread. Das garantiert, dass ein Release erst nach dem
        # vollständigen Start verarbeitet wird — ein kurzer Hotkey-Tipp konnte
        # sonst die noch startende Aufnahme verfehlen und sie lief endlos.
        self._hotkey_events: queue.Queue = queue.Queue()
        threading.Thread(
            target=self._hotkey_event_worker, daemon=True,
            name="hotkey-events",
        ).start()

    # ------------------------------------------------------------------
    # Subscription
    # ------------------------------------------------------------------

    def subscribe(self, callback: AppStateCallback) -> None:
        self._subscribers.append(callback)

    def _notify(self) -> None:
        for cb in self._subscribers:
            try:
                cb(self)
            except Exception:
                pass

    def add_notice(self, message: str, status: str | None = None) -> None:
        """Meldung, die den Nutzer sicher erreichen soll: Sie wartet in einer eigenen Liste
        auf das Tray-Symbol. ``status`` erscheint zusätzlich dauerhaft in der Statuszeile."""
        with self._lock:
            self._notices.append(message)
            if status is not None:
                self.status_notice = status
        self._notify()

    def take_notices(self) -> list[str]:
        """Übergibt die wartenden Meldungen an den, der sie anzeigt (das Tray-Symbol)."""
        with self._lock:
            notices, self._notices = self._notices, []
        return notices

    # ------------------------------------------------------------------
    # Computed
    # ------------------------------------------------------------------

    @property
    def is_configured(self) -> bool:
        if self.settings.transcription_backend == "local":
            from services.local_transcription_service import AVAILABLE
            return AVAILABLE
        return credentials_service.is_configured()

    @property
    def config_error(self) -> str:
        """Liefert eine lesbare Fehlermeldung wenn is_configured False ist."""
        if self.settings.transcription_backend == "local":
            from services.local_transcription_service import _IMPORT_ERROR
            return (
                f"faster-whisper nicht verfügbar: {_IMPORT_ERROR}. "
                "Bitte 'pip install faster-whisper' ausführen."
                if _IMPORT_ERROR
                else "faster-whisper nicht installiert. Bitte 'pip install faster-whisper' ausführen."
            )
        return "API Key fehlt — Einstellungen öffnen"

    def workflow_display_name(self, wtype: WorkflowType) -> str:
        name_map = {
            WorkflowType.TEXT_IMPROVER: self.settings.text_improvement.custom_name,
            WorkflowType.DAMPF_ABLASSEN: self.settings.dampf_ablassen.custom_name,
            WorkflowType.EMOJI_TEXT: self.settings.emoji_text.custom_name,
            WorkflowType.PROTOKOLL: self.settings.protokoll.custom_name,
        }
        custom = name_map.get(wtype, "").strip()
        return custom if custom else wtype.display_name

    # ------------------------------------------------------------------
    # Workflow management
    # ------------------------------------------------------------------

    def capture_target_window(self) -> None:
        hwnd = paste_service.get_foreground_hwnd()
        with self._lock:
            self._target_hwnd = hwnd

    def _processing_blocks_start(self) -> bool:
        """Ein neuer Start würde ein Diktat zerstören, das gerade verarbeitet wird
        (früher brach jeder Tastendruck es stillschweigend ab). Abbrechen geht bewusst
        über einen Klick auf die laufende Kachel."""
        with self._lock:
            wf = self.active_workflow
        if wf and wf.state.phase == WorkflowPhase.PROCESSING:
            self.notification = "Das letzte Diktat wird noch verarbeitet – bitte kurz warten."
            self._notify()
            return True
        return False

    def setup_busy(self) -> str | None:
        """Text, solange die Einrichtung noch läuft (lokale KI, Spracherkennungs-Modell) –
        dann ist Blitzdiktat noch nicht benutzbar. None = alles bereit."""
        from services import local_ai_setup, local_transcription_service
        if local_ai_setup.is_working():
            if self._setup_quiet and _setup_is_installing():
                # Aus dem stillen Start ist doch ein Download geworden:
                # ab jetzt ist es eine Einrichtung – sichtbar und gesperrt.
                self._setup_quiet = False
            if not self._setup_quiet:
                return local_ai_setup.status.message or "Lokale KI wird eingerichtet …"
        if local_transcription_service.is_preloading() and self.settings.transcription_backend == "local":
            return "Lade das Spracherkennungs-Modell (ca. 500 MB) …"
        return None

    def local_ai_starting(self) -> str | None:
        """Text, solange die schon eingerichtete lokale KI im Hintergrund startet (Server
        starten, Modell laden). Das reine Diktat geht dabei schon; nur die Funktionen mit
        Text-KI müssen warten. None = sie startet nicht (mehr)."""
        from services import local_ai_setup
        if self._setup_quiet and local_ai_setup.is_working() and self.setup_busy() is None:
            return local_ai_setup.status.message or "Lokale KI startet …"
        return None

    def _local_ai_blocks_start(self) -> bool:
        """Funktionen mit Text-KI vor der Aufnahme abweisen, solange die lokale KI noch
        startet – sonst scheiterte die Verarbeitung erst nach dem Sprechen."""
        if not self.local_ai_starting():
            return False
        self.notification = (
            "Die lokale KI startet noch – bitte in ein paar Sekunden noch einmal versuchen. "
            "Das reine Diktat und die Notiz gehen schon."
        )
        self._notify()
        return True

    def start_workflow(self, wtype: WorkflowType) -> None:
        busy = self.setup_busy()
        if busy:
            self.notification = f"Blitzdiktat richtet sich noch ein – bitte warten. {busy}"
            self._notify()
            return
        if self._processing_blocks_start():
            return
        if not self.is_configured:
            # Nicht still zurückkehren: Hotkey ohne Konfiguration war das
            # FAQ-Symptom "Es passiert nichts". Einmalige Meldung setzen —
            # das Tray zeigt sie als Ballon-Benachrichtigung.
            self.notification = self.config_error
            self._notify()
            return

        # Alle Funktionen außer dem reinen Diktat brauchen die Text-KI. Fehlt
        # sie, vor der Aufnahme melden – sonst fiel es erst nach dem Sprechen
        # auf und das Diktat war verloren.
        if wtype not in (WorkflowType.TRANSCRIPTION, WorkflowType.NOTIZ):
            if self._local_ai_blocks_start():
                return
            from services import llm_service
            problem = llm_service.config_problem()
            if problem:
                from services import local_ai_setup
                if local_ai_setup.is_working():
                    problem = f"Die lokale KI wird noch eingerichtet – {local_ai_setup.status.message}"
                self.notification = problem
                self._notify()
                return

        self._stop_active()

        workflow: BaseWorkflow
        s = self.settings

        backend = s.transcription_backend
        local_model = s.local_whisper_model
        device = find_device_index(s.selected_microphone)

        # Nur die selbst eingetragenen Begriffe: Sie gelten als bestätigt und dürfen den
        # Text korrigieren. Das gelernte Vokabular lesen Hinweis und Korrektur selbst frisch
        # ein – ein Schnappschuss von hier gälte sonst als bestätigt, auch wenn es noch
        # ungeprüft ist oder während der Aufnahme gelöscht wurde.
        all_terms = list(s.text_improvement.custom_terms)

        if wtype == WorkflowType.TRANSCRIPTION:
            workflow = TranscriptionWorkflow(
                language=s.language,
                custom_terms=all_terms,
                backend=backend, local_model=local_model, device=device,
            )
        elif wtype == WorkflowType.TEXT_IMPROVER:
            workflow = TextImprovementWorkflow(
                settings=s.text_improvement, language=s.language,
                backend=backend, local_model=local_model, device=device,
                custom_terms=all_terms,
            )
        elif wtype == WorkflowType.DAMPF_ABLASSEN:
            workflow = DampfAblassenWorkflow(
                settings=s.dampf_ablassen, language=s.language,
                backend=backend, local_model=local_model, device=device,
                custom_terms=all_terms,
            )
        elif wtype == WorkflowType.EMOJI_TEXT:
            workflow = EmojiTextWorkflow(
                settings=s.emoji_text, language=s.language,
                backend=backend, local_model=local_model, device=device,
                custom_terms=all_terms,
            )
        elif wtype == WorkflowType.PROTOKOLL:
            workflow = ProtokollWorkflow(
                settings=s.protokoll, language=s.language,
                backend=backend, local_model=local_model, device=device,
                custom_terms=all_terms,
            )
        elif wtype == WorkflowType.NOTIZ:
            workflow = NotizWorkflow(
                language=s.language, custom_terms=all_terms,
                backend=backend, local_model=local_model, device=device,
            )
        else:
            return

        workflow.on_state_change = self._on_workflow_state
        # Workflow-Identität mitgeben: der Callback prüft damit, ob der
        # Output noch vom aktiven Workflow stammt (und nutzt dessen Typ,
        # statt active_workflow zurückzulesen).
        workflow.on_output = lambda text, wf=workflow: self._on_workflow_output(wf, text)

        with self._lock:
            self.active_workflow = workflow

        workflow.start()
        self._notify()

    def stop_workflow(self) -> None:
        with self._lock:
            wf = self.active_workflow
        if wf:
            wf.stop()

    def import_file_for_protokoll(self, path: str) -> None:
        busy = self.setup_busy()
        if busy:
            self.notification = f"Blitzdiktat richtet sich noch ein – bitte warten. {busy}"
            self._notify()
            return
        if self._processing_blocks_start():
            return
        if self._local_ai_blocks_start():
            return
        from services import llm_service
        problem = (None if self.is_configured else self.config_error) or llm_service.config_problem()
        if problem:
            self.notification = problem
            self._notify()
            return
        self._stop_active()
        s = self.settings
        # Nur die selbst eingetragenen Begriffe: Sie gelten als bestätigt und dürfen den
        # Text korrigieren. Das gelernte Vokabular lesen Hinweis und Korrektur selbst frisch
        # ein – ein Schnappschuss von hier gälte sonst als bestätigt, auch wenn es noch
        # ungeprüft ist oder während der Aufnahme gelöscht wurde.
        all_terms = list(s.text_improvement.custom_terms)
        workflow = ProtokollWorkflow(
            settings=s.protokoll,
            language=s.language,
            backend=s.transcription_backend,
            local_model=s.local_whisper_model,
            device=find_device_index(s.selected_microphone),
            custom_terms=all_terms,
        )
        workflow.on_state_change = self._on_workflow_state
        # Workflow-Identität mitgeben: der Callback prüft damit, ob der
        # Output noch vom aktiven Workflow stammt (und nutzt dessen Typ,
        # statt active_workflow zurückzulesen).
        workflow.on_output = lambda text, wf=workflow: self._on_workflow_output(wf, text)
        with self._lock:
            self.active_workflow = workflow
        workflow.import_file(path)
        self._notify()

    def reset_workflow(self) -> None:
        self._stop_active()
        with self._lock:
            self.active_workflow = None
        self._notify()

    def save_settings(self) -> bool:
        """Speichert die Einstellungen und übernimmt sie. True = sie stehen auf der Platte.

        False heißt: nicht gespeichert (``last_save`` sagt, warum). Bei SAVE_RELOADED war die
        Datei beim Start gesperrt und ist jetzt wieder lesbar – dann gelten ab sofort die
        Einstellungen von der Platte, und die gerade versuchte Änderung ist verworfen.
        """
        self.last_save = _write_settings(self.settings)
        if self.last_save == SAVE_RELOADED:
            self._settings_reloaded()
        else:
            _apply_model_overrides(self.settings)
            self._rebind_hotkeys()
        self._notify()                       # Kacheln und Tray-Menü zeigen die neuen Kürzel sofort
        return self.last_save == SAVE_OK

    def save_ai_settings(self) -> bool:
        """Speichert und übernimmt die KI-Einstellungen – ohne die Tastenkürzel neu zu binden
        (für Aufrufe aus Hintergrund-Threads)."""
        self.last_save = _write_settings(self.settings)
        if self.last_save == SAVE_RELOADED:
            self._settings_reloaded()
            self._notify()
        else:
            _apply_model_overrides(self.settings)
        return self.last_save == SAVE_OK

    def retry_blocked_settings(self) -> bool:
        """Waren die Einstellungen beim Start gesperrt, wird hier nachgesehen, ob sie
        inzwischen lesbar sind – dann gelten sie ab sofort. True = es ist nichts mehr gesperrt."""
        if not SAVE_BLOCKED:
            return True
        with _SAVE_LOCK:
            state = _retry_blocked(self.settings, _settings_path()) if SAVE_BLOCKED else "frei"
        if state == SAVE_RELOADED:
            self._settings_reloaded()
            self._notify()
        return not SAVE_BLOCKED

    def _settings_reloaded(self) -> None:
        """Die Einstellungen kamen gerade frisch von der Platte: übernehmen und melden."""
        _apply_model_overrides(self.settings)
        self._rebind_hotkeys()
        self.add_notice(
            "Die Einstellungen sind wieder lesbar und wurden geladen. Änderungen aus der Zeit "
            "davor wurden nicht gespeichert – bitte bei Bedarf wiederholen.",
            status="",
        )

    def start_local_ai_setup(self, force: bool = False) -> None:
        """Richtet die lokale KI im Hintergrund ein bzw. prüft sie (siehe local_ai_setup).

        Ist schon alles da (LM Studio installiert, ein Modell auf der Platte), ist das ein
        gewöhnlicher Start: Server starten, Modell laden. Der läuft still – ohne Fenster, ohne
        Sperre; das reine Diktat ist sofort benutzbar. Gesperrt wird nur, wenn wirklich etwas
        eingerichtet wird (LM Studio fehlt, ein Modell muss geladen werden) oder der Nutzer
        die Einrichtung selbst angestoßen hat (force).
        """
        from services import local_ai_setup
        if not getattr(AppState, "_setup_listener_added", False):
            local_ai_setup.subscribe(lambda status: self._notify())
            AppState._setup_listener_added = True

        def notify(message: str) -> None:
            self.notification = message
            self._notify()

        if (local_ai_setup.needs_local_ai(self.settings) or force) and not local_ai_setup.is_running():
            self._setup_quiet = not force and not _setup_needs_download(self.settings)
            if not self._setup_quiet:
                local_ai_setup.mark_starting()         # ab jetzt gesperrt, bis alles fertig ist

        def worker() -> None:
            try:
                local_ai_setup.run(self.settings, self.save_ai_settings, notify, force)
            except Exception as e:                     # nie dauerhaft gesperrt bleiben
                local_ai_setup._set(local_ai_setup.FAILED, f"Unerwarteter Fehler: {str(e)[:120]}")

        threading.Thread(target=worker, daemon=True, name="local-ai-setup").start()

    def heal_local_model(self, names: list[str] | None = None) -> bool:
        """Korrigiert einen Modellnamen, den der eigene Server so nicht mehr kennt.

        LM Studio benennt Modelle um, wenn sie über seinen Katalog geladen werden
        (z. B. "gemma-4-e2b-it" → "google/gemma-4-e2b"); das gespeicherte Modell
        liefe dann ins Leere. True = Einstellung wurde angepasst.
        """
        s = self.settings
        if s.llm_provider != "custom" or not s.custom_llm_model:
            return False
        from services import credentials_service, llm_service, model_catalog
        if names is None:
            try:
                names = llm_service.list_models(
                    s.custom_llm_base_url, credentials_service.load_custom_api_key() or "", timeout=5,
                )
            except Exception:
                return False
        fixed = model_catalog.resolve_model(s.custom_llm_model, names)
        if not fixed:
            return False
        s.custom_llm_model = fixed
        self.save_ai_settings()
        return True

    # ------------------------------------------------------------------
    # Hotkey wiring
    # ------------------------------------------------------------------

    def bind_hotkeys(self) -> None:
        self._rebind_hotkeys()
        self.hotkey_service.start()

    def _rebind_hotkeys(self) -> None:
        self.hotkey_service.unregister_all()
        s = self.settings
        problems: list[str] = []

        def _bind(combo: str, wtype: WorkflowType) -> None:
            if not combo:
                return
            # Nur brauchbare Kürzel binden: "+" (aus einer älteren Version) passte auf jeden
            # Tastendruck, eine Zahl statt Text ließ die App beim Start abstürzen.
            reason = HotkeyService.problem(combo)
            if reason:
                problems.append(f"{wtype.display_name}: {reason}")
                return
            self.hotkey_service.register(
                combo,
                on_press=lambda: self._hotkey_press(wtype),
                on_release=lambda: self._hotkey_release(wtype),
            )

        # Bei gleichem Kürzel gilt die zuletzt gebundene Funktion. Die Notiz kam mit 2.2.0
        # dazu und steht deshalb vorn: Wer ihr Kürzel schon anders belegt hatte, behält seins.
        _bind(s.hotkey_notiz, WorkflowType.NOTIZ)
        _bind(s.hotkey_transcription, WorkflowType.TRANSCRIPTION)
        _bind(s.hotkey_text_improver, WorkflowType.TEXT_IMPROVER)
        _bind(s.hotkey_dampf_ablassen, WorkflowType.DAMPF_ABLASSEN)
        _bind(s.hotkey_emoji_text, WorkflowType.EMOJI_TEXT)
        _bind(s.hotkey_protokoll, WorkflowType.PROTOKOLL)
        self.hotkey_problems = problems

    def _hotkey_press(self, wtype: WorkflowType) -> None:
        # Zielfenster sofort erfassen (schneller Win32-Call), damit der
        # Fokus-Zustand zum Zeitpunkt des Tastendrucks gilt — die eigentliche
        # Arbeit übernimmt der serielle Worker.
        hwnd = paste_service.get_foreground_hwnd()
        self._hotkey_events.put(("press", wtype, hwnd))

    def _hotkey_release(self, wtype: WorkflowType) -> None:
        self._hotkey_events.put(("release", wtype, 0))

    def _hotkey_event_worker(self) -> None:
        while True:
            action, wtype, hwnd = self._hotkey_events.get()
            try:
                if action == "press":
                    with self._lock:
                        self._target_hwnd = hwnd
                    self.start_workflow(wtype)
                else:
                    with self._lock:
                        wf = self.active_workflow
                    if wf and wf.workflow_type == wtype and wf.is_recording:
                        wf.stop()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Workflow callbacks
    # ------------------------------------------------------------------

    def _on_workflow_state(self, state: WorkflowState) -> None:
        self._notify()

    def _on_workflow_output(self, wf: BaseWorkflow, text: str) -> None:
        with self._lock:
            hwnd = self._target_hwnd
            if wf is not self.active_workflow:
                # Output eines bereits ersetzten/abgebrochenen Workflows —
                # nicht einfügen, nicht speichern.
                return
        workflow_name = wf.workflow_type.display_name
        wf_type = wf.workflow_type

        if wf_type == WorkflowType.NOTIZ:
            # Die Notiz geht ins Notiz-Fenster, nicht ins Zielfenster.
            listener = self.note_listener
            if listener:
                listener(text)
            threading.Thread(target=save_transcript, args=(text, workflow_name), daemon=True).start()
            self._notify()
            return

        threading.Thread(
            target=paste_service.paste_to_window,
            args=(hwnd, text),
            daemon=True,
        ).start()
        threading.Thread(
            target=save_transcript,
            args=(text, workflow_name),
            daemon=True,
        ).start()
        if wf_type == WorkflowType.PROTOKOLL:
            threading.Thread(
                target=save_protocol_as_pdf,
                args=(text,),
                daemon=True,
            ).start()
        # Vokabular-Extraktion nutzt die Text-KI (OpenAI oder eigener Server).
        # Beim reinen Blitzdiktat mit lokalem Backend darf nichts das Gerät
        # verlassen — dort überspringen.
        is_fully_local = (
            wf_type == WorkflowType.TRANSCRIPTION
            and self.settings.transcription_backend == "local"
        )
        from services import llm_service
        if llm_service.is_available() and not is_fully_local:
            threading.Thread(
                target=self._extract_vocabulary_bg,
                args=(text,),
                daemon=True,
            ).start()
        self._notify()

    def _extract_vocabulary_bg(self, text: str) -> None:
        import asyncio
        from services import llm_service
        try:
            loop = asyncio.new_event_loop()
            terms = loop.run_until_complete(llm_service.extract_terms(text))
            loop.close()
            if terms:
                vocabulary_service.add_terms(
                    terms, known_terms=list(self.settings.text_improvement.custom_terms),
                )
        except Exception:
            pass

    def _stop_active(self) -> None:
        with self._lock:
            wf = self.active_workflow
            self.active_workflow = None
        if wf:
            # Erst abkoppeln (kein Output/State mehr), dann zurücksetzen —
            # ein evtl. noch laufender Verarbeitungs-Thread läuft ins Leere.
            wf.cancel()
            wf.reset()
