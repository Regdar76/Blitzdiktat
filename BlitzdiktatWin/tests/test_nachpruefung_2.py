# Copyright (c) 2026 Thorben Meier. MIT License.
"""Korrekturen aus der zweiten Nachprüfung (2026-12-03): Einrichtung der lokalen KI,
Einstellungen, Rohtext-Sicherung, Notiz, Tastenkürzel, Einzelinstanz."""

import json
import os
import threading
import uuid

import pytest

import app_state
from features.workflows import protokoll_workflow as pw, recording_workflow as rw
from features.workflows.base_workflow import WorkflowPhase
from services import hardware_probe, local_server, model_catalog as mc, note_service, single_instance, transcript_store
from services.hardware_probe import Gpu, Hardware
from services.hotkey_service import HotkeyService


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(app_state, "LOAD_PROBLEM", False)
    monkeypatch.setattr(app_state, "SAVE_BLOCKED", False)


# ── LM Studio finden ────────────────────────────────────────────────────────

def test_bionic_gilt_als_installiertes_lm_studio(monkeypatch, tmp_path):
    """Sonst installierte die App ein zweites LM Studio daneben (so geschehen)."""
    programs = tmp_path / "local" / "Programs" / "Bionic"
    programs.mkdir(parents=True)
    (programs / "Bionic.exe").write_bytes(b"")
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    assert local_server.find_app() == str(programs / "Bionic.exe")


def test_ohne_programm_wird_nichts_gefunden(monkeypatch):
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    assert local_server.find_app() is None


# ── Hardware und Modellwahl ─────────────────────────────────────────────────

def test_eingebaute_grafik_zaehlt_nicht_als_grafikkarte():
    survey = (
        "GPU/ACCELERATORS                          VRAM\n"
        "Intel(R) UHD Graphics (Vulkan, Integrated)   15.80 GiB\n"
        "Quadro P1000 (CUDA, Discrete)   4.00 GiB\n"
    )
    assert [g.name for g in hardware_probe.parse_lms_survey(survey)] == ["Quadro P1000"]


def test_viele_prozessor_threads_machen_kein_grosses_modell_flott():
    """Früher galt Qwen 9B ab 24 Threads als alltagstauglich – ohne Grafikkarte ist es das nicht."""
    best, _ = mc.recommend(Hardware(ram_gb=64, cpu_threads=32))
    assert best.title != "Qwen 3.5 9B"
    assert mc.rate(Hardware(64, 32), mc.CATALOG[0]).est_tps == mc.rate(Hardware(64, 16), mc.CATALOG[0]).est_tps


def test_automatik_waehlt_nur_unter_vorhandenen_modellen():
    karte = Hardware(ram_gb=32, cpu_threads=16, gpus=[Gpu("Karte", 24)])
    assert mc.choose(karte, ["google/gemma-4-e2b"]) == (mc.CATALOG[0], False)
    assert mc.choose(karte, ["google/gemma-4-e2b", "qwen/qwen3.5-9b"])[0].title == "Qwen 3.5 9B"


def test_ohne_modell_wird_nur_das_standardmodell_geladen():
    karte = Hardware(ram_gb=32, cpu_threads=16, gpus=[Gpu("Karte", 24)])
    assert mc.choose(karte, []) == (mc.CATALOG[0], True)
    assert mc.choose(Hardware(ram_gb=8, cpu_threads=4), []) == (None, False)


# ── Vorgabe des Setups ──────────────────────────────────────────────────────

def _marker(model="gemma-4-e2b-it"):
    path = os.path.join(os.path.dirname(app_state._settings_path()), app_state.LOCAL_AI_SETUP_FILE)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"provider": "custom", "base_url": "http://localhost:1234/v1", "model": model}, f)
    return path


def test_vorgabe_des_setups_ueberschreibt_keinen_eingerichteten_server():
    s = app_state.AppSettings()
    s.llm_provider, s.custom_llm_base_url, s.custom_llm_model = "custom", "http://ki.firma.example:8000/v1", "mein-modell"
    path = _marker()
    assert app_state._apply_local_ai_setup(s) is False
    assert (s.custom_llm_base_url, s.custom_llm_model) == ("http://ki.firma.example:8000/v1", "mein-modell")
    assert not os.path.exists(path)                                # verbraucht ist sie trotzdem


def test_vorgabe_des_setups_gilt_ohne_eigenen_server():
    s = app_state.AppSettings()
    _marker()
    assert app_state._apply_local_ai_setup(s) is True
    assert (s.llm_provider, s.custom_llm_model) == ("custom", "gemma-4-e2b-it")


# ── Einstellungen: gesperrt ist nicht defekt ────────────────────────────────

def test_gesperrte_einstellungen_werden_nicht_mit_standardwerten_ueberschrieben(monkeypatch):
    path = app_state._settings_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"hotkey_transcription": "ctrl+alt+r"}, f)
    real_open = open

    def locked(file, *a, **k):
        if os.path.abspath(str(file)) == os.path.abspath(path):
            raise PermissionError(13, "gesperrt")
        return real_open(file, *a, **k)

    with monkeypatch.context() as m:
        m.setattr("builtins.open", locked)
        s = app_state._load_settings()
    assert s.hotkey_transcription == "ctrl+shift+r"                # Standard für diese Sitzung
    assert app_state.SAVE_BLOCKED is True and not os.path.exists(path + ".defekt")
    app_state._save_settings(s)                                    # darf nichts schreiben
    assert json.load(open(path, encoding="utf-8"))["hotkey_transcription"] == "ctrl+alt+r"


def test_defekte_datei_die_sich_nicht_beiseitelegen_laesst_bleibt_unangetastet(monkeypatch):
    path = app_state._settings_path()
    with open(path, "w", encoding="utf-8") as f:
        f.write("{kaputt")
    with monkeypatch.context() as m:
        m.setattr(app_state.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("gesperrt")))
        app_state._load_settings()
        assert app_state.LOAD_PROBLEM is True and app_state.SAVE_BLOCKED is True
        assert app_state._save_settings(app_state.AppSettings()) is False      # weiterhin gesperrt
        assert open(path, encoding="utf-8").read() == "{kaputt"
    # Sperre weg: Der nächste Speicherversuch legt die defekte Datei erst beiseite.
    assert app_state._save_settings(app_state.AppSettings()) is True
    assert open(path + ".defekt", encoding="utf-8").read() == "{kaputt"
    assert app_state.SAVE_BLOCKED is False


# ── Rohtext-Sicherung ───────────────────────────────────────────────────────

def _import_workflow(monkeypatch, tmp_path):
    saved: list[str] = []
    monkeypatch.setattr(pw, "transcribe_sync", lambda *a, **k: ("Eine Stunde Besprechung.", ""))

    def save(text, name=""):
        saved.append(text)
        return str(tmp_path / "x.txt")

    monkeypatch.setattr(rw, "save_transcript", save)
    wf = pw.ProtokollWorkflow(settings=type("S", (), {"system_prompt": ""})(), language="de", custom_terms=[])
    monkeypatch.setattr(wf, "_process", lambda raw: (_ for _ in ()).throw(RuntimeError("KI-Server antwortet nicht")))
    return wf, saved


def test_datei_import_sichert_den_erkannten_text_bei_ki_fehler(monkeypatch, tmp_path):
    wf, saved = _import_workflow(monkeypatch, tmp_path)
    wf._run_import("besprechung.mp3")
    assert wf.state.phase == WorkflowPhase.ERROR
    assert saved == ["Eine Stunde Besprechung."]
    assert wf.state.error_text.startswith("Rohtext gesichert")     # vorn: das Hauptfenster kürzt


def test_textdatei_wird_nicht_noch_einmal_gesichert(monkeypatch, tmp_path):
    wf, saved = _import_workflow(monkeypatch, tmp_path)
    source = tmp_path / "mitschrift.txt"
    source.write_text("Schon ein Text.", encoding="utf-8")
    wf._run_import(str(source))
    assert wf.state.phase == WorkflowPhase.ERROR and saved == []
    assert "Rohtext" not in wf.state.error_text


def test_hinweis_nur_wenn_wirklich_gesichert(monkeypatch, tmp_path):
    wf, _ = _import_workflow(monkeypatch, tmp_path)
    monkeypatch.setattr(rw, "save_transcript", lambda text, name="": "")      # Schreiben gescheitert
    wf._run_import("besprechung.mp3")
    assert "Rohtext" not in wf.state.error_text


def test_save_transcript_meldet_misserfolg(monkeypatch, tmp_path):
    monkeypatch.setattr(transcript_store, "transcripts_dir", lambda: str(tmp_path / "gibt" / "es" / "nicht"))
    assert transcript_store.save_transcript("Text") == ""


# ── Notiz-Entwurf ───────────────────────────────────────────────────────────

def test_beschaedigter_entwurf_wird_so_weit_wie_moeglich_gelesen():
    with open(note_service.draft_path(), "wb") as f:
        f.write("Einkauf: Brot, Käse ".encode("utf-8") + b"\xf0\x9f")     # halbes Emoji am Ende
    assert note_service.load_draft().startswith("Einkauf: Brot, Käse")


def test_entwurf_bleibt_wenn_das_schreiben_scheitert(monkeypatch):
    note_service.save_draft("alter Entwurf")
    with monkeypatch.context() as m:
        m.setattr(note_service.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("Platte voll")))
        note_service.save_draft("neuer Entwurf")
    assert note_service.load_draft() == "alter Entwurf"


# ── Tastenkürzel ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("combo", ["+", "ctrl+shift+", "strg + umschalt", "r", "ctrl+f5"])
def test_unbrauchbare_kuerzel_werden_beanstandet(combo):
    assert HotkeyService.problem(combo)


@pytest.mark.parametrize("combo", ["", "ctrl+shift+r", "Strg + Umschalt + N", "alt+1"])
def test_brauchbare_kuerzel_und_leeres_feld_sind_in_ordnung(combo):
    assert HotkeyService.problem(combo) is None


def test_eigene_belegung_gewinnt_gegen_das_neue_kuerzel_der_notiz(monkeypatch):
    from features.workflows.base_workflow import WorkflowType
    state = app_state.AppState()
    state.settings.hotkey_emoji_text = "ctrl+shift+n"              # so hatte es der Nutzer vor 2.2.0
    started: list[WorkflowType] = []
    monkeypatch.setattr(state, "_hotkey_press", started.append)
    state._rebind_hotkeys()
    press, _ = state.hotkey_service._bindings[HotkeyService._parse("ctrl+shift+n")]
    press()
    assert started == [WorkflowType.EMOJI_TEXT]


# ── Einzelinstanz ───────────────────────────────────────────────────────────

def test_zweitstart_vor_dem_fensteraufbau_wird_nachgeholt():
    """Autostart plus Klick im Startmenü: Der zweite Start kommt, bevor das Fenster steht."""
    tag = uuid.uuid4().hex
    mutex, event = f"Local\\Blitzdiktat-Test-{tag}", f"Local\\Blitzdiktat-Test-Zeigen-{tag}"
    shown = threading.Event()
    assert single_instance.acquire(mutex, event) is True
    assert single_instance.acquire(mutex, event) is False          # zweiter Start – noch wartet niemand
    single_instance.on_second_start(shown.set, event)
    assert shown.wait(3), "der frühe Zweitstart ging verloren"


def test_mutex_fehler_sperrt_den_nutzer_nicht_aus():
    assert single_instance.acquire("Ungültig\\\\Name\\\\Mit\\\\Schrägstrichen", f"Local\\Blitzdiktat-Test-{uuid.uuid4().hex}") is True
