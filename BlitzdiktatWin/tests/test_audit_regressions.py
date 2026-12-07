# Copyright (c) 2026 Thorben Meier. MIT License.
from datetime import datetime
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import numpy as np
import pytest
import win32api
import win32con
import win32gui

import app_state
from features.workflows import protokoll_workflow, recording_workflow
from features.workflows.base_workflow import WorkflowPhase, WorkflowType
from features.workflows.protokoll_workflow import ProtokollWorkflow, read_text_file
from services import paste_service, transcript_store


@pytest.fixture
def local_app(monkeypatch):
    state = app_state.AppState()
    monkeypatch.setattr(app_state.AppState, "is_configured", property(lambda self: True))
    monkeypatch.setattr(state, "setup_busy", lambda: None)
    monkeypatch.setattr(app_state, "find_device_index", lambda _: None)
    monkeypatch.setattr("services.audio_recorder.sd.InputStream", Mock())
    return state


def test_rejected_hotkey_does_not_redirect_pending_output(monkeypatch, local_app):
    state = local_app
    pasted = []
    output = Event()
    refused = Event()
    state.subscribe(lambda _: refused.set() if state.notification else None)

    def paste(hwnd, text):
        pasted.append((hwnd, text))
        output.set()

    monkeypatch.setattr(paste_service, "paste_to_window", paste)
    monkeypatch.setattr(paste_service, "get_foreground_hwnd", lambda: 202)
    state.start_workflow(WorkflowType.TRANSCRIPTION, target_hwnd=101)
    wf = state.active_workflow
    wf._set_phase(WorkflowPhase.PROCESSING)
    state._hotkey_press(WorkflowType.TRANSCRIPTION)
    assert refused.wait(3)
    wf._emit_output("Text für A")
    assert output.wait(3)
    assert pasted == [(101, "Text für A")]
    state.reset_workflow()


def test_completed_wav_survives_next_workflow(local_app):
    state = local_app
    state.start_workflow(WorkflowType.TRANSCRIPTION, target_hwnd=0)
    wf = state.active_workflow
    wf._recorder._on_audio(np.zeros((1600, 1), dtype=np.float32), 1600)
    wf._recorder.stop_recording()
    wav = Path(wf._recorder.recording_path)
    assert wav.exists()
    wf._set_phase(WorkflowPhase.DONE)

    state.start_workflow(WorkflowType.TRANSCRIPTION, target_hwnd=0)
    state.reset_workflow()
    assert wav.exists()
    assert wav.stat().st_size > 44


def test_minutes_exports_are_unique_and_paired_within_one_second(monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 7, 11, 0, 0, tzinfo=tz)

    monkeypatch.setattr(transcript_store.datetime, "datetime", FixedClock)
    transcript_store.save_protocol_result("Erster Inhalt", "Protokoll")
    transcript_store.save_protocol_result("Zweiter Inhalt", "Protokoll")

    folder = Path(transcript_store.transcripts_dir())
    files = sorted(folder.glob("*.txt"))
    assert len(files) == 2
    assert {p.read_text(encoding="utf-8").splitlines()[-1] for p in files} == {
        "Erster Inhalt", "Zweiter Inhalt",
    }
    for txt in files:
        pdf = folder / txt.name.replace("blitzdiktat_", "protokoll_").replace(".txt", ".pdf")
        assert pdf.read_bytes().startswith(b"%PDF-")


@pytest.mark.parametrize("old,new", [("abcdefghij", "kurz"), ("abcd", "neue")])
def test_replace_selection_in_native_edit_uses_one_paste(monkeypatch, old, new):
    hwnd = win32gui.CreateWindowEx(
        0, "EDIT", old, win32con.WS_POPUP | win32con.ES_MULTILINE,
        0, 0, 100, 30, 0, 0, win32api.GetModuleHandle(None), None,
    )
    try:
        win32gui.SendMessage(hwnd, win32con.EM_SETSEL, 0, len(old))
        monkeypatch.setattr(paste_service, "_get_focused_child", lambda _: hwnd)
        monkeypatch.setattr(paste_service, "_write_clipboard", lambda _: True)
        fallback = Mock()
        monkeypatch.setattr(paste_service, "_attach_focus_paste", fallback)
        paste_service.paste_to_window(hwnd, new)
        assert win32gui.GetWindowText(hwnd) == new
        fallback.assert_not_called()
    finally:
        win32gui.DestroyWindow(hwnd)


def test_failed_clipboard_write_does_not_send_ctrl_v(monkeypatch):
    monkeypatch.setattr(paste_service, "_user32", Mock())
    monkeypatch.setattr(paste_service, "_get_focused_child", lambda _: 0)
    monkeypatch.setattr(paste_service, "_write_clipboard", lambda _: False)
    fallback = Mock()
    monkeypatch.setattr(paste_service, "_attach_focus_paste", fallback)
    paste_service.paste_to_window(101, "neu")
    fallback.assert_not_called()


@pytest.mark.parametrize("source", ["recording", "import"])
def test_silence_never_reaches_minutes_model(monkeypatch, source):
    service = recording_workflow if source == "recording" else protokoll_workflow
    monkeypatch.setattr(service, "transcribe_sync", lambda *args: ("  ", ""))
    wf = ProtokollWorkflow(None)
    wf._process = Mock()
    if source == "recording":
        wf._recorder._recording_path = "still.wav"
        wf._run()
    else:
        wf._run_import("still.wav")
    assert wf.state.phase == WorkflowPhase.ERROR
    assert wf.state.error_text == "Keine Sprache erkannt."
    wf._process.assert_not_called()


@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig", "cp1252"])
def test_windows_text_import_reads_unicode(tmp_path, encoding):
    path = tmp_path / "meeting.txt"
    path.write_bytes("Prüfung der Fläche\r\nNächste Schritte".encode(encoding))
    assert read_text_file(str(path)) == "Prüfung der Fläche\nNächste Schritte"
