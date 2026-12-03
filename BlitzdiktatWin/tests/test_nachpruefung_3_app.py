# Copyright (c) 2026 Thorben Meier. MIT License.
"""Korrekturen aus der dritten Nachprüfung (2026-12-03), Bereich App-Zustand, Fenster,
Tastenkürzel, Dateien: Kürzel am Tastencode erkennen, Startmeldungen, gesperrte Einstellungen,
Notiz-Entwurf, stiller Start der lokalen KI."""

import json
import os
import threading
import time
import uuid

import pytest
from pynput import keyboard

import app_state
from features.workflows.base_workflow import WorkflowType
from services import (
    credentials_service, hotkey_service, llm_service, local_ai_setup as las, local_server,
    note_service, paste_service, single_instance,
)
from services.hotkey_service import HotkeyService


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setattr(paste_service, "start_foreground_tracker", lambda: None)
    monkeypatch.setattr(llm_service, "list_models", lambda *a, **k: [])
    las.status.state, las.status.message, las.status.progress = las.IDLE, "", None
    yield
    las.status.state, las.status.message, las.status.progress = las.IDLE, "", None
    las._listeners.clear()
    app_state.AppState._setup_listener_added = False


def key(vk: int, char: str | None = None) -> keyboard.KeyCode:
    """Eine Taste, wie pynput sie meldet: Tastencode plus das Zeichen, das Windows dazu liefert."""
    return keyboard.KeyCode(vk=vk, char=char)


CTRL, SHIFT, ALT, ALTGR = keyboard.Key.ctrl_l, keyboard.Key.shift, keyboard.Key.alt_l, keyboard.Key.alt_gr
VK_R, VK_T, VK_Q, VK_1, VK_OE = 0x52, 0x54, 0x51, 0x31, 0xC0


def service_with(*combos: str):
    events: list[tuple[str, str]] = []
    service = HotkeyService()
    for combo in combos:
        service.register(
            combo,
            on_press=lambda c=combo: events.append(("press", c)),
            on_release=lambda c=combo: events.append(("release", c)),
        )
    return service, events


def press(service, *keys):
    for k in keys:
        service._on_down(k)


def release(service, *keys):
    for k in keys:
        service._on_up(k)


# ── Tastenkürzel: am Tastencode erkannt ─────────────────────────────────────

def test_strg_alt_buchstabe_loest_aus_obwohl_windows_kein_zeichen_liefert():
    """Mit Strg+Alt meldet pynput zur Taste T kein Zeichen – das Kürzel aus der Hilfe löste nie aus."""
    service, events = service_with("ctrl+alt+t")
    press(service, CTRL, ALT, key(VK_T, None))
    assert events == [("press", "ctrl+alt+t")]
    release(service, key(VK_T, None))
    assert events[-1] == ("release", "ctrl+alt+t")


def test_strg_umschalt_ziffer_loest_aus():
    service, events = service_with("ctrl+shift+1")
    press(service, CTRL, SHIFT, key(VK_1, None))
    assert events == [("press", "ctrl+shift+1")]


def test_standardkuerzel_und_halten_loslassen_bleiben_wie_sie_waren():
    service, events = service_with("ctrl+shift+r")
    press(service, CTRL, SHIFT, key(VK_R, "\x12"))                # so meldet pynput Strg+R
    press(service, key(VK_R, "\x12"))                             # Tastenwiederholung beim Halten
    assert events == [("press", "ctrl+shift+r")]                  # nur einmal
    release(service, CTRL)                                        # eine Taste loslassen beendet
    assert events == [("press", "ctrl+shift+r"), ("release", "ctrl+shift+r")]
    release(service, SHIFT, key(VK_R, "r"))
    assert len(events) == 2


def test_nachgebaute_taste_ohne_tastencode_wird_weiter_am_zeichen_erkannt():
    service, events = service_with("ctrl+shift+r")
    press(service, CTRL, SHIFT, keyboard.KeyCode(char="\x12"))
    assert events == [("press", "ctrl+shift+r")]


def test_altgr_zeichen_starten_kein_kuerzel():
    """AltGr+Q schreibt ein @. Windows schickt dafür Strg + AltGr – das ist kein Strg+Alt+Q."""
    service, events = service_with("ctrl+alt+q", "ctrl+q", "alt+q")
    press(service, CTRL, ALTGR, key(VK_Q, "@"))
    release(service, key(VK_Q, "@"), ALTGR, CTRL)
    assert events == []
    press(service, CTRL, ALT, key(VK_Q, None))                    # echtes Strg+Alt+Q danach geht
    assert ("press", "ctrl+alt+q") in events


def test_rechte_alt_taste_ohne_altgr_belegung_zaehlt_als_alt():
    """Auf Tastaturen ohne AltGr (US) kommt die rechte Alt-Taste ohne das vorausgeschickte Strg."""
    service, events = service_with("alt+r")
    press(service, ALTGR, key(VK_R, "r"))
    assert events == [("press", "alt+r")]


def test_umlaut_wird_ueber_die_taste_erkannt(monkeypatch):
    monkeypatch.setattr(hotkey_service, "_vk_base_char", lambda vk: "ö" if vk == VK_OE else None)
    monkeypatch.setattr(hotkey_service, "_key_for_char", lambda c: (VK_OE, 0) if c == "ö" else (-1, 0))
    assert HotkeyService.problem("Strg+Umschalt+Ö") is None
    service, events = service_with("ctrl+shift+ö")
    press(service, CTRL, SHIFT, key(VK_OE, None))                 # mit Strg liefert Windows kein "ö"
    assert events == [("press", "ctrl+shift+ö")]


def test_zeichen_ohne_eigene_taste_werden_beanstandet(monkeypatch):
    monkeypatch.setattr(hotkey_service, "_vk_base_char", lambda vk: None)
    monkeypatch.setattr(hotkey_service, "_key_for_char", lambda c: (VK_1, 1) if c == "!" else (-1, 0))
    assert "Umschalt oder AltGr" in HotkeyService.problem("ctrl+!")          # liegt auf Umschalt+1
    assert "gibt es auf dieser Tastatur nicht" in HotkeyService.problem("ctrl+ж")


@pytest.mark.parametrize("combo", ["shift+r", "Umschalt+A", "shift+1"])
def test_umschalt_allein_reicht_nicht(combo):
    assert "Umschalt allein" in HotkeyService.problem(combo)


@pytest.mark.parametrize("combo", ["ctrl+alt+t", "Strg+Alt+T", "alt+shift+r", "ctrl+shift+1", "ctrl+r"])
def test_kuerzel_mit_strg_oder_alt_sind_in_ordnung(combo):
    assert HotkeyService.problem(combo) is None


@pytest.mark.parametrize("value", [5, None, ["ctrl", "r"]])
def test_kein_text_ist_kein_kuerzel(value):
    assert HotkeyService.problem(value)


# ── Tastenkürzel: Überschneidungen ──────────────────────────────────────────

def test_ueberschneidung_wird_erkannt():
    assert HotkeyService.overlap("ctrl+r", "Strg+Umschalt+R") == "subset"
    assert HotkeyService.overlap("ctrl+shift+r", "shift+strg+R") == "same"
    assert HotkeyService.overlap("ctrl+shift+r", "ctrl+shift+t") is None
    assert HotkeyService.overlap("", "ctrl+shift+t") is None


def _hotkeys(**changes) -> dict[str, str]:
    hotkeys = {
        "Blitzdiktat": "ctrl+shift+r", "Blitzdiktat+": "ctrl+shift+t", "Blitzdiktat $%&!": "ctrl+shift+d",
        "Blitzdiktat :)": "ctrl+shift+e", "Protokoll": "ctrl+shift+p", "Notiz": "ctrl+shift+n",
    }
    hotkeys.update(changes)
    return hotkeys


def test_einstellungen_lehnen_ueberlappende_kuerzel_ab():
    from features.ui.settings_window import SettingsWindow
    check = lambda hotkeys: SettingsWindow._hotkey_problem(None, hotkeys)      # noqa: E731
    assert check(_hotkeys()) is None
    assert "überschneiden sich" in check(_hotkeys(**{"Blitzdiktat+": "ctrl+r"}))
    assert "doppelt vergeben" in check(_hotkeys(**{"Notiz": "Strg+Umschalt+R"}))
    assert "Umschalt allein" in check(_hotkeys(**{"Notiz": "shift+n"}))
    assert check(_hotkeys(**{"Notiz": ""})) is None                # leer = kein Kürzel


def test_bei_alten_ueberlappenden_kuerzeln_gilt_das_laengere():
    """Aus einer älteren Version können sie noch in settings.json stehen: Strg+Umschalt+R darf
    dann nicht zusätzlich Strg+R auslösen (das zuletzt gebundene gewann – die falsche Funktion)."""
    service, events = service_with("ctrl+shift+r", "ctrl+r")
    press(service, CTRL, SHIFT, key(VK_R, "\x12"))
    press(service, key(VK_R, "\x12"))                             # Tastenwiederholung
    assert events == [("press", "ctrl+shift+r")]
    release(service, key(VK_R, "\x12"), SHIFT, CTRL)
    assert events == [("press", "ctrl+shift+r"), ("release", "ctrl+shift+r")]
    press(service, CTRL, key(VK_R, "\x12"))                       # das kürzere allein geht weiter
    assert events[-1] == ("press", "ctrl+r")


# ── Tastenkürzel aus settings.json beim Start ───────────────────────────────

def _write_settings_file(data, encoding="utf-8") -> str:
    path = app_state._settings_path()
    with open(path, "w", encoding=encoding) as f:
        json.dump(data, f)
    return path


def test_unbrauchbare_kuerzel_aus_der_datei_werden_nicht_gebunden():
    """"+" passte früher auf jeden Tastendruck, "ctrl+shift+" auf jedes Strg+Umschalt."""
    _write_settings_file({"hotkey_emoji_text": "+", "hotkey_protokoll": "ctrl+shift+", "hotkey_notiz": "shift+n"})
    state = app_state.AppState()
    started: list[WorkflowType] = []
    state._hotkey_press = started.append
    state._rebind_hotkeys()
    assert all(combo - {"ctrl", "shift", "alt"} for combo in state.hotkey_service._bindings)
    assert len(state.hotkey_service._bindings) == 3               # die drei brauchbaren
    press(state.hotkey_service, CTRL, SHIFT, key(0x58, "\x18"))   # Strg+Umschalt+X: nichts
    assert started == []
    assert len(state.hotkey_problems) == 3
    assert any(WorkflowType.EMOJI_TEXT.display_name in p for p in state.hotkey_problems)


def test_zahl_statt_text_laesst_die_app_nicht_abstuerzen():
    _write_settings_file({"hotkey_transcription": 5, "language": None, "llm_provider": 7,
                          "text_improvement": "kaputt", "emoji_text": {"emoji_density": 3}})
    state = app_state.AppState()
    assert app_state.LOAD_PROBLEM is False
    assert state.settings.hotkey_transcription == "ctrl+shift+r"   # Standard
    assert (state.settings.language, state.settings.llm_provider) == ("de", "openai")
    assert state.settings.emoji_text.emoji_density == "mittel"
    state._rebind_hotkeys()                                        # warf AttributeError
    assert state.hotkey_problems == []


def test_ungebundene_kuerzel_werden_gemeldet():
    import main
    state = app_state.AppState()
    state.settings.hotkey_notiz = "ctrl+f5"
    state._rebind_hotkeys()
    main.report_hotkey_problems(state)
    notices = state.take_notices()
    assert len(notices) == 1 and "Blitzdiktat Notiz" in notices[0] and "nicht aktiv" in notices[0]


# ── Einstellungen lesen ─────────────────────────────────────────────────────

def test_datei_mit_bom_gilt_nicht_als_defekt():
    """Windows PowerShell 5.1 schreibt eine Kennung davor – alle Einstellungen wurden zurückgesetzt."""
    path = _write_settings_file({"hotkey_transcription": "ctrl+alt+r", "llm_provider": "custom"}, "utf-8-sig")
    s = app_state._load_settings()
    assert (s.hotkey_transcription, s.llm_provider) == ("ctrl+alt+r", "custom")
    assert app_state.LOAD_PROBLEM is False and not os.path.exists(path + ".defekt")


def test_eine_fruehere_defekt_datei_wird_nicht_ueberschrieben():
    path = app_state._settings_path()
    for content in ("{erste kaputte", "{zweite kaputte"):
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        app_state._load_settings()
    folder = os.path.dirname(path)
    kept = sorted(n for n in os.listdir(folder) if ".defekt" in n)
    assert len(kept) == 2 and kept[0] == "settings.json.defekt"
    assert open(os.path.join(folder, kept[0]), encoding="utf-8").read() == "{erste kaputte"
    assert open(os.path.join(folder, kept[1]), encoding="utf-8").read() == "{zweite kaputte"
    assert app_state.BROKEN_COPY == kept[1]                        # die Meldung nennt die richtige


def _lock_reads(monkeypatch, times: int | None = None):
    """Lässt das Lesen der settings.json scheitern (wie eine Sperre): ``times`` Mal oder immer."""
    real = app_state._read_settings_file
    calls = {"n": 0}

    def read(path):
        calls["n"] += 1
        if times is None or calls["n"] <= times:
            raise PermissionError(13, "gesperrt")
        return real(path)

    monkeypatch.setattr(app_state, "_read_settings_file", read)
    return calls


def test_kurz_gesperrte_datei_wird_noch_einmal_gelesen(monkeypatch):
    _write_settings_file({"hotkey_transcription": "ctrl+alt+r"})
    calls = _lock_reads(monkeypatch, times=2)
    s = app_state._load_settings()
    assert calls["n"] == 3 and s.hotkey_transcription == "ctrl+alt+r"
    assert app_state.SAVE_BLOCKED is False and app_state.LOAD_PROBLEM is False


def test_dauerhaft_gesperrte_datei_sperrt_das_speichern(monkeypatch):
    path = _write_settings_file({"hotkey_transcription": "ctrl+alt+r"})
    calls = _lock_reads(monkeypatch)
    s = app_state._load_settings()
    assert calls["n"] == app_state._READ_ATTEMPTS
    assert app_state.SAVE_BLOCKED is True and s.hotkey_transcription == "ctrl+shift+r"
    assert app_state._write_settings(s) == app_state.SAVE_FAILED   # immer noch gesperrt
    assert json.load(open(path, encoding="utf-8")) == {"hotkey_transcription": "ctrl+alt+r"}


# ── Einstellungen speichern ─────────────────────────────────────────────────

def _blocked_state(monkeypatch, data):
    """AppState, dessen settings.json beim Start gesperrt war (läuft mit Standardwerten)."""
    path = _write_settings_file(data)
    with monkeypatch.context() as m:
        _lock_reads(m)
        state = app_state.AppState()
    assert app_state.SAVE_BLOCKED is True
    return state, path


def test_wieder_lesbare_datei_wird_geladen_statt_ueberschrieben(monkeypatch):
    """Die sicherste Variante: Die Einstellungen des Nutzers gelten; was die Sitzung auf Basis
    der Standardwerte geändert hat, wird verworfen und nicht gespeichert."""
    state, path = _blocked_state(monkeypatch, {"hotkey_transcription": "ctrl+alt+r", "language": "en"})
    settings = state.settings
    state.settings.hotkey_notiz = "ctrl+alt+x"                     # Änderung in der gesperrten Sitzung
    assert state.save_settings() is False
    assert state.last_save == app_state.SAVE_RELOADED and app_state.SAVE_BLOCKED is False
    assert state.settings is settings                              # dasselbe Objekt, neue Werte
    assert (settings.hotkey_transcription, settings.language, settings.hotkey_notiz) == \
        ("ctrl+alt+r", "en", "ctrl+shift+n")
    assert json.load(open(path, encoding="utf-8")) == {"hotkey_transcription": "ctrl+alt+r", "language": "en"}
    assert HotkeyService._parse("ctrl+alt+r") in state.hotkey_service._bindings      # neu gebunden
    assert any("wieder lesbar" in n for n in state.take_notices())
    state.settings.hotkey_notiz = "ctrl+alt+x"                     # jetzt klappt das Speichern
    assert state.save_settings() is True
    assert json.load(open(path, encoding="utf-8"))["hotkey_notiz"] == "ctrl+alt+x"


def test_spaeteres_nachsehen_laedt_die_einstellungen_ohne_speicherversuch(monkeypatch):
    state, _ = _blocked_state(monkeypatch, {"language": "fr"})
    with monkeypatch.context() as m:
        _lock_reads(m)
        assert state.retry_blocked_settings() is False             # noch gesperrt
    assert state.settings.language == "de"
    assert state.retry_blocked_settings() is True
    assert state.settings.language == "fr" and state.status_notice == ""


def test_speichern_meldet_misserfolg(monkeypatch):
    state = app_state.AppState()
    assert state.save_settings() is True and state.last_save == app_state.SAVE_OK
    monkeypatch.setattr(app_state.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("gesperrt")))
    assert state.save_settings() is False and state.last_save == app_state.SAVE_FAILED
    assert state.save_ai_settings() is False


def test_daten_entstehen_erst_unter_der_sperre(monkeypatch):
    locked: list[bool] = []
    real = app_state._settings_data
    monkeypatch.setattr(app_state, "_settings_data", lambda s: locked.append(app_state._SAVE_LOCK.locked()) or real(s))
    assert app_state._save_settings(app_state.AppSettings()) is True
    assert locked == [True]


def test_speichern_aktualisiert_kacheln_und_tray_sofort():
    state = app_state.AppState()
    seen: list[str] = []
    state.subscribe(lambda s: seen.append(s.settings.hotkey_notiz))
    state.settings.hotkey_notiz = "ctrl+alt+n"
    state.save_settings()
    assert seen == ["ctrl+alt+n"]


# ── Vorgabe des Setups ──────────────────────────────────────────────────────

def _marker() -> str:
    path = os.path.join(os.path.dirname(app_state._settings_path()), app_state.LOCAL_AI_SETUP_FILE)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"provider": "custom", "base_url": "http://localhost:1234/v1", "model": "gemma-4-e2b-it"}, f)
    return path


def test_vorgabe_des_setups_gilt_nicht_mit_openai_schluessel():
    credentials_service.save_api_key("sk-test")                   # Attrappe aus conftest
    s = app_state.AppSettings()
    path = _marker()
    assert app_state._apply_local_ai_setup(s) is False
    assert (s.llm_provider, s.custom_llm_model) == ("openai", "")
    assert not os.path.exists(path)                                # verworfen
    assert not os.path.exists(app_state._settings_path())          # nichts geschrieben


def test_vorgabe_des_setups_bleibt_liegen_wenn_nicht_gespeichert_werden_kann(monkeypatch):
    path = _marker()
    monkeypatch.setattr(app_state, "SAVE_BLOCKED", True)
    s = app_state.AppSettings()
    assert app_state._apply_local_ai_setup(s) is False and s.llm_provider == "openai"
    assert os.path.exists(path)                                    # nächster Start
    monkeypatch.setattr(app_state, "SAVE_BLOCKED", False)
    with monkeypatch.context() as m:
        m.setattr(app_state.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("gesperrt")))
        assert app_state._apply_local_ai_setup(s) is True          # gilt für diese Sitzung …
    assert os.path.exists(path)                                    # … und bleibt für die nächste
    assert app_state._apply_local_ai_setup(app_state.AppSettings()) is True
    assert not os.path.exists(path)


# ── Startmeldungen ──────────────────────────────────────────────────────────

class FakeIcon:
    """Tray-Symbol ohne Windows: merkt sich, was angezeigt werden sollte."""

    last = None

    def __init__(self, **kwargs):
        self.notified: list[str] = []
        self.visible = False
        self.icon = self.menu = None
        self.started = threading.Event()
        self.stopped = threading.Event()
        FakeIcon.last = self

    def run(self, setup=None):
        self.setup = setup
        self.started.set()
        self.stopped.wait(10)

    def notify(self, message, title=None):
        if not self.visible:
            raise AssertionError("Benachrichtigung vor dem Anzeigen des Symbols ginge verloren")
        self.notified.append(message)

    def stop(self):
        self.stopped.set()


@pytest.fixture
def tray(monkeypatch):
    from features.tray import tray_app
    monkeypatch.setattr(tray_app.pystray, "Icon", FakeIcon)
    monkeypatch.setattr(tray_app.TrayApp, "NOTICE_GAP_S", 0.05)
    FakeIcon.last = None
    state = app_state.AppState()
    app = tray_app.TrayApp(state, on_show_window=lambda: None, on_quit=lambda: None)
    thread = threading.Thread(target=app.run, daemon=True)
    yield state, app, thread
    app.stop()
    thread.join(2)


def _wait_for(condition, seconds=2.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.01)
    return bool(condition())


def test_startmeldung_wartet_auf_das_tray_symbol_und_wird_nicht_verdraengt(tray):
    state, app, thread = tray
    state.add_notice("Die Einstellungen ließen sich nicht lesen.")            # vor dem Tray-Start
    thread.start()
    state.add_notice("Tastenkürzel nicht aktiv.")
    state.notification = "Blitzdiktat richtet sich noch ein."                 # spätere Meldung
    state._notify()
    assert _wait_for(lambda: FakeIcon.last is not None and FakeIcon.last.started.is_set())
    icon = FakeIcon.last
    assert icon.notified == []                                    # Symbol steht noch nicht
    icon.setup(icon)                                              # pystray: Symbol ist angelegt
    assert icon.visible is True
    assert _wait_for(lambda: len(icon.notified) == 3)
    assert icon.notified == [
        "Die Einstellungen ließen sich nicht lesen.", "Tastenkürzel nicht aktiv.",
        "Blitzdiktat richtet sich noch ein.",
    ]


def test_gewoehnliche_meldung_kommt_weiter_sofort(tray):
    state, app, thread = tray
    thread.start()
    assert _wait_for(lambda: FakeIcon.last is not None and FakeIcon.last.started.is_set())
    icon = FakeIcon.last
    icon.setup(icon)
    state.notification = "API Key fehlt — Einstellungen öffnen"
    state._notify()
    assert icon.notified == ["API Key fehlt — Einstellungen öffnen"] and state.notification is None


def test_zu_lange_meldung_wird_gekuerzt_statt_verschluckt(tray):
    state, app, thread = tray
    thread.start()
    assert _wait_for(lambda: FakeIcon.last is not None and FakeIcon.last.started.is_set())
    icon = FakeIcon.last
    icon.setup(icon)
    state.add_notice("x" * 400)
    assert len(icon.notified) == 1 and len(icon.notified[0]) <= 250


def test_gesperrte_einstellungen_werden_beim_start_gemeldet(monkeypatch):
    import main
    state = app_state.AppState()
    monkeypatch.setattr(app_state, "SAVE_BLOCKED", True)
    monkeypatch.setattr(app_state, "LOAD_PROBLEM", True)
    main.report_load_problems(state)
    assert "nicht lesen" in state.take_notices()[0]
    assert "nicht lesbar" in state.status_notice


def test_zurueckgesetzte_einstellungen_werden_mit_dateiname_gemeldet(monkeypatch):
    import main
    state = app_state.AppState()
    monkeypatch.setattr(app_state, "LOAD_PROBLEM", True)
    monkeypatch.setattr(app_state, "BROKEN_COPY", "settings.json.defekt-2026-12-03_10-00-00")
    main.report_load_problems(state)
    assert "settings.json.defekt-2026-12-03_10-00-00" in state.take_notices()[0]
    assert "zurückgesetzt" in state.status_notice


def test_ohne_ladeproblem_keine_meldung():
    import main
    state = app_state.AppState()
    main.report_load_problems(state)
    assert state.take_notices() == [] and state.status_notice is None


# ── Beenden ─────────────────────────────────────────────────────────────────

def test_beenden_wartet_auf_den_tray_thread_bevor_der_prozess_endet():
    import main
    order: list[object] = []

    class Thing:
        def __init__(self, name):
            self.name = name

        def stop(self):
            order.append(f"{self.name}.stop")

        def join(self, timeout=None):
            order.append(("join", timeout))

    state = type("S", (), {"hotkey_service": Thing("hotkeys")})()
    main.shutdown(state, Thing("tray"), Thing("thread"), exit_process=lambda code: order.append(("exit", code)))
    assert order[:2] == ["hotkeys.stop", "tray.stop"]
    assert order[2][0] == "join" and order[2][1] and order[2][1] > 0           # mit Frist, nie endlos
    assert order[3] == ("exit", 0)


def test_beenden_endet_auch_wenn_ein_teil_scheitert():
    import main
    ended: list[int] = []

    class Broken:
        def stop(self):
            raise RuntimeError("kaputt")

        def join(self, timeout=None):
            raise RuntimeError("kaputt")

    main.shutdown(type("S", (), {"hotkey_service": Broken()})(), Broken(), Broken(), exit_process=ended.append)
    assert ended == [0]


# ── Zweitstart ──────────────────────────────────────────────────────────────

def test_gescheiterter_rueckruf_des_zweitstarts_wird_wiederholt(monkeypatch):
    """Tk weist Aufrufe aus Nebenthreads ab, solange die Hauptschleife nicht läuft – der
    Zweitstart war damit verbraucht und das Fenster kam nie."""
    monkeypatch.setattr(single_instance, "_CALLBACK_RETRY_S", 0.01)
    tag = uuid.uuid4().hex
    mutex, event = f"Local\\Blitzdiktat-Test-{tag}", f"Local\\Blitzdiktat-Test-Zeigen-{tag}"
    calls: list[int] = []
    shown = threading.Event()

    def show():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("main thread is not in main loop")
        shown.set()

    assert single_instance.acquire(mutex, event) is True
    assert single_instance.acquire(mutex, event) is False          # früher Zweitstart
    single_instance.on_second_start(show, event)
    assert shown.wait(3) and len(calls) == 3


# ── Notiz-Entwurf ───────────────────────────────────────────────────────────

def _lock_draft(monkeypatch):
    real_open = open
    path = os.path.abspath(note_service.draft_path())

    def locked(file, mode="r", *a, **k):
        if os.path.abspath(str(file)) == path and "r" in mode:
            raise PermissionError(13, "gesperrt")
        return real_open(file, mode, *a, **k)

    monkeypatch.setattr("builtins.open", locked)


def test_nicht_lesbarer_entwurf_wird_beim_schliessen_nicht_geloescht(monkeypatch):
    """Das Fenster ist leer geblieben und speichert beim Schließen den leeren Text."""
    note_service.save_draft("Wichtige Notiz von gestern")
    with monkeypatch.context() as m:
        _lock_draft(m)
        assert note_service.load_draft() == "" and note_service.draft_unreadable() is True
    note_service.save_draft("")                                    # NotizWindow.hide() / Beenden
    assert note_service.load_draft() == "Wichtige Notiz von gestern"
    assert note_service.draft_unreadable() is False


def test_neuer_text_ersetzt_den_ungesehenen_entwurf_nicht(monkeypatch):
    note_service.save_draft("Wichtige Notiz von gestern")
    with monkeypatch.context() as m:
        _lock_draft(m)
        note_service.load_draft()
    note_service.save_draft("Neuer Text von heute")
    folder = os.path.dirname(note_service.draft_path())
    kept = [n for n in os.listdir(folder) if n.startswith("notiz_entwurf_alt_")]
    assert len(kept) == 1
    assert open(os.path.join(folder, kept[0]), encoding="utf-8").read() == "Wichtige Notiz von gestern"
    assert note_service.load_draft() == "Neuer Text von heute"
    note_service.save_draft("")                                    # jetzt wieder: leer löscht
    assert not os.path.exists(note_service.draft_path())


def test_fehlender_entwurf_ist_nicht_unlesbar():
    assert note_service.load_draft() == "" and note_service.draft_unreadable() is False
    note_service.save_draft("a")
    note_service.save_draft("")
    assert not os.path.exists(note_service.draft_path())


# ── Lokale KI: stiller Start ────────────────────────────────────────────────

@pytest.fixture
def local_ai(monkeypatch):
    """App mit lokaler KI; die Einrichtung selbst ist eine Attrappe, die auf ein Zeichen wartet."""
    release = threading.Event()
    monkeypatch.setattr(las, "run", lambda *a, **k: release.wait(5))
    state = app_state.AppState()
    state.settings.llm_provider = "custom"
    state.settings.custom_llm_model = "google/gemma-4-e2b"
    app_state._apply_model_overrides(state.settings)
    monkeypatch.setattr(type(state), "is_configured", property(lambda self: True))
    started: list[WorkflowType] = []
    from features.workflows.recording_workflow import RecordingWorkflow
    monkeypatch.setattr(RecordingWorkflow, "start", lambda self: started.append(self.workflow_type))
    yield state, started
    release.set()
    app_state._apply_model_overrides(app_state.AppSettings())      # Anbieter wieder auf Standard


def test_lm_studio_modelle_auf_der_platte_werden_erkannt(tmp_path):
    assert app_state._lm_studio_models_on_disk() is False
    folder = tmp_path / "home" / ".lmstudio" / "models" / "google" / "gemma"
    folder.mkdir(parents=True)
    (folder / "gemma-4-e2b.gguf").write_bytes(b"")
    assert app_state._lm_studio_models_on_disk() is True


def test_gewoehnlicher_start_der_lokalen_ki_sperrt_nicht(local_ai, monkeypatch):
    """Bei jeder Windows-Anmeldung erschien sonst das Fenster, und auch das reine Diktat war
    gesperrt, bis Server und Modell bereit waren."""
    state, started = local_ai
    monkeypatch.setattr(app_state, "_setup_needs_download", lambda s: False)
    state.start_local_ai_setup()
    assert state.setup_busy() is None                              # main.py zeigt dann kein Fenster
    las._set(las.WORKING, "Starte die lokale KI …")               # so meldet sich die Einrichtung
    assert state.setup_busy() is None
    assert "Starte die lokale KI" in state.local_ai_starting()

    state.start_workflow(WorkflowType.TRANSCRIPTION)               # reines Diktat: sofort
    state.start_workflow(WorkflowType.NOTIZ)
    assert started == [WorkflowType.TRANSCRIPTION, WorkflowType.NOTIZ]

    state.notification = None
    state.start_workflow(WorkflowType.TEXT_IMPROVER)               # braucht die Text-KI: abweisen
    state.import_file_for_protokoll("besprechung.txt")
    assert len(started) == 2 and "startet noch" in state.notification

    las._set(las.READY, "Lokale KI bereit")
    assert state.local_ai_starting() is None
    state.start_workflow(WorkflowType.TEXT_IMPROVER)
    assert started[-1] == WorkflowType.TEXT_IMPROVER


def test_wird_aus_dem_stillen_start_ein_download_ist_die_app_gesperrt(local_ai, monkeypatch):
    state, started = local_ai
    monkeypatch.setattr(app_state, "_setup_needs_download", lambda s: False)
    state.start_local_ai_setup()
    las._set(las.WORKING, "Lade Gemma 4 E2B … 1,0 von ca. 4,4 GB", 0.23)
    assert "Lade Gemma" in state.setup_busy()
    las._set(las.WORKING, "Lade Gemma 4 E2B …")                   # danach ohne Fortschritt: bleibt gesperrt
    assert state.setup_busy() is not None and state.local_ai_starting() is None
    state.start_workflow(WorkflowType.TRANSCRIPTION)
    assert started == []


def test_fehlt_etwas_ist_die_app_von_anfang_an_gesperrt(local_ai, monkeypatch):
    state, _ = local_ai
    monkeypatch.setattr(app_state, "_setup_needs_download", lambda s: True)
    state.start_local_ai_setup()
    assert state.setup_busy() is not None and state.local_ai_starting() is None


def test_meldet_die_einrichtung_einen_download_ohne_fortschritt_ist_die_app_gesperrt(local_ai, monkeypatch):
    state, _ = local_ai
    monkeypatch.setattr(app_state, "_setup_needs_download", lambda s: False)
    state.start_local_ai_setup()
    las._set(las.WORKING, "Starte die lokale KI …")
    assert state.setup_busy() is None
    monkeypatch.setattr(las, "is_installing", lambda: True, raising=False)
    assert state.setup_busy() is not None


def test_die_einrichtung_selbst_sagt_ob_ein_download_ansteht(monkeypatch):
    settings = app_state.AppSettings()
    monkeypatch.setattr(las, "download_pending", lambda s: s is settings, raising=False)
    assert app_state._setup_needs_download(settings) is True
    assert app_state._setup_needs_download(app_state.AppSettings()) is False
    monkeypatch.setattr(las, "download_pending", lambda s: (_ for _ in ()).throw(OSError("Platte")), raising=False)
    assert app_state._setup_needs_download(settings) is True       # im Zweifel sichtbar und gesperrt
    monkeypatch.setattr(las, "download_pending", None, raising=False)
    monkeypatch.setattr(app_state, "_local_ai_installed", lambda: True)
    assert app_state._setup_needs_download(settings) is False      # Rückfall: Blick auf die Platte


def test_vom_nutzer_angestossene_einrichtung_sperrt_immer(local_ai, monkeypatch):
    state, _ = local_ai
    monkeypatch.setattr(app_state, "_setup_needs_download", lambda s: False)
    state.start_local_ai_setup(force=True)
    assert state.setup_busy() is not None


def test_installiert_heisst_programm_und_modell(monkeypatch):
    monkeypatch.setattr(local_server, "find_app", lambda: "LM Studio.exe")
    monkeypatch.setattr(app_state, "_lm_studio_models_on_disk", lambda: False)
    assert app_state._local_ai_installed() is False                # Modell muss erst geladen werden
    monkeypatch.setattr(app_state, "_lm_studio_models_on_disk", lambda: True)
    assert app_state._local_ai_installed() is True
    monkeypatch.setattr(local_server, "find_app", lambda: None)
    assert app_state._local_ai_installed() is False                # LM Studio fehlt


# ── Fenster (echte Tk-Fenster wie in test_setup_lock_ui) ────────────────────

ctk = pytest.importorskip("customtkinter")


@pytest.fixture
def main_window():
    from features.ui.main_window import MainWindow
    try:
        mw = MainWindow(app_state.AppState())
    except Exception as e:
        pytest.skip(f"keine Oberfläche: {e}")
    yield mw
    try:
        mw._root.destroy()
    except Exception:
        pass


@pytest.fixture
def settings_window(main_window):
    from features.ui.settings_window import SettingsWindow
    windows = []

    def open_window():
        win = SettingsWindow(main_window._root, main_window._app)
        windows.append(win)
        return win

    yield open_window
    for win in windows:
        try:
            win.destroy()
        except Exception:
            pass


def toasts(win) -> list[str]:
    return [w.cget("text") for w in win.winfo_children()
            if isinstance(w, ctk.CTkLabel) and w.winfo_manager() == "place"]


def set_entry(entry, text: str) -> None:
    entry.delete(0, "end")
    entry.insert(0, text)


def test_statuszeile_zeigt_den_hinweis_zu_den_einstellungen(main_window):
    mw = main_window
    mw._app.add_notice("lang", status="⚠️  Einstellungen nicht lesbar – Standardwerte aktiv")
    mw._update_ui()
    assert "nicht lesbar" in mw._status_label.cget("text")
    mw._app.status_notice = ""
    mw._update_ui()
    assert "nicht lesbar" not in mw._status_label.cget("text")


def test_statuszeile_zeigt_dass_die_lokale_ki_noch_startet(main_window, monkeypatch):
    mw = main_window
    mw._app._setup_quiet = True
    las._set(las.WORKING, "Starte die lokale KI …")
    mw._poll_setup()
    assert not mw._setup_visible                                  # keine Sperr-Ansicht
    assert {btn.cget("state") for btn in mw._wf_buttons.values()} == {"normal"}
    assert "startet noch" in mw._status_label.cget("text")
    las._set(las.READY, "Lokale KI bereit")
    mw._poll_setup()
    assert "startet noch" not in mw._status_label.cget("text")


def test_ungueltiges_kuerzel_steht_nicht_auf_der_kachel(main_window):
    mw = main_window
    mw._app.settings.hotkey_notiz = "ctrl+f5"
    assert "F5" not in mw._subtitle(WorkflowType.NOTIZ)
    mw._app.settings.hotkey_notiz = "ctrl+alt+n"
    assert "Ctrl+Alt+N" in mw._subtitle(WorkflowType.NOTIZ)


def test_aufruf_fuer_die_hauptschleife_laeuft_erst_dort(main_window):
    called: list[int] = []
    main_window.call_when_running(lambda: called.append(1))
    assert called == []                                           # nicht sofort …
    main_window._root.update()
    assert called == [1]                                          # … sondern aus der Schleife


def test_beenden_sichert_den_entwurf_der_notiz(main_window):
    note_service.save_draft("alter Entwurf")
    win = main_window._get_note_window()
    win._text.insert("end", " plus frisch getippt")
    main_window._root.update()
    assert note_service.load_draft() == "alter Entwurf"            # die 700 ms sind nicht um
    main_window._do_quit()
    assert note_service.load_draft() == "alter Entwurf plus frisch getippt"


def test_speichern_mit_ungueltigem_kuerzel_aendert_nichts(main_window, settings_window):
    state = main_window._app
    state.save_settings()
    before = open(app_state._settings_path(), encoding="utf-8").read()
    win = settings_window()
    set_entry(win._hk_emoji, "ctrl+f5")
    win._lang_var.set("en")
    set_entry(win._context_entry, "neuer Kontext")
    destroyed: list[int] = []
    win.destroy_original, win.destroy = win.destroy, lambda: destroyed.append(1)
    try:
        win._save()
        assert any("Blitzdiktat :)" in t for t in toasts(win))
        assert not any("Gespeichert" in t for t in toasts(win))
        assert (state.settings.language, state.settings.text_improvement.context) == ("de", "")
        assert state.settings.hotkey_emoji_text == "ctrl+shift+e"
        assert open(app_state._settings_path(), encoding="utf-8").read() == before
        set_entry(win._hk_emoji, "ctrl+shift")                    # steckt in allen anderen …
        win._save()
        set_entry(win._hk_emoji, "ctrl+r")                        # … und das überschneidet sich
        win._save()
        assert any("überschneiden sich" in t for t in toasts(win))
        assert open(app_state._settings_path(), encoding="utf-8").read() == before
    finally:
        win.destroy = win.destroy_original


def test_fenster_sagt_nicht_gespeichert_wenn_das_schreiben_scheitert(main_window, settings_window, monkeypatch):
    win = settings_window()
    set_entry(win._hk_notiz, "ctrl+alt+n")
    monkeypatch.setattr(app_state.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("gesperrt")))
    win._save()
    assert any("Nicht gespeichert" in t for t in toasts(win))
    assert not any(t.startswith("Gespeichert") for t in toasts(win))
    assert win.winfo_exists()


def test_fenster_mit_veralteten_werten_ueberschreibt_die_neu_geladenen_einstellungen_nicht(
        main_window, settings_window, monkeypatch):
    """Einstellungen beim Start gesperrt: Das Fenster zeigt Standardwerte. Wird die Datei beim
    Speichern wieder lesbar, gelten ihre Werte – und ein zweiter Klick darf sie nicht mit den
    Standardwerten des Fensters überschreiben."""
    path = _write_settings_file({"hotkey_transcription": "ctrl+alt+r", "language": "en"})
    win = settings_window()                                       # zeigt die Standardwerte
    monkeypatch.setattr(app_state, "SAVE_BLOCKED", True)
    set_entry(win._hk_notiz, "ctrl+alt+x")
    win._save()
    assert any("neu geladen" in t for t in toasts(win))
    assert main_window._app.settings.language == "en"
    win._save()                                                   # zweiter Klick
    assert main_window._app.settings.hotkey_transcription == "ctrl+alt+r"
    assert json.load(open(path, encoding="utf-8")) == {"hotkey_transcription": "ctrl+alt+r", "language": "en"}


def _ai_window(main_window, settings_window, provider="custom", model="gemma-4-e2b-it"):
    state = main_window._app
    state.settings.llm_provider, state.settings.custom_llm_model = provider, model
    state.settings.local_ai_auto = False
    state.save_settings()
    win = settings_window()
    win._toggle_advanced()
    win._save_destroy = win.destroy
    win.after = lambda *a, **k: None                              # kein Schließen, kein Ticken im Test
    return state, win


def test_altes_feld_gilt_nicht_als_eingabe_wenn_der_hintergrund_die_einstellung_aendert(
        main_window, settings_window):
    """heal_local_model korrigiert beim Start den Modellnamen; klickte der Nutzer danach den
    Anbieter-Schalter, schrieb „Einstellungen speichern“ den alten Namen zurück."""
    state, win = _ai_window(main_window, settings_window)
    state.settings.custom_llm_model = "google/gemma-4-e2b"        # Hintergrund-Thread
    win._provider_var.set("openai"); win._on_provider_change()
    win._provider_var.set("custom"); win._on_provider_change()
    win._save()
    assert state.settings.custom_llm_model == "google/gemma-4-e2b"
    assert state.settings.llm_provider == "custom"


def test_getippte_adresse_bleibt_eine_aenderung_auch_nach_klick_auf_den_anbieter(main_window, settings_window):
    state, win = _ai_window(main_window, settings_window)
    set_entry(win._custom_url_entry, "http://192.168.1.20:8000/v1")
    win._custom_model_var.set("mein/modell")
    win._provider_var.set("openai"); win._on_provider_change()    # speichert nur den Anbieter
    assert state.settings.custom_llm_base_url == "http://localhost:1234/v1"
    win._save()
    assert state.settings.custom_llm_base_url == "http://192.168.1.20:8000/v1"
    assert (state.settings.llm_provider, state.settings.custom_llm_model) == ("openai", "mein/modell")


def test_einrichtung_im_hintergrund_wird_nicht_von_alten_feldern_ueberschrieben(main_window, settings_window):
    state, win = _ai_window(main_window, settings_window, provider="openai", model="")
    las._set(las.WORKING, "Lade Modell …")
    win._tick_auto_status()
    state.settings.llm_provider, state.settings.custom_llm_model = "custom", "google/gemma-4-e2b"
    las._set(las.READY, "Lokale KI bereit")
    win._tick_auto_status()
    win._toggle_advanced()
    win._save()
    assert (state.settings.llm_provider, state.settings.custom_llm_model) == ("custom", "google/gemma-4-e2b")


def test_ki_einstellungen_sind_auch_beim_stillen_start_gesperrt(main_window, settings_window):
    state, win = _ai_window(main_window, settings_window)
    state._setup_quiet = True
    las._set(las.WORKING, "Starte die lokale KI …")
    assert state.setup_busy() is None
    win._tick_auto_status()
    assert win._adv_toggle.cget("state") == "disabled" and not win._adv_open


def test_speichern_prueft_die_getippte_server_adresse(main_window, settings_window):
    state, win = _ai_window(main_window, settings_window)
    set_entry(win._custom_url_entry, "localhost:abc")
    set_entry(win._hk_notiz, "ctrl+alt+n")
    win._save()
    assert any("Server-Adresse" in t for t in toasts(win))
    assert state.settings.custom_llm_base_url == "http://localhost:1234/v1"
    assert state.settings.hotkey_notiz == "ctrl+shift+n"           # nichts übernommen
