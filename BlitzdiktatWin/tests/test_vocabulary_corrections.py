# Copyright (c) 2026 Thorben Meier. MIT License.
"""Das Vokabular muss wirken: richtige Schreibweise nach dem Diktat, ohne normale Wörter zu verfälschen.

Ausgangsfall: "Thorben" stand im Vokabular, die App schrieb trotzdem "Torben" – und lernte
die falsche Schreibweise nach jedem Diktat wieder dazu.
"""

import pytest

from services import vocabulary_service as v


@pytest.fixture(autouse=True)
def sandbox(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))


def vocab(*terms):
    v.save_user_list(list(terms))


# ── Der Ausgangsfall ────────────────────────────────────────────────────────

def test_falsch_erkannter_name_wird_auf_die_vokabel_schreibweise_gebracht():
    vocab("Thorben")
    assert v.apply("Hier ist Torben. Ich habe mit Torben gesprochen.") == \
        "Hier ist Thorben. Ich habe mit Thorben gesprochen."


def test_genitiv_und_apostroph_bleiben_erhalten():
    vocab("Thorben")
    assert v.apply("Das ist Torbens Laptop und Torben's Maus.") == "Das ist Thorbens Laptop und Thorben's Maus."


def test_auto_lernen_nimmt_die_falsche_schreibweise_nicht_wieder_auf():
    vocab("Thorben")
    v.add_terms(["Torben", "torben", "Petersen"])
    assert v.get_learned_terms() == ["Thorben", "Petersen"]


def test_loeschen_der_falschen_schreibweise_macht_daraus_eine_korrektur():
    """So sah die Liste des Nutzers aus: beide Schreibweisen. Er löscht die falsche."""
    v._write(v._vocab_path(), ["Surface", "Thorben", "Torben"])
    assert v.apply("Torben") == "Torben"                          # beide gewollt? Dann nicht raten.
    v.save_user_list(["Surface", "Thorben"])
    assert v.get_corrections() == {"torben": "Thorben"}
    assert v.apply("torben und Torben") == "Thorben und Thorben"
    v.add_terms(["Torben"])
    assert "Torben" not in v.get_learned_terms()


def test_nur_eine_schreibweise_geht_als_hinweis_an_die_spracherkennung():
    """Gemessen: Stehen Thorben UND Torben im Hinweis, schreibt Whisper "Torben"."""
    assert v.prompt_terms(["Thorben", "Torben", "Surface", "thorben"]) == ["Thorben", "Surface"]


def test_bekannte_fehlschreibung_geht_nie_als_hinweis_mit():
    v.save_user_list(["Carstens -> Karstens"])
    assert v.prompt_terms(["Carstens", "Karstens"]) == ["Karstens"]


def test_hinweis_ist_auf_eine_lesbare_laenge_begrenzt():
    many = [f"Begriff{i:03d}" for i in range(300)]
    hints = v.prompt_terms(many)
    assert hints[0] == "Begriff000" and len(hints) <= v.PROMPT_MAX_TERMS
    assert len(", ".join(hints)) <= v.PROMPT_MAX_CHARS


# ── Enge Regeln: Namen ja, normale Wörter nein ──────────────────────────────

@pytest.mark.parametrize("term, heard, expected", [
    ("Thomas", "Tomas ist da", "Thomas ist da"),
    ("Meier", "Herr Meyer kommt", "Herr Meier kommt"),
    ("Stephan", "mit Stefan", "mit Stephan"),
    ("Kathrin", "Frau Katrin", "Frau Kathrin"),
])
def test_namensvarianten_werden_angeglichen(term, heard, expected):
    vocab(term)
    assert v.apply(heard) == expected


@pytest.mark.parametrize("term, text", [
    ("Kahn", "Das kann ich"),                 # Fund der Durchsicht: wurde zu "Das Kahn ich"
    ("Mitte", "Die Miete ist fällig"),
    ("Ofen", "Das Fenster ist offen"),
    ("Stadt", "statt dessen"),
    ("Meer", "Wir brauchen mehr Zeit"),
    ("Thor", "Das Tor ist zu"),               # zu kurz für eine Angleichung
    ("Roth", "Rot ist die Farbe"),
    ("Project", "Das Projekt läuft lokal"),   # englischer Produktname darf deutsche Wörter nicht ändern
    ("Maße", "Die Masse ist geerdet"),
    ("Thorben", "torben ist kein Satzanfang"),  # klein geschrieben: kein Name
])
def test_normale_woerter_bleiben_unveraendert(term, text):
    vocab(term)
    assert v.apply(text) == text


def test_zwei_gewollte_schreibweisen_werden_nicht_geraten():
    vocab("Meier", "Meyer")
    assert v.apply("Herr Meier und Frau Meyer") == "Herr Meier und Frau Meyer"


def test_begriff_ohne_buchstaben_richtet_keinen_schaden_an():
    vocab("-", "…", "Thorben")
    assert v.apply("Hallo, Welt. Ja!") == "Hallo, Welt. Ja!"


def test_leeres_vokabular_aendert_nichts():
    assert v.apply("Torben Meyer") == "Torben Meyer"
    assert v.apply("") == ""


# ── Mehrteilige Begriffe und eigene Ersetzungen ─────────────────────────────

def test_mehrteilige_begriffe_werden_vereinheitlicht():
    """Angeglichen wird die Trennung. Zusammengeschriebenes ("Email") bleibt seit der dritten
    Nachprüfung stehen – sonst wurde aus "Vorort" ein "Vor-Ort". Dafür gibt es die Ersetzung."""
    vocab("Online-KI", "E-Mail")
    assert v.apply("Die online KI schreibt eine E Mail und eine Email.") == \
        "Die Online-KI schreibt eine E-Mail und eine Email."
    vocab("Online-KI", "Email -> E-Mail")
    assert v.apply("Die online KI schreibt eine Email.") == "Die Online-KI schreibt eine E-Mail."


def test_eigene_ersetzung_mit_pfeil():
    count, fixes = v.save_user_list(["Karst Enz -> Karstens", "Blitz Diktat → Blitzdiktat", "Surface"])
    assert (count, fixes) == (3, 2)
    assert v.get_learned_terms() == ["Karstens", "Blitzdiktat", "Surface"]
    assert v.apply("Firma Karst Enz nutzt Blitz Diktat") == "Firma Karstens nutzt Blitzdiktat"


def test_ersetzung_mit_sonderzeichen_im_ziel():
    v.save_user_list([r"Pfad -> C:\1\g<0>"])
    assert v.apply("Der Pfad stimmt") == r"Der C:\1\g<0> stimmt"


def test_liste_zeigt_korrekturen_zum_bearbeiten_an():
    v.save_user_list(["Thorben", "Torben -> Thorben"])
    assert v.user_lines() == ["Thorben", "torben -> Thorben"]
    v.save_user_list(v.user_lines())                              # unverändert speichern
    assert v.get_corrections() == {"torben": "Thorben"}


def test_korrektur_verschwindet_wenn_der_begriff_geloescht_wird():
    v.save_user_list(["Thorben", "Torben -> Thorben"])
    v.save_user_list(["Surface"])
    assert v.get_corrections() == {}


def test_falsche_form_bewusst_als_begriff_eingetragen_hebt_die_korrektur_auf():
    v.save_user_list(["Thorben", "Torben -> Thorben"])
    v.save_user_list(["Thorben", "Torben"])                       # der Nutzer will beide
    assert v.get_corrections() == {}
    assert v.apply("Torben") == "Torben"


def test_alles_loeschen_entfernt_auch_die_korrekturen():
    v.save_user_list(["Thorben", "Torben -> Thorben"])
    v.clear()
    assert v.get_learned_terms() == [] and v.get_corrections() == {}


def test_kaputte_dateien_stoeren_nicht(tmp_path):
    with open(v._vocab_path(), "w", encoding="utf-8") as f:
        f.write("{kaputt")
    with open(v._corrections_path(), "w", encoding="utf-8") as f:
        f.write('["keine", "zuordnung"]')
    assert v.get_learned_terms() == [] and v.get_corrections() == {}
    assert v.apply("Text bleibt") == "Text bleibt"


# ── Im Ablauf ───────────────────────────────────────────────────────────────

def test_alle_workflows_bekommen_das_gelernte_vokabular():
    from types import SimpleNamespace
    from features.workflows.dampf_ablassen_workflow import DampfAblassenWorkflow
    from features.workflows.emoji_text_workflow import EmojiTextWorkflow
    from features.workflows.text_improvement_workflow import TextImprovementWorkflow
    for cls in (TextImprovementWorkflow, DampfAblassenWorkflow, EmojiTextWorkflow):
        wf = cls(SimpleNamespace(custom_terms=["nur-manuell"]), custom_terms=["Thorben"])
        assert wf._transcribe_terms() == ["Thorben"]


def test_korrektur_greift_vor_und_nach_der_verarbeitung(monkeypatch, tmp_path):
    from features.workflows import recording_workflow as rw
    from features.workflows.base_workflow import WorkflowType
    vocab("Thorben")
    seen: list[str] = []

    class Wf(rw.RecordingWorkflow):
        def _process(self, raw):
            seen.append(raw)
            return raw + " Gruß, Torben"                          # die KI schreibt es wieder falsch

    monkeypatch.setattr(rw, "transcribe_sync", lambda *a, **k: ("Hier ist Torben.", ""))
    wf = Wf(WorkflowType.TEXT_IMPROVER, custom_terms=[])
    wf._recorder = type("R", (), {"recording_path": "x.wav", "error_message": "", "discard_recording": lambda s: None})()
    out: list[str] = []
    wf.on_output = out.append
    wf._run()
    assert seen == ["Hier ist Thorben."]                          # die KI sieht schon den richtigen Namen
    assert out == ["Hier ist Thorben. Gruß, Thorben"]


# ── Nachprüfung 2026-12-03: das Vokabular darf richtigen Text nicht verfälschen ──

def test_schon_richtige_form_bleibt_bei_ersetzung_auf_s():
    vocab("Karsten -> Karstens")
    assert v.apply("Firma Karsten baut") == "Firma Karstens baut"
    assert v.apply("Firma Karstens baut") == "Firma Karstens baut"


def test_genitiv_regel_gilt_nicht_fuer_kurze_ersetzungen():
    vocab("Han -> Hahn", "wa -> WhatsApp")
    assert v.apply("Hans kommt. Was ist das?") == "Hans kommt. Was ist das?"


@pytest.mark.parametrize("zeile, text, erwartet", [
    ("Dr -> Dr.", "Herr Dr Meier", "Herr Dr. Meier"),
    ("Dr -> Dr.", "Herr Dr. Meier", "Herr Dr. Meier"),
    ("Meier -> Thorben Meier", "Gruß Meier", "Gruß Thorben Meier"),
    ("KI Server -> KI-Server Karstens", "der KI Server läuft", "der KI-Server Karstens läuft"),
])
def test_zweimal_anwenden_aendert_nichts_mehr(zeile, text, erwartet):
    """Die Workflows wenden das Vokabular vor und nach der Text-KI an."""
    vocab(zeile)
    einmal = v.apply(text)
    assert einmal == erwartet
    assert v.apply(einmal) == erwartet


def test_selbst_gelerntes_schreibt_den_text_nicht_um():
    """Die App lernt auch falsch Erkanntes. Das darf richtig Erkanntes nicht verfälschen."""
    v.add_terms(["Torben", "Meyer", "Lokale KI"])
    assert v.apply("Hier ist Thorben Meier mit der lokalen KI.") == "Hier ist Thorben Meier mit der lokalen KI."
    assert "Torben" in v.prompt_terms(v.get_learned_terms())      # Hinweis bleibt es


def test_altes_vokabular_ohne_merkdatei_gilt_als_unbestaetigt():
    v._write(v._vocab_path(), ["Torben"])                          # Stand aus 2.1.x
    assert v.apply("Hier ist Thorben.") == "Hier ist Thorben."


def test_speichern_bestaetigt_die_liste():
    v.add_terms(["Thorben"])
    assert v.apply("Hier ist Torben.") == "Hier ist Torben."
    v.save_user_list(v.user_lines())
    assert v.apply("Hier ist Torben.") == "Hier ist Thorben."
    v.add_terms(["Petersen"])                                      # neu Gelerntes ist wieder unbestätigt
    assert v.apply("Herr Thorben und Herr Petersen") == "Herr Thorben und Herr Petersen"
    assert v.get_auto_terms() == {"petersen"}


def test_mehrteilige_begriffe_lassen_gross_klein_und_zeilen_in_ruhe():
    vocab("künstliche Intelligenz", "Lokale KI", "Thorben Meier", "Online-KI")
    assert v.apply("Künstliche Intelligenz ist nützlich.") == "Künstliche Intelligenz ist nützlich."
    assert v.apply("Wir nutzen die lokale KI.") == "Wir nutzen die lokale KI."
    assert v.apply("Grüße Thorben\nMeier GmbH") == "Grüße Thorben\nMeier GmbH"
    assert v.apply("die Online KI") == "die Online-KI"             # die Trennung wird weiter angeglichen


def test_adressen_bleiben_unberuehrt():
    vocab("Torben -> Thorben", "E-Mail")
    assert v.apply("Mail an torben.meyer@firma.de, www.torben.de, email@firma.de") == \
        "Mail an torben.meyer@firma.de, www.torben.de, email@firma.de"
    assert v.apply("Torben. Und Torben?") == "Thorben. Und Thorben?"


@pytest.mark.parametrize("zeile, text, erwartet", [
    ("k8s -> Kubernetes", "Wir nutzen k8s im Cluster", "Wir nutzen Kubernetes im Cluster"),
    ("z.B. -> zum Beispiel", "Das ist z.B. so", "Das ist zum Beispiel so"),
    ("geht's -> geht es", "Wie geht's dir", "Wie geht es dir"),
])
def test_ersetzungen_mit_ziffern_und_zeichen_wirken(zeile, text, erwartet):
    vocab(zeile)
    assert v.apply(text) == erwartet


def test_c_und_k_werden_nur_noch_auf_ausdrueckliche_zeile_ersetzt():
    """Bis zur dritten Nachprüfung glich die App C/K am Wortanfang selbst an – und machte aus
    "Kollege" ein "College". Jetzt braucht "Carstens" die Zeile "Carstens -> Karstens"."""
    vocab("Celle", "Karstens")
    assert v.apply("Die Kelle liegt bei Carstens.") == "Die Kelle liegt bei Carstens."
    vocab("Celle", "Carstens -> Karstens")
    assert v.apply("Die Kelle liegt bei Carstens.") == "Die Kelle liegt bei Karstens."


def test_geloeschte_kurze_variante_wird_keine_korrektur():
    v._write(v._vocab_path(), ["Tor", "Thor", "Roth", "Rot"])
    v.save_user_list(["Thor", "Roth"])
    assert v.get_corrections() == {}
    assert v.apply("Das Tor ist rot.") == "Das Tor ist rot."


def test_mehr_als_die_hoechstzahl_wird_ehrlich_gemeldet():
    count, _ = v.save_user_list([f"Begriff{i:03d}" for i in range(v.MAX_TERMS + 50)])
    assert count == v.MAX_TERMS == len(v.get_learned_terms())
