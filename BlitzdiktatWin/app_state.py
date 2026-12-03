# Copyright (c) 2026 Thorben Meier. MIT License.
"""
Central app state — mirrors the role of AppState.swift.
Settings are persisted to %APPDATA%\\Blitzdiktat\\settings.json.
"""

import json
import os
import queue
import threading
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
# True, wenn die vorhandene settings.json weder gelesen noch beiseitegelegt werden konnte
# (z. B. von einem anderen Programm gesperrt). Dann wird in dieser Sitzung nichts
# gespeichert – sonst überschrieben Standardwerte die Einstellungen des Nutzers.
SAVE_BLOCKED = False
_SAVE_LOCK = threading.Lock()


def _keep_broken_settings(path: str) -> None:
    """Hebt eine unlesbare settings.json auf, bevor sie mit Standardwerten überschrieben wird."""
    global LOAD_PROBLEM, SAVE_BLOCKED
    LOAD_PROBLEM = True
    try:
        os.replace(path, path + ".defekt")
    except OSError:
        SAVE_BLOCKED = True


def _load_settings() -> AppSettings:
    global LOAD_PROBLEM, SAVE_BLOCKED
    path = _settings_path()
    if not os.path.exists(path):
        return AppSettings()
    try:
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except OSError:
            # Nicht lesbar heißt nicht defekt: Die Datei kann nur gerade gesperrt sein.
            LOAD_PROBLEM = True
            SAVE_BLOCKED = True
            return AppSettings()
        if not isinstance(data, dict):
            raise ValueError("settings.json enthält kein Objekt")
        s = AppSettings()
        s.language = data.get("language", s.language)
        s.has_seen_onboarding = data.get("has_seen_onboarding", s.has_seen_onboarding)
        s.last_seen_version = data.get("last_seen_version", s.last_seen_version)
        s.hotkey_transcription = data.get("hotkey_transcription", s.hotkey_transcription)
        s.hotkey_text_improver = data.get("hotkey_text_improver", s.hotkey_text_improver)
        s.hotkey_dampf_ablassen = data.get("hotkey_dampf_ablassen", s.hotkey_dampf_ablassen)
        s.hotkey_emoji_text = data.get("hotkey_emoji_text", s.hotkey_emoji_text)
        s.hotkey_protokoll = data.get("hotkey_protokoll", s.hotkey_protokoll)
        s.hotkey_notiz = data.get("hotkey_notiz", s.hotkey_notiz)
        s.transcription_backend = data.get("transcription_backend", s.transcription_backend)
        s.local_whisper_model = data.get("local_whisper_model", s.local_whisper_model)
        s.openai_model_fast = data.get("openai_model_fast", s.openai_model_fast)
        s.openai_model_quality = data.get("openai_model_quality", s.openai_model_quality)
        s.openai_transcription_model = data.get("openai_transcription_model", s.openai_transcription_model)
        s.llm_provider = data.get("llm_provider", s.llm_provider)
        s.custom_llm_base_url = data.get("custom_llm_base_url", s.custom_llm_base_url)
        s.custom_llm_model = data.get("custom_llm_model", s.custom_llm_model)
        s.custom_llm_disable_thinking = bool(
            data.get("custom_llm_disable_thinking", s.custom_llm_disable_thinking)
        )
        s.local_ai_auto = bool(data.get("local_ai_auto", s.local_ai_auto))
        s.selected_microphone = data.get("selected_microphone", s.selected_microphone)
        s.appearance_mode = data.get("appearance_mode", s.appearance_mode)

        ti = data.get("text_improvement") or {}
        terms = ti.get("custom_terms") or []
        s.text_improvement = TextImprovementSettings(
            system_prompt=ti.get("system_prompt", ""),
            custom_terms=[str(t) for t in terms if str(t).strip()] if isinstance(terms, list) else [],
            context=ti.get("context", ""),
            tone=ti.get("tone", "neutral"),
            custom_name=ti.get("custom_name", ""),
        )

        da = data.get("dampf_ablassen") or {}
        s.dampf_ablassen = DampfAblassenSettings(
            system_prompt=da.get("system_prompt", ""),
            custom_name=da.get("custom_name", ""),
        )

        et = data.get("emoji_text") or {}
        s.emoji_text = EmojiTextSettings(
            emoji_density=et.get("emoji_density", "mittel"),
            custom_name=et.get("custom_name", ""),
        )

        pr = data.get("protokoll") or {}
        s.protokoll = ProtokollSettings(
            system_prompt=pr.get("system_prompt", ""),
            custom_name=pr.get("custom_name", ""),
        )
        return s
    except Exception:
        _keep_broken_settings(path)
        return AppSettings()


def _save_settings(s: AppSettings) -> None:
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
    # Erst vollständig in eine Nebendatei schreiben, dann ersetzen: Ein Absturz mitten im
    # Schreiben oder zwei Threads zugleich hinterlassen sonst eine halbe settings.json.
    if SAVE_BLOCKED:
        return
    path = _settings_path()
    with _SAVE_LOCK:
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception:
            pass


LOCAL_AI_SETUP_FILE = "lokale_ki_einrichten.json"


def _apply_local_ai_setup(s: AppSettings) -> bool:
    """Übernimmt einmalig, was der Installer für die lokale KI eingerichtet hat.

    Der Installer legt dazu eine kleine Datei neben settings.json ab (Anbieter,
    Adresse, Modell). Sie wird beim nächsten Start übernommen und gelöscht.
    """
    path = os.path.join(os.path.dirname(_settings_path()), LOCAL_AI_SETUP_FILE)
    if not os.path.exists(path):
        return False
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
        s.llm_provider = "custom"
        s.custom_llm_base_url = str(data.get("base_url", "")).strip() or s.custom_llm_base_url
        s.custom_llm_model = model
        _save_settings(s)
        return True
    except Exception:
        return False
    finally:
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
            return local_ai_setup.status.message or "Lokale KI wird eingerichtet …"
        if local_transcription_service.is_preloading() and self.settings.transcription_backend == "local":
            return "Lade das Spracherkennungs-Modell (ca. 500 MB) …"
        return None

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

        all_terms = list(dict.fromkeys(
            s.text_improvement.custom_terms + vocabulary_service.get_learned_terms()
        ))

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
        from services import llm_service
        problem = (None if self.is_configured else self.config_error) or llm_service.config_problem()
        if problem:
            self.notification = problem
            self._notify()
            return
        self._stop_active()
        s = self.settings
        all_terms = list(dict.fromkeys(
            s.text_improvement.custom_terms + vocabulary_service.get_learned_terms()
        ))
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

    def save_settings(self) -> None:
        _save_settings(self.settings)
        _apply_model_overrides(self.settings)
        self._rebind_hotkeys()

    def save_ai_settings(self) -> None:
        """Speichert und übernimmt die KI-Einstellungen – ohne die Tastenkürzel neu zu binden
        (für Aufrufe aus Hintergrund-Threads)."""
        _save_settings(self.settings)
        _apply_model_overrides(self.settings)

    def start_local_ai_setup(self, force: bool = False) -> None:
        """Richtet die lokale KI im Hintergrund ein bzw. prüft sie (siehe local_ai_setup)."""
        from services import local_ai_setup
        if not getattr(AppState, "_setup_listener_added", False):
            local_ai_setup.subscribe(lambda status: self._notify())
            AppState._setup_listener_added = True

        def notify(message: str) -> None:
            self.notification = message
            self._notify()

        if (local_ai_setup.needs_local_ai(self.settings) or force) and not local_ai_setup.is_running():
            local_ai_setup.mark_starting()             # ab jetzt gesperrt, bis alles fertig ist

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

        def _bind(combo: str, wtype: WorkflowType) -> None:
            if not combo:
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
                vocabulary_service.add_terms(terms)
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
