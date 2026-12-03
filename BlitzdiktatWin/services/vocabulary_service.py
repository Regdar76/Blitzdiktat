# Copyright (c) 2026 Thorben Meier. MIT License.
"""
Persistentes Vokabular – und dafür sorgen, dass es auch wirkt.

Gespeichert in %APPDATA%/Blitzdiktat:
  vocabulary.json              Liste der richtigen Schreibweisen (Namen, Fachbegriffe)
  vocabulary_corrections.json  bekannte Fehlschreibungen → richtige Schreibweise
  vocabulary_auto.json         Begriffe, die die App selbst gelernt hat und die der Nutzer
                               noch nicht bestätigt hat (klein geschrieben)

Das Vokabular wirkt an zwei Stellen:

1. Als Hinweis an die Spracherkennung (siehe ``prompt_terms``). Das ist nur ein
   schwacher Hinweis – Whisper schreibt "Torben" trotzdem oft ohne h.
2. Als Korrektur NACH der Erkennung (``apply``). Erst sie macht das Vokabular
   verlässlich:
     a) Ersetzungen "falsch -> richtig" wirken immer ("Torben" → "Thorben",
        "github" → "GitHub", "z.B." → "zum Beispiel").
     b) Großgeschriebene Wörter ab fünf Buchstaben, die sich von einem bestätigten
        Begriff nur durch th/t, ph/f oder y/i unterscheiden, werden auf die Schreibweise
        des Vokabulars gebracht (Torben → Thorben, Stefan → Stephan, Meyer → Meier).
        Bewusst eng: Gröbere Regeln (Doppelbuchstaben, Dehnungs-h, ie/i, ai/ei, ß/ss,
        C/K) haben normale Wörter verfälscht – "kann" zu "Kahn", "Kollege" zu "College",
        "Kraft" zu "Craft". Dafür gibt es a).
        Auch th/t, ph/f, y/i trennen manchmal zwei echte Wörter (Freitag/Freytag,
        Kaiser/Kayser, Stile/Style, Taler/Thaler, Grafen/Graphen). Bekannte Alltagswörter
        (``_EVERYDAY_WORDS``) werden deshalb nie angeglichen; wer so heißt, braucht eine
        ausdrückliche Zeile "Kaiser -> Kayser". Stehen beide Schreibweisen in der Liste,
        wird ebenfalls nicht geraten.
     c) Mehrteilige bestätigte Begriffe werden vereinheitlicht ("Online KI" →
        "Online-KI") – nur, wenn zwischen den Teilen ein Leerzeichen oder Bindestrich
        steht. Zusammengeschriebenes bleibt ("Vorort" ist nicht "Vor-Ort", "Dach" nicht
        "D-A-CH"); wer "Email" → "E-Mail" will, trägt "Email -> E-Mail" ein.

Nie umgeschrieben werden Mail- und Webadressen, Pfade, Dateinamen, Hashtags, Bezeichner
mit Unterstrich und Wörter direkt neben Ziffern ("10ms", "torben76") – es sei denn, eine
Ersetzung nennt genau diese Stelle als falsche Form ("k8s -> Kubernetes").

Den Text umschreiben (b und c) dürfen nur bestätigte Begriffe: die der Nutzer in den
Einstellungen eingetragen oder mit "Speichern" bestätigt hat. Was die App selbst
dazugelernt hat, ist bis dahin nur Hinweis für die Spracherkennung – sie lernt auch
falsch Erkanntes ("Torben"), und das würde sonst richtig erkannte Wörter verfälschen.
Fehlt vocabulary_auto.json (Vokabular aus einer älteren Version), gilt alles
Vorhandene als unbestätigt.

Die in den Einstellungen gespeicherte Liste ist die ganze Wahrheit: Was dort nicht
(mehr) steht, gibt es nicht – auch keine Ersetzung. Verschwindet beim Speichern eine
Schreibweise, die nur eine Variante eines verbleibenden Begriffs ist (Torben gelöscht,
Thorben bleibt), entsteht daraus einmalig eine sichtbare Zeile "torben -> Thorben", die
sich wie jede andere wieder löschen lässt.

Alle Zugriffe laufen unter einer Sperre; geschrieben wird über eine Nebendatei.
Eine Datei, die sich nicht lesen lässt, wird nie mit "leer" überschrieben: Ist sie
beschädigt, wird sie vor dem Schreiben als "*.kaputt-<Zeit>" beiseitegelegt; ist sie
gesperrt, wird nicht geschrieben.
"""

import bisect
import functools
import itertools
import json
import os
import re
import threading
import time

MAX_TERMS = 150
# Whisper liest höchstens rund 220 Tokens Hinweis; lange Listen würden vorn abgeschnitten.
PROMPT_MAX_TERMS = 60
PROMPT_MAX_CHARS = 500
# Was die App selbst lernt, ist ein Name oder Fachbegriff – kein ganzer Satz.
LEARN_MAX_CHARS = 60
_ARROW = re.compile(r"\s*(?:->|=>|→|⇒)\s*")
_WORD = re.compile(r"[^\W\d_]+")
_SEPARATOR = re.compile(r"[\s\-]+")

# Eine Sperre für alles Lesen und Schreiben: Im Hintergrund wird gelernt, während ein
# Diktat läuft oder der Nutzer in den Einstellungen speichert.
_LOCK = threading.RLock()


class VocabularyWriteError(OSError):
    """Das Vokabular konnte nicht gespeichert werden (Datei gesperrt, schreibgeschützt …)."""


def _folder() -> str:
    base = os.environ.get("APPDATA", os.path.expanduser("~"))
    folder = os.path.join(base, "Blitzdiktat")
    os.makedirs(folder, exist_ok=True)
    return folder


def _vocab_path() -> str:
    return os.path.join(_folder(), "vocabulary.json")


def _corrections_path() -> str:
    return os.path.join(_folder(), "vocabulary_corrections.json")


def _auto_path() -> str:
    return os.path.join(_folder(), "vocabulary_auto.json")


# ── Lesen ───────────────────────────────────────────────────────────────────

_OK, _MISSING, _BROKEN, _LOCKED = "ok", "fehlt", "beschädigt", "gesperrt"
_RETRIES = 6
_RETRY_WAIT = 0.05      # Virenscanner und andere Leser geben eine Datei nach Millisekunden frei


def _read(path: str, kind: type) -> tuple[str, object]:
    """Liest eine JSON-Datei. Rückgabe: (Zustand, Inhalt).

    "fehlt" und "beschädigt" und "gesperrt" werden unterschieden – nur so lässt sich
    verhindern, dass ein Lesefehler als leeres Vokabular zurückgeschrieben wird.
    utf-8-sig: Von Hand bearbeitete Dateien tragen unter Windows oft ein BOM.
    """
    for _ in range(_RETRIES):
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except FileNotFoundError:
            return _MISSING, None
        except PermissionError:
            time.sleep(_RETRY_WAIT)
            continue
        except (ValueError, RecursionError):
            return _BROKEN, None
        except OSError:
            return _LOCKED, None
        return (_OK, data) if isinstance(data, kind) else (_BROKEN, None)
    return _LOCKED, None


def _clean_term(value) -> str:
    """Ein Begriff ist eine Zeile Text ohne Pfeil – sonst würde er in den Einstellungen
    beim nächsten Speichern als Ersetzung oder als zwei Begriffe gelesen."""
    if not isinstance(value, str):
        return ""
    term = value.strip()
    if not term or "\n" in term or "\r" in term or _ARROW.search(term):
        return ""
    return term


def _load_terms() -> tuple[str, list[str]]:
    status, data = _read(_vocab_path(), list)
    terms: list[str] = []
    seen: set[str] = set()
    for item in data or []:
        term = _clean_term(item)
        if term and term.lower() not in seen:
            seen.add(term.lower())
            terms.append(term)
    return status, terms


def _load_corrections() -> tuple[str, dict[str, str]]:
    status, data = _read(_corrections_path(), dict)
    corrections: dict[str, str] = {}
    for wrong, right in (data or {}).items():
        if isinstance(wrong, str) and isinstance(right, str) and wrong.strip() and right.strip():
            corrections[wrong.strip().lower()] = right.strip()
    return status, corrections


def _load_auto(terms: list[str]) -> tuple[str, set[str]]:
    """Gibt es die Merkdatei nicht (oder ist sie unlesbar), gilt alles als selbst gelernt."""
    status, data = _read(_auto_path(), list)
    if status == _OK:
        return status, {t.strip().lower() for t in data if isinstance(t, str) and t.strip()}
    return status, {t.lower() for t in terms}


def get_learned_terms() -> list[str]:
    with _LOCK:
        return _load_terms()[1]


def get_corrections() -> dict[str, str]:
    """Fehlschreibung (klein geschrieben) → richtige Schreibweise."""
    with _LOCK:
        return _load_corrections()[1]


def get_auto_terms() -> set[str]:
    """Selbst gelernte, noch nicht bestätigte Begriffe (klein geschrieben).

    Gibt es die Datei nicht, stammt das Vokabular aus einer älteren Version: Dann hat
    der Nutzer noch nichts bestätigt, und alles Vorhandene gilt als selbst gelernt.
    """
    with _LOCK:
        return _load_auto(_load_terms()[1])[1]


# ── Schreiben ───────────────────────────────────────────────────────────────

_tmp_counter = itertools.count()


def _retry(action):
    """Führt einen Dateizugriff aus; bei "Zugriff verweigert" kurz warten und wiederholen."""
    last: OSError | None = None
    for _ in range(_RETRIES):
        try:
            return action()
        except PermissionError as error:
            last = error
            time.sleep(_RETRY_WAIT)
    raise last  # type: ignore[misc]


def _set_aside_if_unreadable(path: str, kind: type) -> None:
    """Eine beschädigte Datei wird vor dem Überschreiben beiseitegelegt, nicht verworfen."""
    status = _read(path, kind)[0]
    if status == _LOCKED:
        raise VocabularyWriteError(f"{os.path.basename(path)} ist gesperrt und wird nicht überschrieben.")
    if status != _BROKEN or os.path.getsize(path) == 0:
        return
    backup = f"{path}.kaputt-{time.strftime('%Y%m%d-%H%M%S')}"
    number = 1
    while os.path.exists(backup):
        number += 1
        backup = f"{path}.kaputt-{time.strftime('%Y%m%d-%H%M%S')}-{number}"
    _retry(lambda: os.replace(path, backup))


def _write_all(items: list[tuple[str, object]]) -> None:
    """Schreibt mehrere Dateien in der angegebenen Reihenfolge.

    Erst alles vollständig in Nebendateien, dann ersetzen – ein Abbruch mitten im
    Schreiben hinterließe sonst eine halbe Datei. Schlägt etwas fehl: VocabularyWriteError.
    """
    with _LOCK:
        pending: list[str] = []
        try:
            for path, data in items:
                tmp = f"{path}.{os.getpid()}-{threading.get_ident()}-{next(_tmp_counter)}.tmp"
                pending.append(tmp)
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            for (path, data), tmp in zip(items, list(pending)):
                _set_aside_if_unreadable(path, type(data))
                _retry(lambda tmp=tmp, path=path: os.replace(tmp, path))
                pending.remove(tmp)
        except VocabularyWriteError:
            raise
        except OSError as error:
            raise VocabularyWriteError(f"Vokabular konnte nicht gespeichert werden: {error}") from error
        finally:
            for tmp in pending:
                try:
                    os.remove(tmp)
                except OSError:
                    pass


def _write(path: str, data) -> None:
    _write_all([(path, data)])


def clear() -> None:
    """Löscht Begriffe und Ersetzungen. Wirft VocabularyWriteError, wenn das nicht gelingt."""
    # Merkdatei zuletzt: Bricht es dazwischen ab, gilt nichts fälschlich als bestätigt.
    _write_all([(_vocab_path(), []), (_corrections_path(), {}), (_auto_path(), [])])


# ── Schreibweisen vergleichen ───────────────────────────────────────────────

# Nur Unterschiede, die fast nie zwei verschiedene deutsche Wörter trennen.
_ORTHO_RULES = [("ph", "f"), ("th", "t"), ("y", "i")]
# c/k am Wortanfang vor a, o, u, l, r (Carstens/Karstens, Carl/Karl). Nur noch, um Varianten
# beim Lernen und im Hinweis zu erkennen – NICHT mehr zum Umschreiben: "Kollege" ist nicht
# "College", "Kraft" nicht "Craft", "Klick" nicht "Click".
_C_NOT_CH = re.compile(r"^c(?=[aoulr])")
FUZZY_MIN_LEN = 5

# Alltagswörter, die sich nur durch th/t, ph/f oder y/i von einem Namen oder Fachwort
# unterscheiden (Freitag/Freytag, Kaiser/Kayser, Teile/Theile, Taler/Thaler, Demut/Demuth,
# Grafen/Graphen, Stile/Style …). Sie werden nie automatisch angeglichen. Die Liste kann
# nicht vollständig sein; für alles Weitere gibt es Zeilen "falsch -> richtig".
_EVERYDAY_WORDS = frozenset("""
    freitag freitags kaiser kaisers heide heiden stein steine steinen klein kleine kleiner
    kleinen kleines kleinem preis preise preisen preises weise weisen feier feiern feierabend
    freier freie freien freies schreier dreier geier seiler meine meiner meinen meinem meines
    leider
    taler talern toren roter roten rotes rotem werter hüter guter güter gütern raten teile
    teilen demut hochmut anmut unmut wermut armut großmut wehmut übermut sanftmut kleinmut
    langmut missmut gleichmut hausrat landrat vorrat beirat ratgeber
    grafen fasen faser fasern elefant elefanten westfalen
    stile stilen sinne sinnen termen
    phase phasen graph graphen style styles therme thermen typen
""".split())


def ortho_key(word: str) -> str:
    """Gleicher Schlüssel = gleiches Wort in anderer Schreibweise (Thorben/Torben, Meier/Meyer).

    Der Schlüssel für das Umschreiben in ``apply`` – enger als ``_variant_key``."""
    w = word.lower()
    for old, new in _ORTHO_RULES:
        w = w.replace(old, new)
    return w


def _variant_key(term: str) -> str:
    """Großzügiger Schlüssel, um Varianten NICHT dazuzulernen und nicht doppelt als Hinweis
    zu schicken: zusätzlich C/K am Anfang (Carstens/Karstens) und ohne Trennzeichen
    (Online KI / Online-KI / OnlineKI, Email / E-Mail)."""
    return _C_NOT_CH.sub("k", ortho_key(_SEPARATOR.sub("", term)))


def _fuzzy_ok(word: str) -> bool:
    """Nur Namen und Begriffe: großgeschrieben und lang genug (nicht "Tor" → "Thor")."""
    return len(word) >= FUZZY_MIN_LEN and word[:1].isupper()


def is_variant(a: str, b: str) -> bool:
    """Zwei einzelne Wörter, die sich nur in der Schreibweise unterscheiden."""
    a, b = a.strip(), b.strip()
    if not a or not b or a.lower() == b.lower() or not _single_word(a) or not _single_word(b):
        return False
    return _variant_key(a) == _variant_key(b)


def _single_word(term: str) -> bool:
    return bool(_WORD.fullmatch(term))


def _one_word(term: str) -> bool:
    """Ein Wort im Sinne der Sprache, auch mit Bindestrich ("E-Mail") – aber ohne Leerzeichen
    und ohne Satzzeichen am Ende ("Thorben Meier" und "Abt." sind es nicht)."""
    return term[-1:].isalpha() and not any(c.isspace() for c in term)


# ── Lernen ──────────────────────────────────────────────────────────────────

def _learnable(value) -> str:
    """Was die App selbst lernen darf: ein kurzer Text mit Buchstaben, eine Zeile, kein Pfeil."""
    term = _clean_term(value)
    if not term or len(term) > LEARN_MAX_CHARS or "\t" in term or not _WORD.search(term):
        return ""
    return term


def add_terms(terms: list[str], known_terms: list[str] | None = None) -> None:
    """Nimmt automatisch gelernte Begriffe auf – aber keine Fehlschreibungen und
    keine anderen Schreibweisen von Begriffen, die schon bekannt sind.

    known_terms: Begriffe, die der Nutzer anderswo selbst eingetragen hat (Feld
    "Eigennamen / Fachbegriffe"). Sie und ihre Varianten werden nicht dazugelernt.

    Lernen ist Beiwerk: Lässt sich nicht lesen oder schreiben, passiert nichts (keine
    Ausnahme) – insbesondere wird nie ein unlesbares Vokabular überschrieben.
    """
    if not terms:
        return
    with _LOCK:
        vocab_status, existing = _load_terms()
        corrections_status, corrections = _load_corrections()
        auto_status, auto = _load_auto(existing)
        if _LOCKED in (vocab_status, corrections_status, auto_status):
            return
        known = [t for t in (known_terms or []) if isinstance(t, str) and t.strip()]
        seen = {t.lower() for t in existing} | {t.strip().lower() for t in known}
        keys = {_variant_key(t) for t in [*existing, *known]}
        new_terms: list[str] = []
        for raw in terms:
            term = _learnable(raw)
            if not term:
                continue
            low, key = term.lower(), _variant_key(term)
            if low in seen or low in corrections or key in keys:
                continue                                # schon bekannt, Fehlschreibung oder Variante
            seen.add(low)
            keys.add(key)
            new_terms.append(term)
        if not new_terms:
            return
        merged = existing + new_terms
        # Selbst Gelerntes ist unbestätigt: Hinweis für die Spracherkennung, aber kein Umschreiben.
        auto = auto | {t.lower() for t in new_terms}
        # Obergrenze: Es fällt zuerst das älteste Unbestätigte heraus – nie ein bestätigter Begriff.
        over = len(merged) - MAX_TERMS
        if over > 0:
            dropped: set[str] = set()
            for term in merged:
                if over <= 0:
                    break
                if term.lower() in auto:
                    dropped.add(term.lower())
                    over -= 1
            merged = [t for t in merged if t.lower() not in dropped]
            if not any(t.lower() not in dropped for t in new_terms):
                return                                  # kein Platz: alles Bestätigte bleibt
        try:
            # Merkdatei zuerst: Bricht es dazwischen ab, gilt Neues als unbestätigt statt bestätigt.
            _write_all([
                (_auto_path(), sorted(auto & {t.lower() for t in merged})),
                (_vocab_path(), merged),
            ])
        except VocabularyWriteError:
            pass


def parse_user_lines(lines: list[str]) -> tuple[list[str], dict[str, str]]:
    """Zeilen der Vokabelliste: "Begriff" oder "falsch -> richtig".

    Gilt der letzte Pfeil der Zeile; ein Begriff enthält also nie einen Pfeil, und die
    Liste bleibt beim erneuten Speichern, wie sie ist. "github -> GitHub" (nur Groß-/
    Kleinschreibung) ist eine vollwertige Ersetzung.
    """
    terms: list[str] = []
    corrections: dict[str, str] = {}
    seen: set[str] = set()

    def add(term: str) -> None:
        if term and term.lower() not in seen:
            seen.add(term.lower())
            terms.append(term)

    for line in lines:
        line = line.strip()
        if not line:
            continue
        arrows = list(_ARROW.finditer(line))
        if not arrows:
            add(line)
            continue
        wrong, right = line[:arrows[-1].start()].strip(), line[arrows[-1].end():].strip()
        if wrong and right:
            if wrong != right:
                corrections[wrong.lower()] = right
            add(right)
        else:
            add(_ARROW.sub(" ", wrong or right).strip())    # "Torben ->" ist einfach "Torben"
    return terms, corrections


def save_user_list(lines: list[str]) -> tuple[int, int]:
    """Speichert die vom Nutzer bearbeitete Liste. Rückgabe: (Begriffe, Korrekturen).

    Die Liste ist die ganze Wahrheit: Eine Ersetzung, die nicht mehr in ihr steht, ist
    gelöscht. Einzige Ausnahme, und nur im Moment des Löschens: Verschwindet eine
    Schreibweise, die bloß eine Variante eines verbleibenden Begriffs ist (Torben
    gelöscht, Thorben bleibt), wird daraus eine Zeile "torben -> Thorben" – sonst käme
    die falsche Schreibweise beim nächsten Diktat wieder. Auch sie lässt sich löschen.

    Wirft VocabularyWriteError, wenn nicht gespeichert werden konnte.
    """
    with _LOCK:
        old_terms = _load_terms()[1]
        terms, corrections = parse_user_lines(lines)
        terms = terms[-MAX_TERMS:]
        kept = {t.lower() for t in terms}
        by_key = {_variant_key(t): t for t in terms if _single_word(t)}
        for old in old_terms:
            # Nur Namen und Begriffe (groß, lang genug) – sonst würde aus einem gelöschten
            # "Tor" neben "Thor" die Korrektur "tor -> Thor", und "Das Tor" wäre dahin.
            if old.lower() in kept or not _single_word(old) or not _fuzzy_ok(old):
                continue
            right = by_key.get(_variant_key(old))
            if right and old.lower() not in corrections:
                corrections[old.lower()] = right
        # Hat der Nutzer die falsche Form selbst als Begriff eingetragen, gilt der Begriff.
        # (Bei "github -> GitHub" ist die falsche Form derselbe Begriff: Das bleibt.)
        corrections = {w: r for w, r in corrections.items() if w not in kept or r.lower() == w}
        # Merkdatei zuletzt: Der Nutzer hat die Liste gesehen und gespeichert – bestätigt ist
        # sie erst, wenn sie auch wirklich auf der Platte steht.
        _write_all([(_vocab_path(), terms), (_corrections_path(), corrections), (_auto_path(), [])])
        return len(terms), len(corrections)


def user_lines() -> list[str]:
    """Die Liste so, wie sie in den Einstellungen steht (Begriffe, dann Korrekturen)."""
    with _LOCK:
        lines = list(_load_terms()[1])
        lines += [f"{wrong} -> {right}" for wrong, right in sorted(_load_corrections()[1].items())]
    return lines


# ── Hinweis an die Spracherkennung ──────────────────────────────────────────

def prompt_terms(terms: list[str]) -> list[str]:
    """Begriffe, die als Hinweis an Whisper gehen: ohne Doppelte, auf eine Länge
    begrenzt, die Whisper auch wirklich liest.

    Reihenfolge: erst die übergebenen und die bestätigten Begriffe (Übergebenes zuerst),
    dann das selbst Gelernte, das Neueste voran. Das gelernte Vokabular wird hier selbst
    dazugenommen – der Aufrufer muss es nicht mitgeben.
    """
    with _LOCK:
        learned = _load_terms()[1]
        wrong = _load_corrections()[1]
        auto = _load_auto(learned)[1]
    given = [t.strip() for t in [*(terms or []), *learned] if isinstance(t, str) and t.strip()]
    confirmed = [t for t in given if t.lower() not in auto]
    unconfirmed = [t for t in given if t.lower() in auto]
    out: list[str] = []
    seen: set[str] = set()
    keys: set[str] = set()
    size = 0
    for term in [*confirmed, *reversed(unconfirmed)]:
        low = term.lower()
        if low in seen or (low in wrong and wrong[low] != term):
            continue                                    # doppelt oder bekannte Fehlschreibung
        # Zwei Schreibweisen desselben Wortes im Hinweis (Thorben UND Torben) lassen
        # Whisper die falsche wählen – gemessen. Nur die erste geht mit.
        key = _variant_key(term)
        if key in keys:
            continue
        if len(out) >= PROMPT_MAX_TERMS:
            break
        if size + len(term) + 2 > PROMPT_MAX_CHARS:
            continue                                    # zu lang – ein kürzerer passt vielleicht noch
        seen.add(low)
        keys.add(key)
        out.append(term)
        size += len(term) + 2
    return out


# ── Korrektur nach der Erkennung ────────────────────────────────────────────

# Stellen, die nie umgeschrieben werden. Gesucht wird in zwei Schritten, damit es auch bei
# sehr langen "Wörtern" linear bleibt: erst die Kandidaten (durch Leerraum begrenzte Stücke
# mit @, \, /, _, #, einer Ziffer oder einem Punkt mitten im Stück), dann je Kandidat.
_CANDIDATE = re.compile(r"(?<!\S)(?=\S*?(?:[@\\/_#\d]|\.\w))\S+")
# Das ganze Stück ist geschützt: Mailadresse/@Name, Pfad mit \, Bezeichner mit _, Webadresse,
# Hashtag, Laufwerkspfad mit /, www.…, Pfad, der mit /, ~/, ./ oder ../ beginnt.
_WHOLE = re.compile(
    r"""[@\\_]|://|\#\w|(?<![^\W\d_])[A-Za-z]:/|(?:^|[(\[{"'„‚«<])(?:www\.\w|(?:~|\.{1,2})?/\w)""",
    re.IGNORECASE,
)
# Teile eines Stücks: "wort.wort" (firma.de, datei.docx, torben.meyer – samt dem Rest einer
# Adresse) und Buchstaben direkt an Ziffern (10ms, 22kW, torben76, k8s).
_PARTS = re.compile(
    r"(?<![\w\-])[^\W_]+(?:-[^\W_]+)*(?:\.[^\W_]+(?:-[^\W_]+)*)+(?:[/:?#]\S*)?"
    r"|(?<![^\W_])[^\W\d_]*\d[^\W_]*"
)


def _protected_spans(text: str) -> list[tuple[int, int]]:
    """Adressen, Pfade, Dateinamen, Hashtags, Bezeichner, Ziffern-Wörter – aufsteigend, ohne Überlappung."""
    spans: list[tuple[int, int]] = []
    for candidate in _CANDIDATE.finditer(text):
        token, offset = candidate.group(0), candidate.start()
        if _WHOLE.search(token):
            spans.append((offset, candidate.end()))
            continue
        for part in _PARTS.finditer(token):
            spans.append((offset + part.start(), offset + part.end()))
    return spans


def _touches_protected(spans: list[tuple[int, int]], starts: list[int], start: int, end: int) -> bool:
    """Ragt die Fundstelle in eine geschützte Stelle hinein, ohne sie ganz zu umfassen?

    Ganz umfassen ist erlaubt: Wer "k8s -> Kubernetes" einträgt, meint genau diese Stelle.
    """
    index = max(0, bisect.bisect_right(starts, start) - 1)
    while index < len(spans):
        span_start, span_end = spans[index]
        if span_start >= end:
            return False
        if span_end > start and not (start <= span_start and span_end <= end):
            return True
        index += 1
    return False


@functools.lru_cache(maxsize=1024)
def _loose_pattern(phrase: str) -> re.Pattern:
    """Die Schreibweise als Muster: Leerzeichen und Bindestriche zwischen den Teilen gelten gleich."""
    parts = [re.escape(p) for p in _SEPARATOR.split(phrase.strip()) if p]
    return re.compile(r"[ \t\-]+".join(parts) or r"(?!)", re.IGNORECASE)


def _already_right(text: str, start: int, end: int, right: str) -> bool:
    """Steht an der Fundstelle schon die richtige Form? ("Dr" in "Dr.", "Meier" in
    "Thorben Meier" oder "Thorben-Meier"). Sonst würde beim zweiten Durchlauf "Dr.." daraus."""
    pattern = _loose_pattern(right)
    margin = len(right) + 8
    position, stop = max(0, start - margin), min(len(text), end + margin)
    while True:
        found = pattern.search(text, position, stop)
        if not found:
            return False
        if found.start() <= start and end <= found.end():
            return True
        if found.start() > start:
            return False
        position = found.start() + 1


_SKIP_BEFORE = " \t\"'„“”‚‘’»«›‹([{*•-–—"


def _sentence_start(text: str, start: int) -> bool:
    index = start - 1
    while index >= 0 and text[index] in _SKIP_BEFORE:
        index -= 1
    return index < 0 or text[index] in ".!?:…\n\r"


def _fit(right: str, found: str, text: str, start: int, end: int) -> str:
    """Passt die richtige Form an die Fundstelle an: groß am Satzanfang ("Z.B." →
    "Zum Beispiel"), kein doppeltes Satzzeichen ("Andrea." → "Andrea B." statt "Andrea B..")."""
    out = right
    if out[:1].islower() and found[:1].isupper() and _sentence_start(text, start):
        head = _WORD.match(out)
        if head and head.group(0).islower():            # nicht bei "iPhone", "eBay"
            out = out[:1].upper() + out[1:]
    if len(out) > 1 and out[-1] in ".!?,;:" and text[end:end + 1] == out[-1]:
        out = out[:-1]
    return out


def apply(text: str, extra_terms: list[str] | None = None, own_terms: list[str] | None = None) -> str:
    """Bringt den Text auf die Schreibweisen des Vokabulars (siehe Modulbeschreibung).

    own_terms:   Begriffe, die der Nutzer selbst eingetragen hat (Feld "Eigennamen /
                 Fachbegriffe") – sie gelten immer als bestätigt.
    extra_terms: weitere Begriffe; wie das gelernte Vokabular nur bestätigt, wenn sie
                 nicht als selbst gelernt vermerkt sind.

    Mehrfaches Anwenden ändert nichts mehr: Die Workflows rufen es vor und nach der
    Text-KI auf. (Ausnahme: Zeilen, die sich gegenseitig widersprechen – siehe unten.)
    """
    if not text:
        return text
    with _LOCK:
        learned = _load_terms()[1]
        corrections = _load_corrections()[1]
        auto = _load_auto(learned)[1]
    own = [t.strip() for t in (own_terms or []) if isinstance(t, str) and t.strip()]
    others = [t.strip() for t in [*(extra_terms or []), *learned] if isinstance(t, str) and t.strip()]
    confirmed = list(dict.fromkeys([*own, *[t for t in others if t.lower() not in auto]]))
    # Nennt eine Ersetzung einen Begriff als falsche Form ("Thorben -> Thorben M."), gilt die
    # Ersetzung: Auf diese Schreibweise wird nichts angeglichen – sonst änderte der zweite
    # Durchlauf, was der erste hergestellt hat.
    confirmed = [t for t in confirmed if corrections.get(t.lower(), t).lower() == t.lower()]
    if not confirmed and not corrections:
        return text

    # Nur Bestätigtes schützt eine Schreibweise vor dem Angleichen – ein selbst gelerntes
    # "Torben" darf den eingetragenen Begriff "Thorben" nicht aushebeln.
    exact = {t.lower() for t in confirmed}
    by_key: dict[str, str | None] = {}
    for term in confirmed:
        if not _single_word(term) or not _fuzzy_ok(term):
            continue
        key = ortho_key(term)
        # Zwei Begriffe mit gleichem Schlüssel (Meier und Meyer beide gewollt): nicht raten.
        by_key[key] = term if key not in by_key or (by_key[key] or "").lower() == term.lower() else None

    phrases: dict[tuple[str, ...], str | None] = {}
    for term in confirmed:
        if _single_word(term):
            continue
        key = tuple(p.lower() for p in _SEPARATOR.split(term.strip()) if p)
        phrases[key] = term if key not in phrases or (phrases[key] or "").lower() == term.lower() else None

    def once(text: str) -> str:
        spans_of: dict = {"text": None, "spans": [], "starts": []}

        def protected(current: str, start: int, end: int) -> bool:
            if spans_of["text"] is not current:
                spans = _protected_spans(current)
                spans_of.update(text=current, spans=spans, starts=[s for s, _ in spans])
            return bool(spans_of["spans"]) and _touches_protected(spans_of["spans"], spans_of["starts"], start, end)

        def fix_word(match: re.Match) -> str:
            word = match.group(0)
            low = word.lower()
            start, end = match.span()
            new = word
            if low in corrections:
                right = corrections[low]
                if right.lower() == low or not _already_right(text, start, end, right):
                    new = _fit(right, word, text, start, end)
            elif low in exact:
                return word                                  # steht schon richtig im Vokabular
            elif low.endswith("s") and low[:-1] in corrections and _fuzzy_ok(word[:-1]) \
                    and _one_word(corrections[low[:-1]]):
                # Genitiv und Mehrzahl: "Torbens" → "Thorbens", "Emails" → "E-Mails". Nur bei Namen
                # und Begriffen (groß, lang genug) – sonst würde mit "Han -> Hahn" aus "Hans" ein
                # "Hahns" – und nur, wenn die richtige Form ein einzelnes Wort ist: Aus "Servers"
                # mit "Server -> KI Server" wurde "KI KI Servers", aus "Andreas" mit
                # "Andrea -> Andrea B." ein "Andrea B.s".
                right = corrections[low[:-1]]
                if right.lower() != low and not _already_right(text, start, end, right + "s"):
                    new = _fit(right, word, text, start, end) + "s"
            elif _fuzzy_ok(word) and low not in _EVERYDAY_WORDS:
                right = by_key.get(ortho_key(word))
                if right:
                    new = right
                elif low.endswith("s") and low[:-1] not in exact and low[:-1] not in _EVERYDAY_WORDS \
                        and _fuzzy_ok(word[:-1]):
                    right = by_key.get(ortho_key(word[:-1]))
                    if right:
                        new = right + "s"
            if new == word or protected(text, start, end):
                return word
            return new

        text = _WORD.sub(fix_word, text)

        # Korrekturen, deren falsche Form kein einzelnes Wort ist ("KI Server", "z.B.", "k8s").
        # Vorab-Prüfung auf den längsten Teil: Die allermeisten Zeilen kommen im Text gar nicht
        # vor, und eine Teilsuche ist um ein Vielfaches schneller als das Muster.
        lowered = text.lower()
        for wrong, right in corrections.items():
            if _single_word(wrong) or _needle(wrong) not in lowered:
                continue

            def fix_phrase(m: re.Match, r: str = right) -> str:
                found = m.group(0)
                start, end = m.span()
                if protected(m.string, start, end):
                    return found
                if found.lower() != r.lower() and _already_right(m.string, start, end, r):
                    return found
                return _fit(r, found, m.string, start, end)

            changed = _correction_pattern(wrong).sub(fix_phrase, text)
            if changed != text:
                text, lowered = changed, changed.lower()

        # Mehrteilige bestätigte Begriffe: Trennung angleichen ("Online KI" → "Online-KI").
        # Stimmt nur die Groß-/Kleinschreibung nicht, bleibt der Text – am Satzanfang steht
        # "Künstliche Intelligenz" zu Recht groß. Stehen zwei Trennungen desselben Begriffs in
        # der Liste ("Online-KI" und "Online KI"), wird nicht geraten.
        for term in phrases.values():
            if not term or _needle(term) not in lowered:
                continue

            def unify(m: re.Match, r: str = term) -> str:
                found = m.group(0)
                if found.lower() == r.lower() or protected(m.string, m.start(), m.end()):
                    return found
                if r[:1].islower() and found[:1].isupper():
                    return found[:1] + r[1:]
                return r

            changed = _phrase_pattern(term).sub(unify, text)
            if changed != text:
                text, lowered = changed, changed.lower()
        return text

    # Bis sich nichts mehr ändert: Eine Ersetzung kann die falsche Form einer anderen
    # herstellen ("Bsp -> Beispiel" nach "z.B. -> zum Bsp"). Erst das stabile Ergebnis geht
    # hinaus – sonst änderte der zweite Aufruf im Workflow den Text noch einmal.
    first = current = once(text)
    if current == text:
        return text
    for _ in range(_MAX_ROUNDS - 1):
        result = once(current)
        if result == current:
            return current
        current = result
    # Kommt es nicht zur Ruhe, widersprechen sich die Zeilen des Nutzers ("Meier -> Thorben
    # Meier" und "Thorben -> Thorben M." – jeder Durchlauf setzt etwas dazu). Dann bleibt es
    # bei einem einzigen Durchlauf, statt den Text aufzublähen.
    return first


_NEVER = re.compile(r"(?!)")
_MAX_ROUNDS = 4
# Zwischen den Teilen mindestens ein Leerzeichen oder Bindestrich, innerhalb einer Zeile – ein
# Zeilenumbruch trennt. Ohne Trennzeichen passte "D-A-CH" auf "Dach" und "Vor-Ort" auf "Vorort".
_SEPARATORS = r"[ \t\-]+"


@functools.lru_cache(maxsize=1024)
def _needle(phrase: str) -> str:
    """Der längste Teil einer Schreibweise, klein geschrieben – fehlt er im Text, passt auch das Muster nicht."""
    return max((p for p in _SEPARATOR.split(phrase.strip()) if p), key=len, default="").lower()


@functools.lru_cache(maxsize=1024)
def _phrase_pattern(phrase: str) -> re.Pattern:
    parts = [re.escape(p) for p in _SEPARATOR.split(phrase.strip()) if p]
    # Ein "Begriff" ohne Buchstaben ("-") ergäbe ein leeres Muster, das überall passt.
    if len(parts) < 2 or not any(_WORD.search(p) for p in parts):
        return _NEVER
    return re.compile(r"(?<![\w@])" + _SEPARATORS.join(parts) + r"(?![\w@])", re.IGNORECASE)


@functools.lru_cache(maxsize=1024)
def _correction_pattern(wrong: str) -> re.Pattern:
    """Muster für eine falsche Form, die kein einzelnes Buchstabenwort ist."""
    pattern = _phrase_pattern(wrong)
    if pattern is not _NEVER:
        return pattern
    wrong = wrong.strip()
    if not wrong:
        return _NEVER
    # Einteilig mit Ziffern oder Zeichen ("k8s", "z.B.", "&", "geht's"): wörtlich, als Ganzes.
    return re.compile(r"(?<!\w)" + re.escape(wrong) + r"(?!\w)", re.IGNORECASE)
