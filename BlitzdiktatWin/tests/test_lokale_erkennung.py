# Copyright (c) 2026 Thorben Meier. MIT License.
"""Lokale Erkennung: Sprechpausen-Erkennung, Statuszeile, Bündel-Angaben."""
import pathlib
from types import SimpleNamespace

import pytest

from services import local_transcription_service as lts


class FakeModel:
    def __init__(self):
        self.calls: list[dict] = []

    def transcribe(self, path, **kwargs):
        self.calls.append(kwargs)
        return iter([SimpleNamespace(text=" Guten Morgen. "), SimpleNamespace(text="Bis morgen.")]), None


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(lts, "_load_model", lambda name: fake)
    return fake


def test_erkennung_schneidet_stille_heraus(model, monkeypatch):
    monkeypatch.setattr(lts, "_vad_ready", lambda: True)
    assert lts.transcribe_local("aufnahme.wav", "medium") == "Guten Morgen. Bis morgen."
    assert model.calls[0]["vad_filter"] is True and model.calls[0]["beam_size"] == 5


def test_ohne_pausen_erkennung_wird_trotzdem_transkribiert(model, monkeypatch):
    monkeypatch.setattr(lts, "_vad_ready", lambda: False)
    assert lts.transcribe_local("aufnahme.wav", "medium") == "Guten Morgen. Bis morgen."
    assert "vad_filter" not in model.calls[0]


def test_pausen_erkennung_wird_nur_einmal_geprueft(monkeypatch):
    import faster_whisper.vad as vad

    loads: list[int] = []
    monkeypatch.setattr(lts, "_VAD_OK", None)
    monkeypatch.setattr(vad, "get_vad_model", lambda: loads.append(1))
    assert lts._vad_ready() and lts._vad_ready()
    assert loads == [1]


def test_fehlende_pausen_erkennung_ist_kein_fehler(monkeypatch):
    import faster_whisper.vad as vad

    def kaputt():
        raise RuntimeError("silero_vad_v6.onnx fehlt")

    monkeypatch.setattr(lts, "_VAD_OK", None)
    monkeypatch.setattr(vad, "get_vad_model", kaputt)
    assert lts._vad_ready() is False


def test_pausen_erkennung_ist_hier_wirklich_vorhanden(monkeypatch):
    monkeypatch.setattr(lts, "_VAD_OK", None)
    assert lts._vad_ready() is True


def test_statuszeile_nennt_den_download_wenn_das_modell_fehlt(monkeypatch):
    monkeypatch.setattr(lts, "AVAILABLE", True)
    monkeypatch.setattr(lts, "is_model_cached", lambda name: False)
    assert lts.status_text("medium") == "Modell medium wird einmalig geladen (1,5 GB) ..."
    monkeypatch.setattr(lts, "is_model_cached", lambda name: True)
    assert lts.status_text("medium") == "Wird lokal transkribiert (medium) ..."


@pytest.mark.parametrize("logisch, threads", [(None, 4), (2, 4), (4, 4), (8, 4), (12, 6), (16, 8), (64, 8)])
def test_thread_zahl_richtet_sich_nach_dem_prozessor(monkeypatch, logisch, threads):
    monkeypatch.setattr(lts.os, "cpu_count", lambda: logisch)
    assert lts._cpu_threads() == threads


def test_modell_wird_mit_der_thread_zahl_geladen(monkeypatch, tmp_path):
    seen: dict = {}

    def fake_model(name, **kwargs):
        seen.update(kwargs, name=name)
        return object()

    monkeypatch.setattr(lts, "AVAILABLE", True)
    monkeypatch.setattr(lts, "WhisperModel", fake_model, raising=False)
    monkeypatch.setattr(lts, "_CACHE", {})
    monkeypatch.setattr(lts, "cache_dir", lambda: str(tmp_path))
    monkeypatch.setattr(lts, "_cpu_threads", lambda: 6)
    lts._load_model("medium")
    assert seen == {"name": "medium", "device": "cpu", "compute_type": "int8",
                    "download_root": str(tmp_path), "cpu_threads": 6}


def test_jedes_modell_hat_eine_groessenangabe():
    assert set(lts._DOWNLOAD_SIZES) == set(lts.MODEL_NAMES)


def test_buendel_nimmt_das_modell_der_pausen_erkennung_mit():
    spec = (pathlib.Path(__file__).parent.parent / "blitzdiktat.spec").read_text(encoding="utf-8")
    assert 'collect_data_files("faster_whisper", includes=["assets/*.onnx"])' in spec
