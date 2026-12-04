# Copyright (c) 2026 Thorben Meier. MIT License.
"""Tests für die Vorab-Berechnung relativer Zeitangaben (services/date_annotator)."""

import datetime as dt

import pytest

from services.date_annotator import annotate_dates

DO = dt.date(2026, 11, 26)   # Donnerstag
DI = dt.date(2027, 2, 2)     # Dienstag
FR = dt.date(2026, 12, 18)   # Freitag


@pytest.mark.parametrize("today, text, expected", [
    (DO, "Das schicke ich bis nächsten Dienstag.", "bis nächsten Dienstag (01.12.2026)"),
    (DO, "Das schicke ich bis Freitag.", "bis Freitag (27.11.2026)"),
    (DO, "Dann beauftrage ich das heute noch.", "heute (26.11.2026) noch"),
    (DO, "Sollte bis Ende nächster Woche erledigt sein.", "Ende nächster Woche (04.12.2026)"),
    (DO, "Nächste Besprechung in zwei Wochen, wieder Donnerstag, 9 Uhr.",
     "in zwei Wochen, wieder Donnerstag (10.12.2026)"),
    (DO, "Anfang nächster Woche kommt der Estrich.", "Anfang nächster Woche (30.11.2026)"),
    (DO, "Ende der Woche kommt der Maler.", "Ende der Woche (27.11.2026)"),
    (DO, "Das ist der 9. Dezember vormittags.", "9. Dezember (09.12.2026)"),
    (DO, "Abgabe bis zum 8. Januar.", "8. Januar (08.01.2027)"),
    (DO, "Die Begehung am 3. November lief gut.", "3. November (03.11.2026)"),
    (DI, "Den Test mache ich übermorgen.", "übermorgen (04.02.2027)"),
    (DI, "Ich informiere morgen die Abteilungsleiter.", "morgen (03.02.2027)"),
    (DI, "Die restlichen stellen wir bis Ende Februar um.", "Ende Februar (28.02.2027)"),
    (DI, "Verschoben von nächstem Montag auf später.", "nächstem Montag (08.02.2027)"),
    (DI, "Wir sehen uns in drei Wochen wieder, gleicher Tag.", "in drei Wochen (23.02.2027)"),
    (FR, "Die Scanner kommen nächste Woche Mittwoch zurück.", "nächste Woche Mittwoch (23.12.2026)"),
    (FR, "Das Hochregal wird am Montag gesperrt.", "am Montag (21.12.2026)"),
    (FR, "Die Geräte kommen nächste Woche.", "nächste Woche (Woche ab 21.12.2026)"),
    (dt.date(2026, 12, 30), "Abgabe Ende des Monats.", "Ende des Monats (31.12.2026)"),
    (dt.date(2026, 12, 30), "Abgabe Ende nächsten Monats.", "Ende nächsten Monats (31.01.2027)"),
    (dt.date(2026, 12, 30), "Abgabe in 10 Tagen.", "in 10 Tagen (09.01.2027)"),
    (dt.date(2026, 12, 28), "Kommenden Sonnabend ist frei.", "Kommenden Sonnabend (02.01.2027)"),
    (dt.date(2027, 4, 14), "Daten bis übernächste Woche Freitag.",
     "übernächste Woche Freitag (30.04.2027)"),
    # Whisper schreibt "übernächste" gelegentlich getrennt
    (dt.date(2027, 4, 14), "Daten bis über nächste Woche Freitag.",
     "über nächste Woche Freitag (30.04.2027)"),
])
def test_angabe_bekommt_datum(today, text, expected):
    assert expected in annotate_dates(text, today)


@pytest.mark.parametrize("today, text", [
    (DO, "Guten Morgen zusammen, morgens ist es kalt."),
    (DO, "Morgen ist auch noch ein Tag."),                 # Satzanfang: mehrdeutig
    (DO, "Die Begehung war am Dienstag."),                 # Vergangenheit
    (DO, "Er hat am Dienstag angerufen."),                 # Perfekt
    (DO, "Die Heizung ist seit Montag kalt."),             # kein Termin
    (DO, "Die haben uns für Montag die Server zugesagt."),
    (DO, "Und heute, am Donnerstag, kam die Absage."),     # heutiger Wochentag
    (DO, "Das war am 3. November 2026 so."),               # Jahr steht schon da
    (DI, "Termin am 29. Februar."),                        # gibt es 2027 nicht
    (DO, "Der Umzug bleibt bei Mitte Dezember."),
    (DO, ""),
])
def test_bleibt_unveraendert(today, text):
    out = annotate_dates(text, today)
    # "heute" darf ein Datum bekommen, alles andere bleibt wie es ist
    assert out.replace(" (26.11.2026)", "") == text


# ── Nachprüfung vom 03.12.2026: lieber kein Datum als ein falsches ──────────

D3 = dt.date(2026, 12, 3)    # Donnerstag
MO = dt.date(2026, 11, 30)   # Montag
SA = dt.date(2026, 12, 5)    # Samstag


@pytest.mark.parametrize("today, text", [
    # Klammer darf nie mitten in ein Wort geraten
    (D3, "Das klären wir in den nächsten Wochen."),
    (D3, "Am nächsten Wochenende ist die Halle belegt."),
    (D3, "In den kommenden Wochen kommt der Estrich."),
    (D3, "Das dauert in zwei Wochenenden."),
    (D3, "Bis Ende der Wochenfrist ist Zeit."),
    (D3, "Ende des Monatsberichts steht die Summe."),
    (D3, "Die Montagsrunde trifft sich freitags."),
    # "morgen" als Tageszeit
    (D3, "Das war gestern morgen schon so."),
    (D3, "Jeden morgen das gleiche."),
    # Rückblick
    (D3, "Am Montag konnte der Elektriker nicht kommen."),
    (D3, "Der Kunde meldete sich am Dienstag und sagte ab."),
    (D3, "Am Montag rief der Bauherr an."),
    (D3, "Diesen Montag war die Abnahme."),
    (D3, "Das war z. B. am Dienstag so."),
    (D3, "Die Begehung war ca. 2 Stunden lang am Dienstag."),
    (D3, "Er hat am Dienstag mit dem Statiker telefoniert."),
    (D3, "Wir haben das am Dienstag besprochen."),
    (D3, "Das haben wir in zwei Wochen geschafft."),
    (D3, "Der Rohbau wurde in 10 Tagen hochgezogen."),
    # Jahr steht da oder ist nicht zu entscheiden
    (D3, "Fertig bis Ende Januar 2028."),
    (D3, "Das war Ende März 2026."),
    (D3, "Die Abnahme ist am 1. Juli."),          # 5 Monate zurück oder 7 voraus?
    # Regeln statt Termine
    (D3, "Die Baustelle läuft Montag bis Freitag von 7 bis 16 Uhr."),
    (D3, "Immer am Montag ist Jour fixe."),
    (D3, "Jeweils am Freitag kommt die Lieferung."),
    # Wochenende: der Freitag dieser Woche ist vorbei
    (SA, "Das wird bis Ende der Woche fertig."),
    # das echte Datum mit Jahr steht schon dahinter
    (D3, "Wir treffen uns am Freitag, 18.12.2026."),
    # unsinnige Zahl darf nichts zum Absturz bringen
    (D3, "Das dauert in 3000000 Tagen."),
    (D3, "Das dauert in 999 Tagen."),
])
def test_im_zweifel_kein_datum(today, text):
    out = annotate_dates(text, today)
    if "999" in text:                      # weit in der Zukunft, aber gültig
        assert out.startswith("Das dauert in 999 Tagen (")
    else:
        assert out == text


@pytest.mark.parametrize("today, text, expected", [
    # nur EIN Datum, und zwar das genannte
    (D3, "Wir treffen uns am Freitag, den 18. Dezember.",
     "Wir treffen uns am Freitag, den 18. Dezember (18.12.2026)."),
    (D3, "Ab Montag, dem 14. Dezember, ist gesperrt.",
     "Ab Montag, dem 14. Dezember (14.12.2026), ist gesperrt."),
    # Tageszeit: nur "heute" bekommt ein Datum
    (D3, "Ich habe heute morgen mit dem Statiker telefoniert.",
     "Ich habe heute (03.12.2026) morgen mit dem Statiker telefoniert."),
    (D3, "Wir starten am Montag morgen um 7 Uhr.",
     "Wir starten am Montag (07.12.2026) morgen um 7 Uhr."),
    (D3, "Die Lieferung kommt nächste Woche Freitagabend.",
     "Die Lieferung kommt nächste Woche Freitagabend (11.12.2026)."),
    # Wochentag mit Wochenangabe ist EINE Angabe
    (MO, "Das klären wir am Dienstag nächster Woche.",
     "Das klären wir am Dienstag nächster Woche (08.12.2026)."),
    (D3, "Abgabe bis Freitag übernächster Woche.",
     "Abgabe bis Freitag übernächster Woche (18.12.2026)."),
    (D3, "Wir sehen uns am Montag in zwei Wochen.",
     "Wir sehen uns am Montag in zwei Wochen (14.12.2026)."),
    # Uhrzeit ist kein Datum
    (D3, "Wir starten am Montag, 9.30 Uhr.", "Wir starten am Montag (07.12.2026), 9.30 Uhr."),
    # Rückblick mit eindeutigem Datum
    (D3, "Die Rechnung vom 1. Oktober ist noch offen.",
     "Die Rechnung vom 1. Oktober (01.10.2026) ist noch offen."),
    (D3, "Seit dem 1. Oktober läuft die Heizung nicht.",
     "Seit dem 1. Oktober (01.10.2026) läuft die Heizung nicht."),
    (D3, "Ende November haben wir geliefert.", "Ende November (30.11.2026) haben wir geliefert."),
    (D3, "Urlaub vom 20. Dezember bis 5. Januar.",
     "Urlaub vom 20. Dezember (20.12.2026) bis 5. Januar (05.01.2027)."),
    # "über nächste Woche" ohne Wochentag meint die nächste Woche
    (D3, "Wir müssen noch über nächste Woche sprechen.",
     "Wir müssen noch über nächste Woche (Woche ab 07.12.2026) sprechen."),
    # Wochentag nach bloßem Komma gehört nicht mehr dazu
    (D3, "Wir liefern in zwei Wochen, Montag kommt aber schon der Estrich.",
     "Wir liefern in zwei Wochen (17.12.2026), Montag kommt aber schon der Estrich."),
    # Zusage in indirekter Rede: der Teilsatz zeigt nach vorn
    (D3, "Er hat gesagt, er will am Montag kommen.",
     "Er hat gesagt, er will am Montag (07.12.2026) kommen."),
    (D3, "Die Abnahme ist am Montag geplant.", "Die Abnahme ist am Montag (07.12.2026) geplant."),
    (D3, "Der Termin ist am Montag gegen 9 Uhr.", "Der Termin ist am Montag (07.12.2026) gegen 9 Uhr."),
    # Bedingung für die Zukunft trotz "war"
    (D3, "Wenn bis Freitag keiner da war, bestelle ich selbst jemanden.",
     "Wenn bis Freitag (04.12.2026) keiner da war, bestelle ich selbst jemanden."),
    # "ist … gesperrt" ist kein Rückblick: das nahe Datum zählt
    (D3, "Die Zufahrt ist am 14. Dezember gesperrt.",
     "Die Zufahrt ist am 14. Dezember (14.12.2026) gesperrt."),
    # nicht zu entscheiden – außer der Satz blickt klar zurück
    (D3, "Am 1. Juli war die Grundsteinlegung.", "Am 1. Juli (01.07.2026) war die Grundsteinlegung."),
    (D3, "Übermorgen kommt der Maler, in vierzehn Tagen der Elektriker.",
     "Übermorgen (05.12.2026) kommt der Maler, in vierzehn Tagen (17.12.2026) der Elektriker."),
])
def test_genau_dieses_ergebnis(today, text, expected):
    assert annotate_dates(text, today) == expected


def test_mehrere_angaben_in_einem_text():
    text = ("Herr Aydin, bitte bestellen Sie die Geräte bis Freitag. "
            "Den Test mache ich übermorgen. Wir sehen uns in drei Wochen wieder.")
    out = annotate_dates(text, DI)
    assert "(05.02.2027)" in out and "(04.02.2027)" in out and "(23.02.2027)" in out


def test_ohne_datum_gilt_heute():
    assert f"({dt.date.today():%d.%m.%Y})" in annotate_dates("Das mache ich heute noch.")
