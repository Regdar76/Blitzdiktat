# Copyright (c) 2026 Thorben Meier. MIT License.
"""Notiz-Fenster als E-Mail-Lektor: Korrigieren, Ton, Änderungen anzeigen, E-Mail schreiben."""

import time
from types import SimpleNamespace

import pytest

import app_state
from services import llm_service, note_service, paste_service

ctk = pytest.importorskip("customtkinter")


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr(paste_service, "copy_to_clipboard", lambda text: pytest.fail("Test setzt eigene Attrappe"))
    monkeypatch.setattr(llm_service, "config_problem", lambda: None)


@pytest.fixture
def root():
    try:
        r = ctk.CTk()
    except Exception as e:
        pytest.skip(f"keine Oberfläche: {e}")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def win(root):
    from features.ui.notiz_window import NotizWindow
    state = SimpleNamespace(
        settings=app_state.AppSettings(), active_workflow=None,
        capture_target_window=lambda: None, start_workflow=lambda t: None, stop_workflow=lambda: None,
    )
    w = NotizWindow(root, state)
    yield w
    w.destroy()


def wait_idle(root, win, seconds=5):
    end = time.time() + seconds
    while win._busy and time.time() < end:
        root.update()
        time.sleep(0.03)
    root.update()


def marked(win) -> list[str]:
    from features.ui.notiz_window import _MARK_TAG
    ranges = win._text._textbox.tag_ranges(_MARK_TAG)
    return [win._text.get(ranges[i], ranges[i + 1]) for i in range(0, len(ranges), 2)]


def status(win) -> str:
    return win._status.cget("text")


# ── Korrigieren und Änderungen ──────────────────────────────────────────────

def test_korrigieren_markiert_die_geaenderten_stellen(root, win, monkeypatch):
    async def fake(text):
        return text.replace("fragen ob", "fragen, ob").replace("zeit", "Zeit")

    monkeypatch.setattr(llm_service, "proofread", fake)
    win.set_text("Hallo 😊 Peter,\nich wollte fragen ob du zeit hast.")
    win._transform("proofread")
    wait_idle(root, win)
    assert win.get_text() == "Hallo 😊 Peter,\nich wollte fragen, ob du Zeit hast."
    assert marked(win) == [",", "Zeit"]                          # auch hinter einem Emoji an der richtigen Stelle
    assert "2 Stellen geändert" in status(win)
    assert [(c.old, c.new) for c in win._changes] == [("", ","), ("zeit", "Zeit")]


def test_korrigieren_einer_markierung_markiert_relativ_zur_auswahl(root, win, monkeypatch):
    async def fake(text):
        return text.replace("zeit", "Zeit")

    monkeypatch.setattr(llm_service, "proofread", fake)
    win.set_text("Erste zeile bleibt.\nHast du zeit?")
    win._text.tag_add("sel", "2.0", "2.13")
    win._transform("proofread")
    wait_idle(root, win)
    assert win.get_text() == "Erste zeile bleibt.\nHast du Zeit?"
    assert marked(win) == ["Zeit"]


def test_nichts_zu_korrigieren_wird_gesagt(root, win, monkeypatch):
    async def fake(text):
        return text

    monkeypatch.setattr(llm_service, "proofread", fake)
    win.set_text("Alles richtig.")
    win._transform("proofread")
    wait_idle(root, win)
    assert "Nichts zu ändern" in status(win) and marked(win) == [] and win._changes == []


def test_korrektur_die_den_text_beantwortet_wird_als_verdaechtig_gemeldet(root, win, monkeypatch):
    async def fake(text):
        return "Ja, morgen um zehn passt mir sehr gut. Bis dann!"

    monkeypatch.setattr(llm_service, "proofread", fake)
    win.set_text("Hast du morgen um zehn zeit für ein kurzes Gespräch?")
    win._transform("proofread")
    wait_idle(root, win)
    assert "weicht stark" in status(win) and marked(win) == []
    win._undo()
    assert win.get_text() == "Hast du morgen um zehn zeit für ein kurzes Gespräch?"


def test_markierungen_verschwinden_beim_zuruecknehmen_und_bei_neuem_text(root, win, monkeypatch):
    async def fake(text):
        return text.replace("zeit", "Zeit")

    monkeypatch.setattr(llm_service, "proofread", fake)
    win.set_text("Hast du zeit?")
    win._transform("proofread")
    wait_idle(root, win)
    assert marked(win) == ["Zeit"]
    win._undo()
    assert marked(win) == [] and win._changes == []


def test_aenderungsliste_oeffnet_nur_mit_aenderungen(root, win, monkeypatch):
    win.set_text("Text")
    win._show_changes()
    assert "Keine Änderungen" in status(win) and win._changes_window is None

    async def fake(text):
        return text.replace("zeit", "Zeit")

    monkeypatch.setattr(llm_service, "proofread", fake)
    monkeypatch.setattr(paste_service, "register_own_window", lambda hwnd: None)
    win.set_text("Hast du zeit?")
    win._transform("proofread")
    wait_idle(root, win)
    win._show_changes()
    root.update()
    assert win._changes_window is not None and win._changes_window.winfo_exists()
    win._clear_changes()
    assert win._changes_window is None and marked(win) == []


# ── Ton ─────────────────────────────────────────────────────────────────────

def test_verbessern_gibt_den_gewaehlten_ton_weiter(root, win, monkeypatch):
    seen: list[str] = []

    async def fake(text, settings, tone=""):
        seen.append(tone)
        return text + "!"

    monkeypatch.setattr(llm_service, "lektorat", fake)
    win.set_text("Hallo")
    win._transform("improve")
    wait_idle(root, win)
    win._tone_var.set("Ton: förmlich")
    win._transform("improve")
    wait_idle(root, win)
    win._tone_var.set("Ton: kurz")
    win._transform("improve")
    wait_idle(root, win)
    assert seen == ["", "formal", "short"]


def test_stark_umformulierter_text_wird_nicht_fleckig_markiert(root, win, monkeypatch):
    async def fake(text, settings, tone=""):
        return "Sehr geehrte Damen und Herren, anbei erhalten Sie die gewünschten Unterlagen."

    monkeypatch.setattr(llm_service, "lektorat", fake)
    win.set_text("hi leute hier die sachen die ihr wolltet")
    win._transform("improve")
    wait_idle(root, win)
    assert "neu formuliert" in status(win) and marked(win) == []


# ── E-Mail schreiben ────────────────────────────────────────────────────────

def test_email_aus_stichworten(root, win, monkeypatch):
    seen: list[tuple] = []

    async def fake(notes, reference="", tone="", terms=None):
        seen.append((notes, reference, tone, terms))
        return "Guten Tag,\n\nder Termin passt.\n\nMit freundlichen Grüßen"

    monkeypatch.setattr(llm_service, "write_email", fake)
    win._app.settings.text_improvement.custom_terms = ["Karstens"]
    win._tone_var.set("Ton: freundlich")
    win.set_text("termin freitag passt")
    win._transform("email")
    wait_idle(root, win)
    assert win.get_text().startswith("Guten Tag,")
    assert seen == [("termin freitag passt", "", "friendly", ["Karstens"])]
    assert "bitte lesen" in status(win)
    win._undo()
    assert win.get_text() == "termin freitag passt"


def test_antwort_auf_eine_gemerkte_email(root, win, monkeypatch):
    seen: list[tuple] = []

    async def fake(notes, reference="", tone="", terms=None):
        seen.append((notes, reference))
        return "Guten Tag Herr Meier,\n\nFreitag passt.\n\nMit freundlichen Grüßen"

    monkeypatch.setattr(llm_service, "write_email", fake)
    win.set_text("Guten Tag,\npasst Ihnen Freitag?\nGruß Meier")
    win._keep_reference()
    assert win.get_text() == "" and win._reference.startswith("Guten Tag,")
    assert "Antwort auf" in win._ref_label.cget("text") and win._ref_bar.winfo_manager() == "pack"

    win._transform("email")                                       # noch keine Stichworte
    assert "Stichworte für die Antwort" in status(win) and seen == []

    win.set_text("freitag passt")
    win._transform("email")
    wait_idle(root, win)
    assert seen == [("freitag passt", "Guten Tag,\npasst Ihnen Freitag?\nGruß Meier")]
    assert win.get_text().startswith("Guten Tag Herr Meier")


def test_gemerkte_email_laesst_sich_verwerfen_und_geht_mit_neuer_notiz(root, win):
    win.set_text("Erhaltene Mail")
    win._keep_reference()
    win._drop_reference()
    assert win._reference == "" and win._ref_bar.winfo_manager() == ""
    win.set_text("Noch eine Mail")
    win._keep_reference()
    win.set_text("Stichworte")
    win._new_note()
    assert win._reference == ""


def test_gemerkte_email_landet_nicht_im_entwurf(root, win):
    win.set_text("Vertrauliche erhaltene Mail")
    win._keep_reference()
    win._flush_save()
    assert note_service.load_draft() == ""


def test_merken_ohne_text_tut_nichts(root, win):
    win._keep_reference()
    assert win._reference == "" and "Erst die erhaltene E-Mail" in status(win)


# ── Ergebnis nicht einsetzbar ───────────────────────────────────────────────

def test_nicht_einsetzbares_ergebnis_landet_in_der_zwischenablage(root, win, monkeypatch):
    copied: list[str] = []
    monkeypatch.setattr(paste_service, "copy_to_clipboard", copied.append)
    win.set_text("Der Text wurde vorn geändert.")
    win._apply_result("Ergebnis der KI", None, before="Ursprünglicher Text.")
    assert win.get_text() == "Der Text wurde vorn geändert."
    assert copied == ["Ergebnis der KI"] and "Zwischenablage" in status(win)


def test_waehrend_der_arbeit_sind_alle_knoepfe_gesperrt(root, win):
    win._set_busy(True, "Wird korrigiert …")
    knoepfe = (win._edit_btn, win._email_btn, win._changes_btn, win._tone_menu, win._paste_btn, win._undo_btn)
    states = [b.cget("state") for b in knoepfe]
    win._set_busy(False)
    assert set(states) == {"disabled"}
    assert {b.cget("state") for b in knoepfe} == {"normal"}


def test_menue_ueberarbeiten_bietet_die_vier_ueberarbeitungen(root, win, monkeypatch):
    gewaehlt: list[str] = []
    monkeypatch.setattr(win, "_transform", gewaehlt.append)
    menu = win._edit_menu
    eintraege = [i for i in range(menu.index("end") + 1) if menu.type(i) == "command"]
    labels = [menu.entrycget(i, "label") for i in eintraege]
    for i in eintraege:
        menu.invoke(i)
    assert gewaehlt == ["proofread", "improve", "calm", "emoji"]
    assert [label.split("  –  ")[0] for label in labels] == [
        "✔  Korrigieren", "✨  Verbessern", "🔥  Beruhigen", "😊  Emojis",
    ]
