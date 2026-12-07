# Copyright (c) 2026 Thorben Meier. MIT License.
"""Korrekturen aus der dritten Nachprüfung (2026-12-03): Setup und Einrichtung der lokalen KI."""

import hashlib
import http.client
import math
import os
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from services import (
    credentials_service, hardware_probe, llm_service, local_ai_setup as las, local_benchmark,
    local_server, model_catalog as mc,
)
from services.hardware_probe import Gpu

URL = "http://localhost:1234/v1"
HERE = os.path.dirname(__file__)


def _iss(name: str) -> str:
    return open(os.path.join(HERE, "..", name), encoding="utf-8-sig").read()


def _block(text: str, start: str, end: str) -> str:
    """Ausschnitt von ``start`` bis zum nächsten ``end`` (für Prüfungen am Setup-Skript)."""
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OneDrive", raising=False)
    monkeypatch.setattr(credentials_service, "load_api_key", lambda: None)
    monkeypatch.setattr(credentials_service, "load_custom_api_key", lambda: None)
    monkeypatch.setattr(local_server, "_last_failure", 0.0)
    monkeypatch.setattr(local_server, "_last_reason", "")
    monkeypatch.setattr(las, "_installing", False)
    las.status.state, las.status.message, las.status.progress = las.IDLE, "", None


def settings(**over):
    base = dict(local_ai_auto=True, llm_provider="custom", custom_llm_base_url=URL, custom_llm_model="")
    base.update(over)
    return SimpleNamespace(**base)


# ── Serverstart: Zeitbudget ─────────────────────────────────────────────────

def test_stufe_2_wartet_auch_wenn_stufe_1_das_zeitbudget_verbraucht_hat(monkeypatch):
    """„lms server start“ hing: Früher kam die Fehlermeldung, kaum dass LM Studio geöffnet war."""
    clock = {"t": 1000.0}
    launched: dict[str, float] = {}
    starts: list[float] = []
    monkeypatch.setattr(local_server.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(local_server.time, "sleep", lambda sec: clock.__setitem__("t", clock["t"] + sec))
    monkeypatch.setattr(local_server, "find_lms", lambda: "lms.exe")
    monkeypatch.setattr(local_server, "find_app", lambda: "LM Studio.exe")

    def start(lms, port):
        starts.append(clock["t"])
        if len(starts) == 1:
            clock["t"] += 120                  # Stufe 1 läuft in ihr Zeitlimit
        return False

    monkeypatch.setattr(local_server, "_start", start)
    monkeypatch.setattr(local_server, "_launch_app", lambda app: launched.setdefault("at", clock["t"]) > 0)
    monkeypatch.setattr(                       # LM Studio ist 10 s nach dem Öffnen erreichbar
        local_server, "is_reachable",
        lambda url, timeout=1.5: "at" in launched and clock["t"] >= launched["at"] + 10,
    )
    result = local_server.start_local_server(URL, wait=90.0, force=True)
    assert result.ok, result.reason
    assert clock["t"] - launched["at"] >= 10


def test_lms_server_start_hat_ein_zeitlimit_unter_dem_gesamtbudget(monkeypatch):
    seen: dict[str, float] = {}
    monkeypatch.setattr(
        local_server, "run_lms", lambda lms, *a, timeout=120: seen.update(timeout=timeout) or (0, ""),
    )
    assert local_server._start("lms.exe", 1234)
    assert seen["timeout"] == local_server._START_TIMEOUT < 90


def test_startversuch_der_ueber_die_frist_laeuft_zaehlt_trotzdem(monkeypatch):
    """Der letzte „lms server start“ endet erst nach der Frist – läuft der Server, ist das ein Erfolg."""
    clock = {"t": 0.0}
    up = {"v": False}
    monkeypatch.setattr(local_server.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(local_server.time, "sleep", lambda sec: clock.__setitem__("t", clock["t"] + sec))
    monkeypatch.setattr(local_server, "find_lms", lambda: None if not up.get("app") else "lms.exe")
    monkeypatch.setattr(local_server, "find_app", lambda: "LM Studio.exe")
    monkeypatch.setattr(local_server, "_launch_app", lambda app: up.update(app=True) or True)

    def start(lms, port):
        clock["t"] += 500                      # weit über jede Frist
        up["v"] = True
        return True

    monkeypatch.setattr(local_server, "_start", start)
    monkeypatch.setattr(local_server, "is_reachable", lambda url, timeout=1.5: clock["t"] > 400 and up["v"])
    assert local_server.start_local_server(URL, wait=20.0, force=True).ok


# ── Programme ausführen: hartes Zeitlimit ───────────────────────────────────

# Ein Kind, das einen Enkel hinterlässt. Der Enkel erbt die Ausgabe des Kindes und lebt 8 s.
_ENKEL = "import subprocess,sys;subprocess.Popen([sys.executable,'-c','import time;time.sleep(8)']);"


def test_programm_mit_enkelprozess_haelt_den_aufruf_nicht_fest():
    """„lms“ weckt LM Studio; erbte das die Ausgabe-Pipe, kam der Aufruf erst mit dessen Ende zurück."""
    t0 = time.monotonic()
    code, out = local_server.run_lms(sys.executable, "-c", _ENKEL + "print('fertig')", timeout=60)
    assert code == 0 and "fertig" in out
    assert time.monotonic() - t0 < 5


def test_zeitlimit_ist_hart_auch_mit_enkelprozess():
    t0 = time.monotonic()
    code, out = local_server.run_lms(sys.executable, "-c", _ENKEL + "import time;time.sleep(60)", timeout=1)
    assert (code, out) == (-1, "")
    assert time.monotonic() - t0 < 5


def test_ausgabe_fehlerausgabe_und_exit_code_kommen_an():
    code, out = local_server.run_lms(
        sys.executable, "-c", "import sys;print('aus');print('fehler', file=sys.stderr);sys.exit(3)",
    )
    assert code == 3 and "aus" in out and "fehler" in out and out.index("aus") < out.index("fehler")
    assert local_server.run_program([sys.executable, "-c", "print('ä')"], 30)[0] == 0


def test_fehlendes_programm_ist_kein_absturz(tmp_path):
    assert local_server.run_lms(str(tmp_path / "gibt-es-nicht.exe"), "ps") == (-1, "")


def test_lm_studio_installer_laeuft_ohne_pipes(monkeypatch):
    """Ohne Pipes gilt das Zeitlimit von 15 Minuten wirklich."""
    seen: dict = {}
    state = {"installed": False}
    data = b"setup"
    monkeypatch.setattr(las, "LM_STUDIO_SHA256", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(las, "_free_gb", lambda p: 500)
    monkeypatch.setattr(las, "_download_file", lambda url, dest, *a: open(dest, "wb").write(data))
    monkeypatch.setattr(local_server, "find_app", lambda: "LM Studio.exe" if state["installed"] else None)

    def fake_run(cmd, **kw):
        seen.update(kw)
        state["installed"] = True
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(las.subprocess, "run", fake_run)
    las.install_lm_studio(lambda *a: None)
    assert not seen.get("capture_output")
    assert seen["stdout"] == seen["stderr"] == subprocess.DEVNULL and seen["timeout"] == 900


# ── Abgebrochener Download ──────────────────────────────────────────────────

class _Abgebrochen:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        raise http.client.IncompleteRead(b"x" * 10, 100)


def test_abgebrochener_download_gibt_eine_klare_meldung(monkeypatch, tmp_path):
    monkeypatch.setattr(las.urllib.request, "urlopen", lambda req, timeout=0: _Abgebrochen())
    with pytest.raises(las.SetupError, match="konnte nicht geladen werden"):
        las._download_file("https://example/x.exe", str(tmp_path / "s.exe"), "0" * 64, 5, lambda *a: None)


def test_abgebrochener_download_wird_gemerkt_und_gemeldet(monkeypatch):
    """Sonst lüde jeder Programmstart die 650 MB erneut – ohne ein Wort an den Nutzer."""
    monkeypatch.setattr(las.urllib.request, "urlopen", lambda req, timeout=0: _Abgebrochen())
    monkeypatch.setattr(las, "_free_gb", lambda p: 500)
    monkeypatch.setattr(local_server, "find_app", lambda: None)
    notes: list[str] = []
    las.run(settings(), lambda: None, notes.append)
    assert las.status.state == las.FAILED and "konnte nicht geladen werden" in las.status.message
    assert len(notes) == 1 and las.install_failed_recently()


# ── Hardware: eingebaute Grafik ─────────────────────────────────────────────

_NUR_EINGEBAUT = "GPU/ACCELERATORS   VRAM\nAMD Radeon(TM) Graphics (Vulkan, Integrated)   8.00 GiB\n"


def test_hat_lm_studio_geantwortet_holt_die_registry_die_eingebaute_grafik_nicht_zurueck(monkeypatch):
    monkeypatch.setattr(hardware_probe, "_gpus_from_nvidia_smi", lambda: [])
    monkeypatch.setattr(local_server, "find_lms", lambda: "lms.exe")
    monkeypatch.setattr(hardware_probe, "_run", lambda args, timeout=20: _NUR_EINGEBAUT)
    monkeypatch.setattr(hardware_probe, "_gpus_from_registry", lambda: [Gpu("AMD Radeon(TM) Graphics", 8.0)])
    assert hardware_probe.detect().gpus == []


@pytest.mark.parametrize("lms, answer", [(None, ""), ("lms.exe", ""), ("lms.exe", "  \n")])
def test_ohne_antwort_von_lm_studio_hilft_weiter_die_registry(monkeypatch, lms, answer):
    monkeypatch.setattr(hardware_probe, "_gpus_from_nvidia_smi", lambda: [])
    monkeypatch.setattr(local_server, "find_lms", lambda: lms)
    monkeypatch.setattr(hardware_probe, "_run", lambda args, timeout=20: answer)
    monkeypatch.setattr(hardware_probe, "_gpus_from_registry", lambda: [Gpu("Radeon RX 7800 XT", 16.0)])
    assert [g.name for g in hardware_probe.detect().gpus] == ["Radeon RX 7800 XT"]


def test_grafikkarte_laut_lm_studio_gilt(monkeypatch):
    monkeypatch.setattr(hardware_probe, "_gpus_from_nvidia_smi", lambda: [])
    monkeypatch.setattr(local_server, "find_lms", lambda: "lms.exe")
    monkeypatch.setattr(
        hardware_probe, "_run", lambda args, timeout=20: _NUR_EINGEBAUT + "Radeon RX 7800 XT (Vulkan, Discrete)   16.00 GiB\n",
    )
    monkeypatch.setattr(hardware_probe, "_gpus_from_registry", lambda: pytest.fail("Registry darf nicht gefragt werden"))
    assert [g.name for g in hardware_probe.detect().gpus] == ["Radeon RX 7800 XT"]


# ── Schnittstelle für den Programmstart: echte Ersteinrichtung oder nur Serverstart? ──

def _world(monkeypatch, models, lm_studio=True):
    state = {"lm_studio": lm_studio, "models": list(models), "calls": []}
    monkeypatch.setattr(local_server, "find_app", lambda: "LM Studio.exe" if state["lm_studio"] else None)
    monkeypatch.setattr(local_server, "find_lms", lambda: "lms.exe")
    monkeypatch.setattr(local_server, "start_local_server", lambda url, wait=90.0, force=False: local_server.StartResult(True))
    monkeypatch.setattr(local_server, "ensure_model_loaded", lambda url, m: True)
    monkeypatch.setattr(hardware_probe, "detect", lambda: hardware_probe.Hardware(ram_gb=32, cpu_threads=16))
    monkeypatch.setattr(llm_service, "list_models", lambda *a, **k: list(state["models"]))
    monkeypatch.setattr(las, "_free_gb", lambda p: 500.0)
    monkeypatch.setattr(las, "_partial_bytes", lambda: 0)

    def install(progress):
        state["calls"].append("install")
        state["lm_studio"] = True

    def download(model, url, progress):
        state["calls"].append("download")
        state["models"].append(model.key)
        return True, "ok"

    monkeypatch.setattr(las, "install_lm_studio", install)
    monkeypatch.setattr(local_benchmark, "download", download)
    return state


def _watch_run(s):
    seen: list[bool] = []
    listener = lambda st: seen.append(las.is_installing())
    las.subscribe(listener)
    try:
        las.run(s, lambda: None, lambda m: None)
    finally:
        las._listeners.remove(listener)
    return seen


def test_gewoehnlicher_start_gilt_nicht_als_installation(monkeypatch):
    """Server starten und Modell laden: is_working ja, is_installing nie."""
    _world(monkeypatch, ["google/gemma-4-e2b"])
    seen = _watch_run(settings(custom_llm_model="google/gemma-4-e2b"))
    assert las.status.state == las.READY and seen and not any(seen)
    assert not las.is_installing()


def test_fehlendes_lm_studio_gilt_als_installation_bis_zum_ende(monkeypatch):
    state = _world(monkeypatch, ["google/gemma-4-e2b"], lm_studio=False)
    seen = _watch_run(settings(custom_llm_model="google/gemma-4-e2b"))
    assert state["calls"] == ["install"] and las.status.state == las.READY
    # erst die Prüfung, dann Installation, Serverstart und Laden des Modells, zuletzt: fertig
    assert seen[0] is False and len(seen) >= 4 and all(seen[1:-1]) and seen[-1] is False
    assert not las.is_installing()


def test_fehlendes_modell_gilt_ab_dem_download_als_installation(monkeypatch):
    state = _world(monkeypatch, [])
    seen = _watch_run(settings())
    assert state["calls"] == ["download"] and las.status.state == las.READY
    assert seen[0] is False and True in seen and seen[-1] is False


def test_nach_einem_fehler_gilt_nichts_mehr_als_installation(monkeypatch):
    _world(monkeypatch, [], lm_studio=False)
    monkeypatch.setattr(las, "install_lm_studio", lambda progress: (_ for _ in ()).throw(las.SetupError("kein Netz")))
    las.run(settings(), lambda: None, lambda m: None)
    assert las.status.state == las.FAILED and not las.is_installing() and las._installing is False


def test_download_pending_sagt_ob_eine_echte_ersteinrichtung_ansteht(monkeypatch, tmp_path):
    present = {"app": False}
    monkeypatch.setattr(local_server, "find_app", lambda: "LM Studio.exe" if present["app"] else None)
    assert las.download_pending(settings()) is True                # LM Studio fehlt
    present["app"] = True
    assert las.download_pending(settings()) is True                # kein Sprachmodell auf der Platte
    folder = tmp_path / ".lmstudio" / "models" / "lmstudio-community" / "gemma-4-E2B-it-GGUF"
    folder.mkdir(parents=True)
    (folder / "gemma-4-E2B-it-Q4_K_M.gguf").write_bytes(b"")
    assert las.download_pending(settings()) is False               # alles da: nur Server und Modell
    present["app"] = False
    assert las.download_pending(settings(local_ai_auto=False)) is False       # Einrichtung gar nicht nötig
    assert las.download_pending(settings(custom_llm_base_url="http://localhost:11434/v1")) is False


# ── Setup-Skripte: Abgleich mit der App ─────────────────────────────────────

def test_setup_sucht_lm_studio_an_denselben_orten_wie_die_app(monkeypatch):
    """Sonst installiert das Setup ein zweites LM Studio neben eines, das die App längst kennt."""
    iss = _iss("installer_lokale_ki.iss")
    assert re.findall(r"AppExists\(Base, '([^']*)', '([^']*)'\)", iss) == list(local_server._APP_LOCATIONS)
    bases = re.findall(r"LMStudioIn\(ExpandConstant\('([^']*)'\)\)", _block(iss, "function LMStudioInstalled", "\nend;"))
    assert sorted(bases) == sorted([r"{localappdata}\Programs", "{commonpf64}", "{commonpf32}"])
    # ... und das sind die drei Ordner der App: LOCALAPPDATA\Programs, Program Files, Program Files (x86).
    monkeypatch.setenv("LOCALAPPDATA", r"X:\local")
    monkeypatch.setenv("ProgramFiles", r"X:\pf64")
    monkeypatch.setenv("ProgramFiles(x86)", r"X:\pf32")
    assert local_server._program_dirs() == [r"X:\local\Programs", r"X:\pf64", r"X:\pf32"]


def test_setup_und_app_verlangen_denselben_arbeitsspeicher_fuer_das_standardmodell():
    """Das Setup lädt das Modell nicht auf einen Rechner, auf den die App es selbst nie lüde."""
    iss = _iss("installer_lokale_ki.iss")
    setup_mb = int(re.search(r'#define LocalAiMinRamMB\s+"(\d+)"', iss).group(1))
    standard = mc.CATALOG[0]
    assert setup_mb == math.ceil((standard.ram_gb + mc.RAM_RESERVE_GB) * 1024)
    just_enough = hardware_probe.Hardware(ram_gb=setup_mb / 1024, cpu_threads=8)
    too_little = hardware_probe.Hardware(ram_gb=(setup_mb - 1) / 1024, cpu_threads=8)
    assert mc.choose(just_enough, []) == (standard, True) and mc.choose(too_little, []) == (None, False)
    wizard = _block(iss, "procedure InitializeWizard", "\nend;")
    assert "if NeedGemma() then" in wizard and "{#LocalAiMinRamMB}" in wizard     # vorhandenes Modell: keine Schwelle


def test_platzbedarf_richtet_sich_nach_dem_was_fehlt():
    iss = _iss("installer_lokale_ki.iss")
    need = _block(iss, "function LocalAiNeededFreeGB", "\nend;")
    both, gemma, lm = (int(re.search(r'#define %s\s+"(\d+)"' % name, iss).group(1))
                       for name in ("LocalAiMinFreeGB", "LocalAiMinFreeGemmaGB", "LocalAiMinFreeLMStudioGB"))
    assert both > gemma > lm > 0 and "Result := 0" in need            # nichts zu laden: keine Schwelle
    wizard = _block(iss, "procedure InitializeWizard", "\nend;")
    assert "(LocalAiNeedGB > 0)" in wizard and "{#LocalAiMinFreeGB}" not in wizard


def test_deinstallation_loescht_das_modell_nie_ungefragt_und_nie_den_ganzen_ordner():
    iss = _iss("installer_lokale_ki.iss")
    assert "DelTree(GemmaDir" not in iss
    remove = _block(iss, "procedure RemoveLocalAi", "\nend;")
    asked = remove.index("Keep := UninstallSilent();")
    assert "SuppressibleMsgBox(Question" in remove and "MB_DEFBUTTON2" in remove
    for destructive in ("DelTree(", "RemoveGemmaFile();", "taskkill"):
        assert remove.index(destructive) > asked, destructive
    gemma = _block(iss, "procedure RemoveGemmaFile", "\nend;")
    assert "DeleteFile(GemmaPath)" in gemma and "RemoveDir(GemmaDir)" in gemma and "DelTree" not in gemma


def test_stille_deinstallation_fragt_nicht_nach_den_daten_und_beendet_blitzdiktat_zuerst():
    iss = _iss("installer.iss")
    uninstall = iss[iss.index("procedure CurUninstallStepChanged"):]
    post = uninstall[uninstall.index("usPostUninstall"):]
    assert post.index("if UninstallSilent() then") < post.index("MsgBox(")
    first = uninstall[:uninstall.index("usPostUninstall")]
    assert first.index("taskkill.exe") < first.index("RemoveLocalAi();")


def test_setup_erkennt_die_alte_installation_fuer_alle_benutzer():
    iss = _iss("installer.iss")
    init = _block(iss, "function InitializeSetup", "\nend;")
    assert "FindAllUsersInstall(HKLM32)" in init and "FindAllUsersInstall(HKLM64)" in init
    assert "WasInstalled := UserInstalled or AllUsersInstalled;" in init
    assert init.index("ConfirmAllUsersInstall()") < init.index("taskkill.exe")     # erst fragen, dann beenden
    confirm = _block(iss, "function ConfirmAllUsersInstall", "\nend;")
    assert confirm.index("if WizardSilent() then") < confirm.index("SuppressibleTaskDialogMsgBox(")
    # Die alte Version wird nie von hier aus deinstalliert (ihre Daten-Frage hat die Vorgabe "Ja").
    assert "UninstallString" not in iss and "unins0" not in iss
    skip = _block(iss, "procedure SkipLocalAiOnAllUsersUpdate", "\nend;")
    assert "if AllUsersOnly then" in skip and "SkipLocalAi();" in skip and "<event('InitializeWizard')>" in iss
    assert "Check: WriteAutostart" in iss


def test_weggelassene_lokale_ki_wird_auch_ohne_die_abwahl_der_aufgabe_nicht_geladen():
    """Zu wenig Platz, zu wenig Arbeitsspeicher, Update von der Installation für alle Benutzer:
    Download und Einrichtung hängen an LocalAiSelected, nicht allein an der Aufgabe."""
    iss = _iss("installer_lokale_ki.iss")
    skip = _block(iss, "procedure SkipLocalAi", "\nend;")
    assert "LocalAiSkipped := True;" in skip and "WizardSelectTasks('!localai');" in skip
    assert "if LocalAiSkipped then" in _block(iss, "function LocalAiSelected", "\nend;")
    assert iss.count("WizardIsTaskSelected('localai')") == 1         # nur noch in LocalAiSelected
    for name in ("function PrepareToInstall", "function LocalAiReadyText", "procedure CurStepChanged"):
        assert "LocalAiSelected()" in _block(iss, name, "\nend;"), name
    assert _block(iss, "procedure InitializeWizard", "\nend;").count("SkipLocalAi();") == 2


@pytest.mark.parametrize("name", ["installer.iss", "installer_lokale_ki.iss"])
def test_keine_code_zeile_beginnt_mit_einer_eckigen_klammer(name):
    """Inno Setup hält jede solche Zeile für einen Abschnitt („Invalid section tag“)."""
    for line in _iss(name).splitlines():
        if line.startswith("["):
            assert re.fullmatch(r"\[[A-Za-z]+\]\s*", line), line


def test_baustein_lokale_ki_behaelt_sein_bom():
    with open(os.path.join(HERE, "..", "installer_lokale_ki.iss"), "rb") as f:
        assert f.read(3) == b"\xef\xbb\xbf"
