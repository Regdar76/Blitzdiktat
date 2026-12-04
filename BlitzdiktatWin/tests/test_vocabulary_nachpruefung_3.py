# Copyright (c) 2026 Thorben Meier. MIT License.
"""Dritte Nachprüfung des Vokabulars (2026-12-03): apply() darf den Text nie schlechter machen.

Jeder Abschnitt gehört zu einem Befund der Prüfung (A1–A18). Jeder Test war vor der
Behebung rot. Am Ende steht ein Test über viele Beispiele, dass zweimaliges Anwenden nichts
mehr ändert – die Workflows rufen apply() je Diktat zweimal auf.
"""

import json
import os
import random
import threading
import time

import pytest

from services import vocabulary_service as v


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(v, "_RETRY_WAIT", 0)


def vocab(*lines):
    v.save_user_list(list(lines))


def stable(text, **kwargs):
    """apply() – und die Zusicherung, dass ein zweiter Durchlauf nichts mehr ändert."""
    once = v.apply(text, **kwargs)
    assert v.apply(once, **kwargs) == once, f"nicht stabil: {text!r} -> {once!r} -> {v.apply(once, **kwargs)!r}"
    return once


# ── A1: Genitiv-Regel verdoppelt nichts mehr ────────────────────────────────

@pytest.mark.parametrize("zeile, text", [
    ("Server -> KI Server", "Die Leistung des Servers reicht."),      # wurde "KI KI Servers"
    ("Meier -> Thorben Meier", "Das ist Meiers Laptop."),             # wurde "Thorben Thorben Meiers"
    ("Meier -> Thorben Meier", "Das ist Thorben Meiers Laptop."),
    ("Andrea -> Andrea B.", "Andreas kommt später."),                 # wurde "Andrea B.s"
    ("Abteilung -> Abt.", "Der Abteilungs-Leiter kommt."),            # wurde "Abt.s-Leiter"
])
def test_a1_genitiv_nur_bei_einem_einzelnen_wort_als_richtige_form(zeile, text):
    vocab(zeile)
    assert stable(text) == text


def test_a1_genitiv_bei_namen_und_mehrzahl_bei_begriffen_bleiben():
    vocab("Torben -> Thorben", "Email -> E-Mail", "Server -> KI-Server")
    assert stable("Das ist Torbens Laptop.") == "Das ist Thorbens Laptop."
    assert stable("Zwei Emails von den Servers.") == "Zwei E-Mails von den KI-Servers."   # nicht "KI-KI-Servers"


def test_a1_im_ablauf_eines_diktats(monkeypatch):
    from features.workflows import recording_workflow as rw
    from features.workflows.base_workflow import WorkflowType
    vocab("Server -> KI Server")
    monkeypatch.setattr(rw, "transcribe_sync", lambda *a, **k: ("Die Leistung des Servers und der Server.", ""))
    wf = rw.RecordingWorkflow(WorkflowType.TRANSCRIPTION, custom_terms=[])
    wf._recorder = type("R", (), {"recording_path": "x.wav", "error_message": "", "discard_recording": lambda s: None})()
    out: list[str] = []
    wf.on_output = out.append
    wf._run()
    assert out == ["Die Leistung des Servers und der KI Server."]


# ── A2: unscharfer Abgleich lässt normale Wörter in Ruhe ────────────────────

@pytest.mark.parametrize("begriff, text", [
    ("College", "Mein Kollege kommt morgen."),
    ("Craft", "Die Kraft reicht nicht aus."),
    ("Kraft", "Wir trinken ein Craft Beer."),
    ("Click", "Ein Klick genügt."),
    ("Camera", "Die Kamera und die Kameras sind neu."),
    ("Credit", "Der Kredit ist bewilligt."),
    ("Canal", "Der Kanal ist voll."),
    ("Curve", "Die Kurve ist eng."),
    ("Canon", "Der Kanon der Literatur."),
    ("Style", "Verschiedene Stile der Architektur."),
    ("Thaler", "Ein Taler für deine Gedanken."),
    ("Graphen", "Die Grafen von Holstein."),
    ("Freytag", "Am Freitag und Freitags ist frei."),
    ("Kayser", "Der Kaiser kommt."),
    ("Theile", "Die Teile sind da."),
    ("Demuth", "In aller Demut."),
    ("Steyn", "Der Stein und die Steins."),
    ("Meyne", "Meine Damen und Herren"),
    ("Fasen", "In drei Phasen bauen wir."),
])
def test_a2_alltagswoerter_werden_nicht_angeglichen(begriff, text):
    vocab(begriff)
    assert stable(text) == text
    assert stable(text, own_terms=[begriff]) == text


@pytest.mark.parametrize("begriff, gehoert, erwartet", [
    ("Thorben", "Hier ist Torben.", "Hier ist Thorben."),             # der Anlass des Ganzen
    ("Thorben", "Torbens Laptop", "Thorbens Laptop"),
    ("Stephan", "mit Stefan", "mit Stephan"),
    ("Meier", "Herr Meyer und Frau Meyers Hund", "Herr Meier und Frau Meiers Hund"),
    ("Meyer", "Herr Meier", "Herr Meyer"),
    ("Kathrin", "Frau Katrin", "Frau Kathrin"),
    ("Günther", "Herr Günter", "Herr Günther"),
])
def test_a2_namen_werden_weiter_angeglichen(begriff, gehoert, erwartet):
    vocab(begriff)
    assert stable(gehoert) == erwartet


def test_a2_wer_wirklich_so_heisst_traegt_die_ersetzung_ein():
    vocab("Kayser")
    assert stable("Herr Kaiser ruft an.") == "Herr Kaiser ruft an."
    vocab("Kaiser -> Kayser")
    assert stable("Herr Kaiser ruft an.") == "Herr Kayser ruft an."


def test_a2_beide_schreibweisen_in_der_liste_heisst_nicht_raten():
    vocab("Sophie", "Sofie")
    assert stable("Sophie und Sofie") == "Sophie und Sofie"


# ── A3: mehrteilige Begriffe nur bei mindestens einem Trennzeichen ──────────

@pytest.mark.parametrize("begriff, text", [
    ("D-A-CH", "Das Dach ist undicht."),
    ("Vor-Ort", "Er wohnt in einem Vorort von Kiel."),
    ("zu Hause", "Das ist mein Zuhause."),
    ("so dass", "Es regnet, sodass wir bleiben."),
    ("Im Port", "Der Import läuft."),
    ("A-B", "Ab morgen gilt das."),
    ("Co-Pilot", "Microsoft Copilot hilft."),
    ("E-Mail", "Die Emails und eine Email."),
])
def test_a3_zusammengeschriebenes_bleibt(begriff, text):
    vocab(begriff)
    assert stable(text) == text


def test_a3_trennung_wird_weiter_angeglichen():
    vocab("Online-KI", "Vor-Ort", "Thorben Meier")
    assert stable("Die online KI beim vor Ort Termin mit Thorben-Meier.") == \
        "Die Online-KI beim Vor-Ort Termin mit Thorben Meier."


# ── A4: gleichzeitiger Zugriff ──────────────────────────────────────────────

def test_a4_lernen_und_diktieren_gleichzeitig_verlieren_nichts():
    eigene = [f"Eigen{chr(97 + i)}x" for i in range(10)] + ["Thorben"]
    vocab(*eigene)
    stop = threading.Event()
    falsch: list[str] = []

    def diktat():
        while not stop.is_set():
            got = v.apply("Hier ist Torben.")
            if got != "Hier ist Thorben.":
                falsch.append(got)

    def lernen(nr: int):
        for j in range(15):
            v.add_terms([f"Lern{chr(97 + nr)}q{chr(97 + j)}z"])

    leser = [threading.Thread(target=diktat) for _ in range(2)]
    lerner = [threading.Thread(target=lernen, args=(n,)) for n in range(3)]
    for t in leser + lerner:
        t.start()
    for t in lerner:
        t.join()
    stop.set()
    for t in leser:
        t.join()

    terms, auto = v.get_learned_terms(), v.get_auto_terms()
    gelernt = [t for t in terms if t.startswith("Lern")]
    assert falsch == []                                           # nie ein "leeres" Vokabular gelesen
    assert [t for t in eigene if t not in terms] == []            # nichts Bestätigtes verloren
    assert len(gelernt) == 45                                     # nichts Gelerntes verloren
    assert [t for t in gelernt if t.lower() not in auto] == []    # nichts still bestätigt
    assert [t for t in eigene if t.lower() in auto] == []         # nichts still entwertet
    assert [f for f in os.listdir(v._folder()) if f.endswith(".tmp")] == []


def test_a4_speichern_und_lernen_gleichzeitig():
    zeilen = ["Thorben", "Karstens", "Torben -> Thorben"]
    vocab(*zeilen, "Quatsch")
    los = threading.Barrier(2)

    def lernen():
        los.wait()
        for j in range(30):
            v.add_terms([f"Lernv{chr(97 + j)}w"])

    def speichern():
        los.wait()
        for _ in range(10):
            v.save_user_list(zeilen)

    a, b = threading.Thread(target=lernen), threading.Thread(target=speichern)
    a.start(); b.start(); a.join(); b.join()
    terms, auto = v.get_learned_terms(), v.get_auto_terms()
    assert "Thorben" in terms and "Karstens" in terms and "Quatsch" not in terms
    assert v.get_corrections() == {"torben": "Thorben"}
    assert "thorben" not in auto and "karstens" not in auto
    assert [t for t in terms if t.startswith("Lernv") and t.lower() not in auto] == []


def test_a4_gesperrte_datei_wird_nicht_mit_leer_ueberschrieben(monkeypatch):
    vocab("Thorben", "Karstens")
    echtes_read = v._read
    with monkeypatch.context() as m:
        m.setattr(v, "_read", lambda path, kind: (v._LOCKED, None) if path == v._vocab_path() else echtes_read(path, kind))
        v.add_terms(["Neu"])
    assert v.get_learned_terms() == ["Thorben", "Karstens"]       # vorher: nur noch ["Neu"]


def test_a4_merkdatei_wird_vor_dem_vokabular_geschrieben(monkeypatch):
    """Bricht es zwischen den beiden Dateien ab, ist Neues unbestätigt – nicht bestätigt."""
    vocab("Thorben")
    reihenfolge: list[str] = []
    echtes_replace = os.replace

    def replace(src, dst):
        reihenfolge.append(os.path.basename(dst))
        if os.path.basename(dst) == "vocabulary.json":
            raise PermissionError(13, "gesperrt")
        return echtes_replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(v.os, "replace", replace)
        v.add_terms(["Petersen"])                                 # keine Ausnahme: Lernen ist Beiwerk
    assert reihenfolge[0] == "vocabulary_auto.json"
    assert v.get_learned_terms() == ["Thorben"] and "petersen" in v.get_auto_terms()
    assert "thorben" not in v.get_auto_terms()
    assert [f for f in os.listdir(v._folder()) if f.endswith(".tmp")] == []


def test_a4_kurz_gesperrt_wird_wiederholt(monkeypatch):
    versuche = {"n": 0}
    echtes_replace = os.replace

    def replace(src, dst):
        versuche["n"] += 1
        if versuche["n"] <= 2:
            raise PermissionError(13, "Virenscanner")
        return echtes_replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(v.os, "replace", replace)
        assert v.save_user_list(["Thorben"]) == (1, 0)
    assert v.get_learned_terms() == ["Thorben"]


# ── A5: eine gelöschte Ersetzung bleibt gelöscht ────────────────────────────

def test_a5_ersetzung_loeschen_und_zielbegriff_behalten():
    vocab("Karstens", "Karst Enz -> Karstens", "Meier", "Meyer -> Meier")
    v.save_user_list(["Karstens", "Meier"])                       # beide Pfeil-Zeilen gelöscht
    assert v.get_corrections() == {}
    assert v.user_lines() == ["Karstens", "Meier"]
    assert v.apply("Firma Karst Enz") == "Firma Karst Enz"


def test_a5_automatisch_entstandene_ersetzung_ist_loeschbar():
    v._write(v._vocab_path(), ["Meier", "Meyer", "Karstens", "Carstens"])
    v.save_user_list(["Meier", "Karstens"])                       # zwei Varianten gelöscht
    assert v.user_lines() == ["Meier", "Karstens", "carstens -> Karstens", "meyer -> Meier"]
    v.save_user_list(["Meier", "Karstens"])                       # die Pfeil-Zeilen wieder gelöscht
    assert v.get_corrections() == {} and v.user_lines() == ["Meier", "Karstens"]
    v.save_user_list(v.user_lines())                              # und sie kommen nicht wieder
    assert v.get_corrections() == {}


# ── A6: Adressen, Webadressen, Pfade, Hashtags ──────────────────────────────

@pytest.mark.parametrize("text", [
    "torben-meyer@firma.de",
    "torben+test@firma.de",
    "Schreib an (torben.meyer@firma.de).",
    "https://firma.de/team/torben",
    "https://torben-meyer.de/torben?name=torben",
    "www.torben.de/torben und firma.de/torben",
    "C:/Users/torben/Dokumente und C:\\Users\\torben\\Dokumente",
    "~/torben/notizen und /home/torben",
    "Anmeldename torben_m, Datei torben.docx, Konto @torben, #torben",
    "support-email-team@firma.de und https://firma.de/online ki",
    "https://Carstens-bau.de und info@Carstens-bau.de",
])
def test_a6_adressen_pfade_und_hashtags_bleiben(text):
    vocab("Torben -> Thorben", "Meyer -> Meier", "Carstens -> Karstens", "email -> E-Mail", "Online-KI", "E-Mail")
    assert stable(text) == text


def test_a6_daneben_wird_weiter_korrigiert():
    vocab("Torben -> Thorben")
    assert stable("Torben (torben@firma.de) und Torben/Meyer, Torben-Projekt.") == \
        "Thorben (torben@firma.de) und Thorben/Meyer, Thorben-Projekt."


# ── A7: direkt neben Ziffern ────────────────────────────────────────────────

@pytest.mark.parametrize("zeile, text", [
    ("ms -> Microsoft", "Die Latenz ist 10ms."),
    ("kw -> Kalenderwoche", "Die Wallbox hat 22kW."),
    ("Torben -> Thorben", "torben76@gmx.de und Torben2 und 4Torben"),
    ("Meier", "Meyer2024 und Meyer_3"),
])
def test_a7_woerter_an_ziffern_bleiben(zeile, text):
    vocab(zeile)
    assert stable(text) == text


def test_a7_ersetzung_die_genau_die_stelle_nennt_wirkt():
    vocab("k8s -> Kubernetes", "Windows 11")
    assert stable("Wir nutzen k8s, nicht k8s.io, unter Windows-11.") == \
        "Wir nutzen Kubernetes, nicht k8s.io, unter Windows 11."


# ── A8: Großschreibung am Satzanfang ────────────────────────────────────────

@pytest.mark.parametrize("zeile, text, erwartet", [
    ("z.B. -> zum Beispiel", "Z.B. können wir das. Das geht z.B. so.", "Zum Beispiel können wir das. Das geht zum Beispiel so."),
    ("geht's -> geht es", "Geht's dir gut? Wie geht's?", "Geht es dir gut? Wie geht es?"),
    ("ok -> okay", "Ok, machen wir.\nOk!", "Okay, machen wir.\nOkay!"),
    ("ok -> okay", "Das ist Ok so.", "Das ist okay so."),                 # mitten im Satz: wie eingetragen
    ("iphone -> iPhone", "Iphone und iphone.", "iPhone und iPhone."),     # Eigenschreibweise bleibt
])
def test_a8_satzanfang_bleibt_gross(zeile, text, erwartet):
    vocab(zeile)
    assert stable(text) == erwartet


# ── A9: Gelerntes verdrängt nie Bestätigtes ─────────────────────────────────

def test_a9_obergrenze_verdraengt_nur_unbestaetigtes():
    eigene = [f"Eigen{i:03d}" for i in range(v.MAX_TERMS - 2)]
    vocab(*eigene)
    v.add_terms(["Alt1", "Alt2"])
    v.add_terms(["Neu1"])                                         # voll: das älteste Gelernte geht
    terms = v.get_learned_terms()
    assert len(terms) == v.MAX_TERMS
    assert [t for t in eigene if t not in terms] == []
    assert terms[-2:] == ["Alt2", "Neu1"] and v.get_auto_terms() == {"alt2", "neu1"}


def test_a9_ist_alles_bestaetigt_wird_nichts_gelernt():
    eigene = [f"Eigen{i:03d}" for i in range(v.MAX_TERMS)]
    vocab(*eigene)
    for i in range(5):
        v.add_terms([f"Gelernt{i}"])
    assert v.get_learned_terms() == eigene and v.get_auto_terms() == set()


# ── A10: selbst Gelerntes blockiert keinen eingetragenen Begriff ────────────

def test_a10_gelernte_fehlschreibung_hebelt_feldbegriff_nicht_aus():
    v.add_terms(["Torben"])                                       # gelernt, unbestätigt
    assert stable("Hier ist Torben.", extra_terms=["Thorben"]) == "Hier ist Thorben."
    assert stable("Hier ist Torben.", own_terms=["Thorben"]) == "Hier ist Thorben."


def test_a10_eigener_begriff_bleibt_bestaetigt_auch_wenn_er_dazugelernt_wurde():
    v.add_terms(["Thorben"])                                      # dasselbe Wort, selbst gelernt
    assert stable("Hier ist Torben.") == "Hier ist Torben."       # Gelerntes allein schreibt nicht um
    assert stable("Hier ist Torben.", own_terms=["Thorben"]) == "Hier ist Thorben."


def test_a10_varianten_eigener_begriffe_werden_nicht_dazugelernt():
    v.add_terms(["Torben", "thorben", "Petersen"], known_terms=["Thorben"])
    assert v.get_learned_terms() == ["Petersen"]


# ── A11: Ersetzung nur in Groß-/Kleinschreibung ─────────────────────────────

def test_a11_ersetzung_nur_gross_klein_wirkt():
    assert v.save_user_list(["github -> GitHub", "ki -> KI", "ki server -> KI-Server"]) == (3, 3)
    assert stable("Das liegt auf github und Github. Die ki auf dem ki-server.") == \
        "Das liegt auf GitHub und GitHub. Die KI auf dem KI-Server."
    assert stable("Siehe github.com/projekt") == "Siehe github.com/projekt"


def test_a11_bleibt_beim_erneuten_speichern_und_im_hinweis():
    vocab("github -> GitHub")
    assert v.user_lines() == ["GitHub", "github -> GitHub"]
    v.save_user_list(v.user_lines())
    assert v.get_corrections() == {"github": "GitHub"}
    assert v.prompt_terms([]) == ["GitHub"]


# ── A12: Mehrwort-Varianten ─────────────────────────────────────────────────

def test_a12_andere_trennung_wird_nicht_dazugelernt():
    vocab("Online-KI", "E-Mail", "Thorben Meier")
    v.add_terms(["Online KI", "OnlineKI", "Email", "Torben Meier", "Petersen"])
    assert v.get_learned_terms() == ["Online-KI", "E-Mail", "Thorben Meier", "Petersen"]
    v.save_user_list(v.user_lines())                              # Nutzer klickt nur "Speichern"
    assert stable("die Online-KI und die online KI") == "die Online-KI und die Online-KI"


def test_a12_zwei_trennungen_in_der_liste_heisst_nicht_raten():
    vocab("Online-KI", "Online KI")
    assert stable("die Online-KI und die Online KI") == "die Online-KI und die Online KI"


# ── A13: Schreibfehler werden gemeldet ──────────────────────────────────────

def test_a13_speichern_meldet_wenn_nichts_gespeichert_wurde(monkeypatch):
    vocab("Alt")

    def replace(src, dst):
        raise PermissionError(13, "schreibgeschützt")

    with monkeypatch.context() as m:
        m.setattr(v.os, "replace", replace)
        with pytest.raises(v.VocabularyWriteError):
            v.save_user_list(["Neu1", "Neu2", "Torben -> Thorben"])
        with pytest.raises(v.VocabularyWriteError):
            v.clear()
    assert v.get_learned_terms() == ["Alt"] and v.get_corrections() == {}   # nichts halb gespeichert
    assert [f for f in os.listdir(v._folder()) if f.endswith(".tmp")] == []


# ── A14: unlesbare Dateien ──────────────────────────────────────────────────

def test_a14_datei_mit_bom_wird_gelesen():
    with open(v._vocab_path(), "w", encoding="utf-8-sig") as f:
        json.dump(["Thorben", "Karstens"], f)
    assert v.get_learned_terms() == ["Thorben", "Karstens"]
    v.add_terms(["Neu"])
    assert v.get_learned_terms() == ["Thorben", "Karstens", "Neu"]


def test_a14_beschaedigte_datei_wird_beiseitegelegt_nicht_verworfen():
    kaputt = '["Thorben", "Karstens", "Blitzdiktat"'               # abgeschnitten, von Hand reparierbar
    with open(v._vocab_path(), "w", encoding="utf-8") as f:
        f.write(kaputt)
    v.add_terms(["Neu"])
    assert v.get_learned_terms() == ["Neu"]
    gesichert = [f for f in os.listdir(v._folder()) if f.startswith("vocabulary.json.kaputt-")]
    assert len(gesichert) == 1
    with open(os.path.join(v._folder(), gesichert[0]), encoding="utf-8") as f:
        assert f.read() == kaputt


# ── A15: der Aufrufer muss kein gelerntes Vokabular mehr mitgeben ───────────

def test_a15_hinweis_enthaelt_das_gelernte_auch_ohne_schnappschuss():
    """app_state gab bisher einen Schnappschuss der gelernten Begriffe als "eigene" Begriffe
    mit; nach "Alles löschen" galten sie in einer laufenden Aufnahme als bestätigt. Der
    Dienst nimmt das Gelernte jetzt selbst dazu – der Aufrufer übergibt nur noch das Feld."""
    vocab("Karstens")
    v.add_terms(["Petersen"])
    assert v.prompt_terms(["Blitzdiktat"]) == ["Blitzdiktat", "Karstens", "Petersen"]
    assert v.prompt_terms([]) == ["Karstens", "Petersen"]


def test_a15_nach_alles_loeschen_schreibt_nichts_gelerntes_um():
    v.add_terms(["Torben", "Online-KI"])
    v.clear()
    feld = ["Blitzdiktat"]                                        # nur das Feld, kein Schnappschuss
    assert stable("Thorben nutzt die online KI.", own_terms=feld) == "Thorben nutzt die online KI."


# ── A16: Hinweis an Whisper ─────────────────────────────────────────────────

def test_a16_ein_ueberlanger_begriff_beendet_den_hinweis_nicht():
    assert v.prompt_terms(["x" * 600, "Thorben"]) == ["Thorben"]


def test_a16_bestaetigte_zuerst_dann_das_neueste_gelernte():
    vocab("Thorben", "Karstens")
    v.add_terms([f"Lern{i:03d}" for i in range(100)])
    hint = v.prompt_terms(["Blitzdiktat"])
    assert hint[:4] == ["Blitzdiktat", "Thorben", "Karstens", "Lern099"]
    assert len(hint) <= v.PROMPT_MAX_TERMS and len(", ".join(hint)) <= v.PROMPT_MAX_CHARS


# ── A17: kein doppelter Punkt ───────────────────────────────────────────────

@pytest.mark.parametrize("zeile, text, erwartet", [
    ("Andrea -> Andrea B.", "Das sagt Andrea. Und Andrea auch, Andrea B. sowieso.", "Das sagt Andrea B. Und Andrea B. auch, Andrea B. sowieso."),
    ("Firma -> Fa.", "Die Firma. Die Firma Müller.", "Die Fa. Die Fa. Müller."),
])
def test_a17_kein_doppeltes_satzzeichen(zeile, text, erwartet):
    vocab(zeile)
    assert stable(text) == erwartet


# ── A18: nur saubere Begriffe lernen, Liste bleibt beim Speichern stabil ────

def test_a18_lernen_nimmt_nur_saubere_texte_an():
    v.add_terms(["A -> B", "Zeile1\nZeile2", "x" * 300, 5, None, ["Liste"], "12345", "  Gut  "])
    assert v.get_learned_terms() == ["Gut"]


def test_a18_begriff_mit_pfeil_aus_alter_datei_wird_keine_ersetzung():
    v._write(v._vocab_path(), ["A -> B", "Thorben", "Zeile1\nZeile2"])
    assert v.user_lines() == ["Thorben"]
    v.save_user_list(v.user_lines())
    assert v.get_corrections() == {} and v.get_learned_terms() == ["Thorben"]


@pytest.mark.parametrize("zeilen", [
    ["a -> b -> c"], ["-> Thorben"], ["Torben ->"], ["->"], ["Preis < 5 => teuer"], ["x=>y", "Torben→Thorben"],
])
def test_a18_liste_bleibt_beim_erneuten_speichern_wie_sie_ist(zeilen):
    v.save_user_list(zeilen)
    einmal = v.user_lines()
    assert not any(v._ARROW.search(t) for t in v.get_learned_terms())
    v.save_user_list(einmal)
    assert v.user_lines() == einmal


def test_a18_pfeil_ohne_zweite_seite_ist_ein_begriff():
    assert v.parse_user_lines(["Torben ->", "-> Thorben", "->"]) == (["Torben", "Thorben"], {})


# ── Über alles: zweimal anwenden ändert nichts mehr ─────────────────────────

LISTE = [
    "Thorben", "Meier", "Karstens", "Online-KI", "E-Mail", "Thomas", "Stephan", "KI", "z. B.", "Lokale KI",
    "Thorben Meier", "C++", ".NET", "I-Log", "künstliche Intelligenz", "Dr. Meier", "Müller & Söhne", "Windows 11",
    "Online KI", "KI-Server", "Email", "E Mail", "D-A-CH", "Vor-Ort", "College", "Style",
    "Torben -> Thorben", "Meyer -> Meier", "z.B. -> zum Beispiel", "k8s -> Kubernetes", "Dr -> Dr.",
    "KI Server -> KI-Server", "Karsten -> Karstens", "Email -> E-Mail", "usw -> usw.", "geht's -> geht es",
    "Tomas -> Thomas", "e mail -> E-Mail", "online ki -> Online-KI", "Stefan -> Stephan",
    "mfg -> Mit freundlichen Grüßen", "Server -> KI Server", "Bsp -> Beispiel", "Log -> I-Log",
    "Windows -> Windows 11", "KI -> Online-KI", "zum Beispiel -> z. B.", "Meier -> Thorben Meier",
    "Andrea -> Andrea B.", "github -> GitHub", "ki -> KI", "ok -> okay", "Firma -> Fa.", "Carstens -> Karstens",
]
WOERTER = [
    "Torben", "torben", "Torbens", "Meyer", "Meyers", "Meier", "Meiers", "Thorben", "Thorbens", "Karsten", "Karstens",
    "Carstens", "online", "Online", "KI", "ki", "Server", "Servers", "E", "Mail", "Email", "Emails", "email", "z.B.",
    "Z.B.", "z.", "B.", "k8s", "Dr", "Dr.", "usw", "usw.", "geht's", "Geht's", "Tomas", "Thomas", "Stefan", "Stefans",
    "mfg", "lokale", "Lokale", "künstliche", "Intelligenz", "Windows", "11", "Müller", "&", "Söhne", "und", "der",
    "die", "ist", "Herr", ".", ",", "-", "–", "\n", "@firma.de", "www.", "C++", ".NET", "I", "Log", "i-log", "M.",
    "zum", "Beispiel", "Andrea", "Andreas", "github", "Github", "Ok", "OK.", "Firma", "Firma.", "Dach", "Vorort",
    "Kollege", "Stile", "10ms", "torben76", "https://firma.de/torben", "torben-meyer@firma.de", "#torben", "?", "!",
]


def test_zweimal_anwenden_aendert_nichts_mehr_zufallstexte():
    rng = random.Random(20261203)
    geprueft = 0
    for _ in range(120):
        v.save_user_list(rng.sample(LISTE, rng.randint(1, 9)))
        zeilen = v.user_lines()
        feld = rng.sample(["Thorben", "Kathrin", "Online-KI", "Blitzdiktat"], rng.randint(0, 2))
        for _ in range(15):
            teile = [rng.choice(WOERTER) for _ in range(rng.randint(3, 12))]
            text = "".join(t + rng.choice([" ", " ", " ", " ", "-", ""]) for t in teile)
            einmal = v.apply(text, own_terms=feld)
            zweimal = v.apply(einmal, own_terms=feld)
            assert zweimal == einmal, f"Liste={zeilen} Feld={feld}\n{text!r}\n{einmal!r}\n{zweimal!r}"
            geprueft += 1
    assert geprueft == 1800


@pytest.mark.parametrize("zeilen, text", [
    (["Meier -> Thorben Meier"], "Thorben-Meier, Thorben  Meier und Meier"),
    (["KI -> Online-KI", "Online KI", "Online-KI"], "Die KI hilft."),
    (["Dr -> Dr.", "usw -> usw."], "Herr Dr Meier, Dr. Meier, Dr.-Ing. Meier usw. und so usw"),
    (["Karsten -> Karstens"], "Karsten, Karstens, Karstens'"),
    (["Thorben", "Online-KI", "E-Mail"], "Torben schreibt der online KI eine E Mail. Torbens Email."),
    ([r"Pfad -> C:\1\g<0>"], "Der Pfad stimmt"),
])
def test_zweimal_anwenden_aendert_nichts_mehr_einzelfaelle(zeilen, text):
    vocab(*zeilen)
    stable(text)


def test_ketten_von_ersetzungen_kommen_in_einem_aufruf_zur_ruhe():
    vocab("z.B. -> zum Bsp", "Bsp -> Beispiel", "Torben -> Thorben")
    assert stable("Das ist z.B. Torben.") == "Das ist zum Beispiel Thorben."


def test_widerspruechliche_zeilen_blaehen_den_text_nicht_auf():
    """Jeder Durchlauf setzte hier ein weiteres "Thorben M." davor. Das lässt sich nicht
    auflösen – aber es bleibt bei einem Durchlauf je Aufruf."""
    vocab("Meier -> Thorben Meier", "Thorben -> Thorben M.")
    assert v.apply("Gruß Meier") == "Gruß Thorben Meier"


def test_sehr_langes_stueck_ohne_leerzeichen_bleibt_schnell():
    """Ein "Wort" aus 40.000 Zeichen darf die Suche nach geschützten Stellen nicht ausbremsen."""
    vocab("Online-KI", "Torben -> Thorben", "z.B. -> zum Beispiel")
    text = "a-" * 20_000 + "1 Torben " + "x.y-" * 5_000 + " Torben"
    start = time.perf_counter()
    out = v.apply(text)
    assert time.perf_counter() - start < 5
    assert out.endswith(" Thorben") and "1 Thorben " in out
