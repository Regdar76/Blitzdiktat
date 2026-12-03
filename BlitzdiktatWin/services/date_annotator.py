# Copyright (c) 2026 Thorben Meier. MIT License.
"""Rechnet relative Zeitangaben im Transkript vorab in konkrete Daten um.

Sprachmodelle – vor allem kleine lokale – verrechnen sich bei Angaben wie
"in zwei Wochen, wieder Donnerstag". Deshalb rechnet die App selbst und
schreibt das Ergebnis in Klammern hinter die Angabe:

    "das schicke ich bis nächsten Dienstag (01.12.2026)"

Das Modell muss das Datum dann nur noch abschreiben – und tut das auch. Ein
falsch angehängtes Datum landet deshalb im Protokoll. Die Regel lautet darum:
lieber kein Datum als ein falsches. Unverändert bleibt eine Angabe, wenn

  - sie von der Vergangenheit spricht ("am Montag konnte er nicht"),
  - das echte Datum ohnehin dahinter steht ("am Freitag, den 18. Dezember"),
  - sie eine Regel beschreibt ("Montag bis Freitag", "immer am Montag"),
  - "morgen" die Tageszeit meint ("heute morgen", "am Montag morgen"),
  - sich nicht entscheiden lässt, welches Jahr gemeint ist.

Erkannt werden deutsche Formulierungen; andere Sprachen bleiben unberührt.
"""

import calendar
import datetime
import re

WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember"]

_WD_RE = "Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonnabend|Sonntag"
# "Freitagabend", "Montagmorgen": die Tageszeit gehört zum Wochentag. Die
# Wortgrenze verhindert Treffer in "freitags" oder "Montagsrunde".
_WD_TAIL = r"(?:abend|morgen|früh|mittag|nachmittag|vormittag|nacht)?\b"
_MON_RE = "|".join(MONTHS)
# "acht Tage" fehlt bewusst: umgangssprachlich ist damit eine Woche gemeint.
_COUNT = {"einer": 1, "eine": 1, "1": 1, "zwei": 2, "2": 2, "drei": 3, "3": 3, "vier": 4, "4": 4,
          "fünf": 5, "5": 5, "sechs": 6, "6": 6, "sieben": 7, "7": 7, "zehn": 10,
          "vierzehn": 14}
_COUNT_RE = "|".join(_COUNT)
_NEXT = r"(?i:nächste[nr]?|kommende[nr]?)"

_PATTERN = re.compile(
    # "am Dienstag nächster Woche", "bis Freitag übernächster Woche"
    rf"(?P<wdw>\b(?:(?i:am|bis|ab|zum) )?(?P<wdw_day>{_WD_RE}){_WD_TAIL} (?:der )?"
    rf"(?P<wdw_which>(?i:über ?nächste[nr]?|nächste[nr]?|kommende[nr]?)) Woche\b)"
    # "am Montag in zwei Wochen"
    rf"|(?P<wdin>\b(?:(?i:am|bis|ab|zum) )?(?P<wdin_day>{_WD_RE}){_WD_TAIL} "
    rf"in (?P<wdin_n>{_COUNT_RE}) Wochen?\b)"
    # "in zwei Wochen", "in zwei Wochen, wieder Donnerstag" – ein Wochentag nach
    # bloßem Komma gehört meist schon zur nächsten Aussage und zählt nicht dazu.
    rf"|(?P<inw>\b(?i:in) (?P<inw_n>{_COUNT_RE}) Wochen?\b"
    rf"(?:(?:,? (?:wieder am |wieder |am )| )(?P<inw_wd>{_WD_RE}){_WD_TAIL})?)"
    rf"|(?P<ind>\b(?i:in) (?P<ind_n>{_COUNT_RE}|\d{{1,3}}) Tagen\b)"
    rf"|(?P<endnw>\b(?i:Ende) (?:der )?{_NEXT} Woche\b)"
    rf"|(?P<startnw>\b(?i:Anfang) (?:der )?{_NEXT} Woche\b)"
    rf"|(?P<endtw>\b(?i:Ende) (?:der|dieser) Woche\b)"
    # Whisper schreibt "übernächste" gelegentlich getrennt ("über nächste"). Das
    # gilt nur mit Wochentag dahinter – "über nächste Woche sprechen" meint die
    # nächste Woche.
    rf"|(?P<w2>\b(?:(?i:übernächste[nr]?) Woche\b(?: (?:am )?(?P<w2_wd>{_WD_RE}){_WD_TAIL})?"
    rf"|(?i:über nächste[nr]?) Woche (?:am )?(?P<w2s_wd>{_WD_RE}){_WD_TAIL}))"
    rf"|(?P<w1>\b{_NEXT} Woche\b(?: (?:am )?(?P<w1_wd>{_WD_RE}){_WD_TAIL})?)"
    rf"|(?P<endnm>\b(?i:Ende) (?:des )?nächsten Monats\b)"
    rf"|(?P<endtm>\b(?i:Ende) (?:des|dieses) Monats\b|\bMonatsende\b)"
    rf"|(?P<endmon>\b(?i:Ende) (?P<endmon_m>{_MON_RE})\b(?! \d{{4}}))"
    rf"|(?P<wd>\b(?P<wd_pre>(?i:nächste[nmr]?|kommende[nmr]?|diese[nmr]?|bis|ab|am|zum)) "
    rf"(?P<wd_day>{_WD_RE}){_WD_TAIL})"
    rf"|(?P<dayafter>\b(?i:übermorgen)\b)"
    # nur kleingeschrieben: "Guten Morgen" und "Morgen" am Satzanfang bleiben unberührt
    rf"|(?P<tomorrow>\bmorgen\b)"
    rf"|(?P<today>\b(?i:heute)\b)"
    # "9. Dezember" ohne Jahr
    rf"|(?P<daymon>\b(?P<dm_d>\d{{1,2}})\. (?P<dm_m>{_MON_RE})\b(?! \d{{4}}))"
)

# ── Umfeld einer Angabe ─────────────────────────────────────────────────────

# Direkt dahinter steht schon ein Datum: "am Freitag, den 18. Dezember", "Freitag, 18.12."
# (aber nicht bei einer Uhrzeit: "am Montag, 9.30 Uhr")
_EXPLICIT_DATE_AFTER = re.compile(
    rf",? (?:de[nmr] )?\d{{1,2}}\.(?: ?\d{{1,2}}\.| (?:{_MON_RE})\b)")
# "heute morgen", "am Montag morgen", "jeden morgen": Tageszeit, nicht der nächste Tag
_DAYTIME_BEFORE = re.compile(
    rf"\b(?:guten|heute|gestern|vorgestern|übermorgen|jeden|am|{_WD_RE})\s+$", re.I)
# "immer am Montag", "jeden Freitag": eine Regel, kein Termin
_HABIT_BEFORE = re.compile(
    r"\b(?:immer|jeweils|jeden|jede|stets|regelmäßig|normalerweise|meistens|üblicherweise|"
    r"grundsätzlich)\s+$", re.I)
# "Montag bis Freitag": ebenfalls eine Regel
_WEEKDAY_BEFORE = re.compile(rf"\b(?:{_WD_RE})\s+$")
_TOMORROW_BEFORE = re.compile(r"\b(?:morgen|übermorgen)\s+$", re.I)
_SPAN_AFTER = re.compile(rf" in (?:{_COUNT_RE}|\d+) (?:Wochen?|Tagen)\b", re.I)
_NEAREST_BEFORE = re.compile(r"\b(?:vom|seit dem|seit)\s+$", re.I)
_FUTURE_BEFORE = re.compile(r"\b(?:bis zum|bis|ab dem|ab|zum|spätestens am|spätestens)\s+$", re.I)

_ABBREVIATIONS = {
    "z", "b", "zb", "ca", "bzw", "usw", "nr", "dr", "hr", "fr", "ggf", "evtl", "inkl", "zzgl",
    "max", "min", "tel", "str", "d", "h", "u", "a", "o", "s", "v", "vgl", "etc", "prof", "st",
    "abs", "bspw", "sog", "og", "eg", "ug", "mind", "bzgl", "etwa", "std",
}


def _both_cases(words: str) -> str:
    """'war|kam' → '[Ww]ar|[Kk]am' (auch am Satzanfang erkennen)."""
    return "|".join(f"[{w[0].upper()}{w[0]}]{w[1:]}" for w in words.split("|"))


# Präteritum und Wörter, die klar zurückblicken. "stand" nur kleingeschrieben
# ("der Stand am Montag" ist kein Rückblick).
_PRETERITE = re.compile(
    r"\b(?:" + _both_cases(
        "war|waren|hatte|hatten|wurde|wurden|gab|kam|kamen|konnte|konnten|wollte|wollten|"
        "musste|mussten|durfte|durften|rief|riefen|ging|gingen|lief|liefen|fand|fanden|"
        "lag|lagen|blieb|blieben|begann|begannen|fiel|fielen|sagte|sagten|meinte|meinten|"
        "meldete|meldeten|machte|machten|fragte|fragten|lieferte|lieferten|zeigte|zeigten|"
        "brachte|brachten|wusste|wussten|sah|sahen|nahm|nahmen|schrieb|schrieben|sprach|"
        "sprachen|traf|trafen|hielt|hielten|bekam|bekamen|erhielt|erhielten|fuhr|fuhren|"
        "gestern|vorgestern|neulich|damals|vorhin|seit"
    ) + r"|stand|standen)\b"
    rf"|\b(?:[Ll]etzte[nmrs]?|[Vv]ergangene[nmrs]?) (?:Woche|Monat|Jahr|Mal|{_WD_RE})"
)
# Wörter, die nach vorn zeigen – auch wenn daneben ein Perfekt steht
# ("ist für Montag geplant", "hat gesagt, er will am Montag kommen").
_FUTURE = re.compile(
    r"\b(?:wird|werden|werde|soll|sollen|muss|müssen|will|wollen|kann|können|möchte|möchten|"
    r"kommt|kommen|beginnt|beginnen|startet|starten|findet|finden|liefert|liefern|geht|"
    r"plant|planen|geplant|vorgesehen|angesetzt|terminiert|vereinbart|verabredet|fällig|"
    r"spätestens|bitte)\b", re.I)
_CONDITION = re.compile(r"\b(?:[Ww]enn|[Ff]alls|[Ss]obald)\b")
# Perfekt: Hilfsverb und später ein kleingeschriebenes Partizip. Großgeschriebenes
# ("Geräten", "Angeboten") ist ein Hauptwort, und einige häufige Wörter sehen nur
# aus wie ein Partizip.
_PERFECT = re.compile(
    r"\b(?:[Hh]at|[Hh]aben|[Hh]abe|hast|habt|[Ii]st|[Ss]ind|[Bb]in|seid)\b[^.!?]*?"
    r"\b(?!(?:\w*gegen|eigen\w*|bereit|bereits|bestimmt|erneut|erst|erste[nmrs]?|beste[nmrs]?)\b)"
    r"(?=[a-zäöü])(?:\w*ge\w+(?:t|en)|\w+iert|(?:be|ver|er|ent|zer|emp)\w+(?:t|en))\b"
)


def _tense(part: str) -> str | None:
    """'past', 'future' oder None für einen Satz oder Teilsatz."""
    # "Wenn bis Freitag keiner da war, …" ist eine Bedingung für die Zukunft.
    if _CONDITION.search(part):
        return "future"
    if _PRETERITE.search(part):
        return "past"
    if _FUTURE.search(part):
        return "future"
    if _PERFECT.search(part):
        return "past"
    return None


def _is_sentence_end(text: str, i: int) -> bool:
    """Beendet das Zeichen an Stelle i einen Satz? Nicht nach "z. B.", "ca." oder "18."."""
    if text[i] != ".":
        return True
    if i + 1 < len(text) and not text[i + 1].isspace():
        return False                                   # "18.12.", "z.B."
    j = i
    while j > 0 and text[j - 1].isalnum():
        j -= 1
    word = text[j:i]
    return not (not word or word.isdigit() or len(word) == 1 or word.lower() in _ABBREVIATIONS)


def _part(text: str, start: int, end: int, clause: bool) -> str:
    """Der Satz (oder Teilsatz bis zum nächsten Komma) um text[start:end]."""
    def stops(i: int) -> bool:
        c = text[i]
        if c == "\n":
            return True
        if c in ".!?":
            return _is_sentence_end(text, i)
        return clause and c in ",;:" and (i + 1 >= len(text) or text[i + 1].isspace())

    a = start
    while a > 0 and not stops(a - 1):
        a -= 1
    b = end
    while b < len(text) and not stops(b):
        b += 1
    return text[a:b]


def _context_tense(text: str, start: int, end: int, whole_sentence: bool = True) -> str | None:
    """Zeitbezug der Angabe: erst der Teilsatz, dann – im Zweifel vorsichtig – der Satz."""
    tense = _tense(_part(text, start, end, clause=True))
    if tense or not whole_sentence:
        return tense
    return _tense(_part(text, start, end, clause=False))


# ── Rechnen ─────────────────────────────────────────────────────────────────

def _wd_index(name: str) -> int:
    return 5 if name == "Sonnabend" else WEEKDAYS.index(name)


def _month_end(year: int, month: int) -> datetime.date:
    return datetime.date(year, month, calendar.monthrange(year, month)[1])


def _pick_year(today: datetime.date, candidates: list[datetime.date],
               hint: str | None) -> datetime.date | None:
    """Wählt unter gleichen Daten verschiedener Jahre das gemeinte aus.

    hint: 'past' (Rückblick), 'future' ("bis zum …"), 'nearest' ("vom …", "seit …")
    oder None. Ohne Hinweis gilt: ein Datum in den nächsten 180 Tagen, sonst eines
    aus den letzten 60 Tagen, sonst keines – dann ist nicht zu entscheiden.
    """
    prev = max((d for d in candidates if 0 <= (today - d).days <= 366), default=None)
    nxt = min((d for d in candidates if 0 <= (d - today).days <= 366), default=None)
    if hint == "past":
        return prev
    if hint == "future":
        return nxt
    back = (today - prev).days if prev else None
    ahead = (nxt - today).days if nxt else None
    if hint == "nearest":
        if back is None or (ahead is not None and ahead <= back):
            return nxt
        return prev
    if ahead is not None and ahead <= 180:
        return nxt
    if back is not None and back <= 60:
        return prev
    return None


def annotate_dates(text: str, today: datetime.date | None = None) -> str:
    """Schreibt hinter relative Zeitangaben das ausgerechnete Datum in Klammern."""
    if not text:
        return text
    today = today or datetime.date.today()
    monday = today - datetime.timedelta(days=today.weekday())
    delta = datetime.timedelta

    def with_year(m: re.Match, candidates: list[datetime.date]) -> datetime.date | None:
        before = text[:m.start()]
        if _NEAREST_BEFORE.search(before):
            return _pick_year(today, candidates, "nearest")
        if _FUTURE_BEFORE.search(before):
            return _pick_year(today, candidates, "future")
        # Der Zeitbezug des Satzes entscheidet nur, wenn der Abstand zu heute es
        # nicht tut – er ist zu unsicher ("ist am 14. gesperrt" ist kein Rückblick).
        return (_pick_year(today, candidates, None)
                or _pick_year(today, candidates, _context_tense(text, m.start(), m.end())
                              or "undecided"))

    def compute(m: re.Match) -> tuple[datetime.date | None, str]:
        g = m.groupdict()
        before = text[:m.start()]
        is_past = lambda: _context_tense(text, m.start(), m.end()) == "past"  # noqa: E731

        # Steht das echte Datum schon dahinter, rechnet die App nichts dazu.
        if not (g["daymon"] or g["endmon"]) and _EXPLICIT_DATE_AFTER.match(text, m.end()):
            return None, ""

        if g["wdw"]:
            weeks = 2 if g["wdw_which"].lower().startswith("über") else 1
            return monday + delta(weeks=weeks, days=_wd_index(g["wdw_day"])), ""
        if g["wdin"]:
            if _HABIT_BEFORE.search(before) or is_past():
                return None, ""
            return monday + delta(weeks=_COUNT[g["wdin_n"]], days=_wd_index(g["wdin_day"])), ""
        if g["inw"]:
            if _TOMORROW_BEFORE.search(before) or is_past():
                return None, ""
            n = _COUNT[g["inw_n"]]
            if g["inw_wd"]:
                return monday + delta(weeks=n, days=_wd_index(g["inw_wd"])), ""
            return today + delta(weeks=n), ""
        if g["ind"]:
            if _TOMORROW_BEFORE.search(before) or is_past():
                return None, ""
            return today + delta(days=_COUNT.get(g["ind_n"]) or int(g["ind_n"])), ""
        if g["endnw"]:
            return monday + delta(days=11), ""       # Freitag der nächsten Woche
        if g["startnw"]:
            return monday + delta(days=7), ""
        if g["endtw"]:
            # Am Wochenende ist der Freitag dieser Woche schon vorbei.
            return (monday + delta(days=4), "") if today.weekday() <= 4 else (None, "")
        if g["w2"] or g["w1"]:
            n = 2 if g["w2"] else 1
            wd = g["w2_wd"] or g["w2s_wd"] or g["w1_wd"]
            if wd:
                return monday + delta(weeks=n, days=_wd_index(wd)), ""
            return monday + delta(weeks=n), "Woche ab "
        if g["endnm"]:
            return _month_end(today.year + (today.month == 12), today.month % 12 + 1), ""
        if g["endtm"]:
            return _month_end(today.year, today.month), ""
        if g["endmon"]:
            month = MONTHS.index(g["endmon_m"]) + 1
            ends = [_month_end(y, month) for y in (today.year - 1, today.year, today.year + 1)]
            return with_year(m, ends), ""
        if g["wd"]:
            pre = g["wd_pre"].lower()
            target = _wd_index(g["wd_day"])
            if _HABIT_BEFORE.search(before):
                return None, ""
            if pre == "bis" and _WEEKDAY_BEFORE.search(before):
                return None, ""                      # "Montag bis Freitag"
            if pre == "am" or pre.startswith("diese"):
                # Kann auch zurückliegen oder heute meinen – dann nichts anhängen.
                if target == today.weekday() or is_past():
                    return None, ""
            elif pre in ("bis", "ab", "zum"):
                if _context_tense(text, m.start(), m.end(), whole_sentence=False) == "past":
                    return None, ""
            return today + delta(days=(target - today.weekday() - 1) % 7 + 1), ""
        if g["dayafter"]:
            return today + delta(days=2), ""
        if g["tomorrow"]:
            if _DAYTIME_BEFORE.search(before) or _SPAN_AFTER.match(text, m.end()):
                return None, ""
            return today + delta(days=1), ""
        if g["today"]:
            return today, ""
        if g["daymon"]:
            day, month = int(g["dm_d"]), MONTHS.index(g["dm_m"]) + 1
            dates = []
            for year in (today.year - 1, today.year, today.year + 1):
                try:
                    dates.append(datetime.date(year, month, day))
                except ValueError:
                    pass                             # 29. Februar, 31. April
            return with_year(m, dates), ""
        return None, ""

    def replace(m: re.Match) -> str:
        try:
            d, prefix = compute(m)
        except (OverflowError, ValueError):
            return m.group(0)
        if d is None:
            return m.group(0)
        return f"{m.group(0)} ({prefix}{d:%d.%m.%Y})"

    return _PATTERN.sub(replace, text)
