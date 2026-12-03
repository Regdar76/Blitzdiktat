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
     a) bekannte Fehlschreibungen werden ersetzt ("Torben" → "Thorben"),
     b) großgeschriebene Wörter ab fünf Buchstaben, die sich von einem
        Vokabel-Begriff nur durch th/t, ph/f, y/i oder C/K am Anfang unterscheiden, werden
        auf die Schreibweise des Vokabulars gebracht (Tomas → Thomas, Meyer → Meier).
        Bewusst eng: Mit gröberen Regeln (Doppelbuchstaben, Dehnungs-h, ie/i,
        ai/ei, ß/ss) wurden normale Wörter verfälscht – "kann" zu "Kahn",
        "Miete" zu "Mitte", "mehr" zu "Meer". Für alles andere gibt es a).
     c) mehrteilige Begriffe werden vereinheitlicht ("Online KI" → "Online-KI").

Den Text umschreiben (b und c) dürfen nur bestätigte Begriffe: die der Nutzer in den
Einstellungen eingetragen oder mit "Speichern" bestätigt hat. Was die App selbst
dazugelernt hat, ist bis dahin nur Hinweis für die Spracherkennung – sie lernt auch
falsch Erkanntes ("Torben"), und das würde sonst richtig erkannte Wörter verfälschen.
Fehlt vocabulary_auto.json (Vokabular aus einer älteren Version), gilt alles
Vorhandene als unbestätigt.

Früher lernte die App nach jedem Diktat automatisch Begriffe dazu – auch falsch
erkannte. "Torben" stand dann neben dem korrigierten "Thorben" wieder in der
Liste. ``add_terms`` nimmt deshalb keine Varianten vorhandener Begriffe und
keine bekannten Fehlschreibungen mehr auf; speichert der Nutzer die Liste
(``save_user_list``), wird aus einer entfernten Variante eine Korrektur.
"""

import json
import os
import re

MAX_TERMS = 150
# Whisper liest höchstens rund 220 Tokens Hinweis; lange Listen würden vorn abgeschnitten.
PROMPT_MAX_TERMS = 60
PROMPT_MAX_CHARS = 500
_ARROW = re.compile(r"\s*(?:->|=>|→|⇒)\s*")
_WORD = re.compile(r"[^\W\d_]+")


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


# ── Lesen und Schreiben ─────────────────────────────────────────────────────

def get_learned_terms() -> list[str]:
    try:
        with open(_vocab_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return [t for t in data if isinstance(t, str) and t.strip()] if isinstance(data, list) else []
    except Exception:
        return []


def get_corrections() -> dict[str, str]:
    """Fehlschreibung (klein geschrieben) → richtige Schreibweise."""
    try:
        with open(_corrections_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        return {str(k).lower(): str(v) for k, v in data.items() if str(k).strip() and str(v).strip()}
    except Exception:
        return {}


def get_auto_terms() -> set[str]:
    """Selbst gelernte, noch nicht bestätigte Begriffe (klein geschrieben).

    Gibt es die Datei nicht, stammt das Vokabular aus einer älteren Version: Dann hat
    der Nutzer noch nichts bestätigt, und alles Vorhandene gilt als selbst gelernt.
    """
    try:
        with open(_auto_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return {str(t).lower() for t in data if isinstance(t, str)}
    except FileNotFoundError:
        pass
    except Exception:
        pass
    return {t.lower() for t in get_learned_terms()}


def _write(path: str, data) -> None:
    """Erst vollständig in eine Nebendatei, dann ersetzen – ein Abbruch mitten im
    Schreiben hinterließe sonst eine halbe Datei, die sich als "leer" liest."""
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        pass


def clear() -> None:
    _write(_vocab_path(), [])
    _write(_corrections_path(), {})
    _write(_auto_path(), [])


# ── Schreibweisen vergleichen ───────────────────────────────────────────────

# Nur Unterschiede, die praktisch nie zwei verschiedene deutsche Wörter trennen.
_ORTHO_RULES = [("ph", "f"), ("th", "t"), ("y", "i")]
# c/k nur am Wortanfang und nur vor a, o, u, l, r (Carstens/Karstens, Carl/Karl, Clara/Klara).
# Mitten im Wort trennt es deutsche von englischen Wörtern ("Projekt"/"Project"), und vor
# e, i, y klingt c anders: "Celle" ist nicht "Kelle".
_C_NOT_CH = re.compile(r"^c(?=[aoulr])")
FUZZY_MIN_LEN = 5


def ortho_key(word: str) -> str:
    """Gleicher Schlüssel = gleiches Wort in anderer Schreibweise (Thorben/Torben, Meier/Meyer)."""
    w = word.lower()
    for old, new in _ORTHO_RULES:
        w = w.replace(old, new)
    return _C_NOT_CH.sub("k", w)


def _fuzzy_ok(word: str) -> bool:
    """Nur Namen und Begriffe: großgeschrieben und lang genug (nicht "Tor" → "Thor")."""
    return len(word) >= FUZZY_MIN_LEN and word[:1].isupper()


def is_variant(a: str, b: str) -> bool:
    """Zwei einzelne Wörter, die sich nur in der Schreibweise unterscheiden."""
    a, b = a.strip(), b.strip()
    if not a or not b or a.lower() == b.lower() or not _single_word(a) or not _single_word(b):
        return False
    return ortho_key(a) == ortho_key(b)


def _single_word(term: str) -> bool:
    return bool(_WORD.fullmatch(term))


# ── Lernen ──────────────────────────────────────────────────────────────────

def add_terms(terms: list[str]) -> None:
    """Nimmt automatisch gelernte Begriffe auf – aber keine Fehlschreibungen und
    keine anderen Schreibweisen von Begriffen, die schon im Vokabular stehen."""
    if not terms:
        return
    existing = get_learned_terms()
    corrections = get_corrections()
    auto = get_auto_terms()
    seen = {t.lower() for t in existing}
    keys = {ortho_key(t) for t in existing if _single_word(t)}
    new_terms: list[str] = []
    for term in terms:
        term = (term or "").strip()
        low = term.lower()
        if not term or low in seen or low in corrections:
            continue
        if _single_word(term) and ortho_key(term) in keys:
            continue                                    # Variante eines vorhandenen Begriffs
        seen.add(low)
        if _single_word(term):
            keys.add(ortho_key(term))
        new_terms.append(term)
    if not new_terms:
        return
    merged = existing + new_terms
    if len(merged) > MAX_TERMS:
        merged = merged[-MAX_TERMS:]
    _write(_vocab_path(), merged)
    # Selbst Gelerntes ist unbestätigt: Hinweis für die Spracherkennung, aber kein Umschreiben.
    auto |= {t.lower() for t in new_terms}
    _write(_auto_path(), sorted(auto & {t.lower() for t in merged}))


def parse_user_lines(lines: list[str]) -> tuple[list[str], dict[str, str]]:
    """Zeilen der Vokabelliste: "Begriff" oder "falsch -> richtig"."""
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
        parts = _ARROW.split(line, maxsplit=1)
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            wrong, right = parts[0].strip(), parts[1].strip()
            if wrong.lower() != right.lower():
                corrections[wrong.lower()] = right
            add(right)
        else:
            add(line)
    return terms, corrections


def save_user_list(lines: list[str]) -> tuple[int, int]:
    """Speichert die vom Nutzer bearbeitete Liste. Rückgabe: (Begriffe, Korrekturen).

    Verschwindet dabei eine Schreibweise, die nur eine Variante eines verbleibenden
    Begriffs ist (Torben gelöscht, Thorben bleibt), wird daraus eine Korrektur –
    sonst käme die falsche Schreibweise beim nächsten Diktat wieder.
    """
    old_terms = get_learned_terms()
    old_corrections = get_corrections()
    terms, corrections = parse_user_lines(lines)
    terms = terms[-MAX_TERMS:]
    kept = {t.lower() for t in terms}
    by_key = {ortho_key(t): t for t in terms if _single_word(t)}
    for old in old_terms:
        # Nur Namen und Begriffe (groß, lang genug) – sonst würde aus einem gelöschten
        # "Tor" neben "Thor" die Korrektur "tor -> Thor", und "Das Tor" wäre dahin.
        if old.lower() in kept or not _single_word(old) or not _fuzzy_ok(old):
            continue
        right = by_key.get(ortho_key(old))
        if right and old.lower() not in corrections:
            corrections[old.lower()] = right
    # Früher gelernte Korrekturen behalten, solange ihr Ziel noch im Vokabular steht
    # und der Nutzer die falsche Form nicht selbst als Begriff eingetragen hat.
    for wrong, right in old_corrections.items():
        if right.lower() in kept and wrong not in kept and wrong not in corrections:
            corrections[wrong] = right
    corrections = {w: r for w, r in corrections.items() if w not in kept}
    _write(_vocab_path(), terms)
    _write(_corrections_path(), corrections)
    _write(_auto_path(), [])            # der Nutzer hat die Liste gesehen und gespeichert: bestätigt
    return len(terms), len(corrections)


def user_lines() -> list[str]:
    """Die Liste so, wie sie in den Einstellungen steht (Begriffe, dann Korrekturen)."""
    lines = list(get_learned_terms())
    lines += [f"{wrong} -> {right}" for wrong, right in sorted(get_corrections().items())]
    return lines


# ── Hinweis an die Spracherkennung ──────────────────────────────────────────

def prompt_terms(terms: list[str]) -> list[str]:
    """Begriffe, die als Hinweis an Whisper gehen: ohne Doppelte, auf eine Länge
    begrenzt, die Whisper auch wirklich liest (die ersten Begriffe haben Vorrang)."""
    out: list[str] = []
    seen: set[str] = set()
    keys: set[str] = set()
    wrong = get_corrections()
    size = 0
    for term in terms:
        term = (term or "").strip()
        low = term.lower()
        if not term or low in seen or low in wrong:
            continue
        # Zwei Schreibweisen desselben Wortes im Hinweis (Thorben UND Torben) lassen
        # Whisper die falsche wählen – gemessen. Nur die erste geht mit.
        if _single_word(term):
            key = ortho_key(term)
            if key in keys:
                continue
            keys.add(key)
        if len(out) >= PROMPT_MAX_TERMS or size + len(term) + 2 > PROMPT_MAX_CHARS:
            break
        seen.add(low)
        out.append(term)
        size += len(term) + 2
    return out


# ── Korrektur nach der Erkennung ────────────────────────────────────────────

def _already_right(text: str, start: int, end: int, right: str) -> bool:
    """Steht an der Fundstelle schon die richtige Form? ("Dr" in "Dr.", "Meier" in
    "Thorben Meier"). Sonst würde beim zweiten Durchlauf "Dr.." daraus."""
    low = right.lower()
    first = max(0, start - len(right))
    window = text[first:end + len(right)].lower()
    pos = window.find(low)
    while pos != -1:
        if first + pos <= start and end <= first + pos + len(low):
            return True
        pos = window.find(low, pos + 1)
    return False


def _in_address(text: str, start: int, end: int) -> bool:
    """Teil einer Mail- oder Webadresse oder eines Dateinamens (torben.meyer@firma.de)."""
    before = text[start - 1] if start else ""
    after = text[end:end + 2]
    if before in ("@", "_", "\\") or after[:1] in ("@", "_"):
        return True
    if before == "." and start >= 2 and text[start - 2].isalnum():
        return True
    return after[:1] == "." and len(after) > 1 and after[1].isalnum()


def apply(text: str, extra_terms: list[str] | None = None) -> str:
    """Bringt den Text auf die Schreibweisen des Vokabulars (siehe Modulbeschreibung).

    Mehrfaches Anwenden ändert nichts mehr: Die Workflows rufen es vor und nach der
    Text-KI auf.
    """
    if not text:
        return text
    terms = list(dict.fromkeys([*(extra_terms or []), *get_learned_terms()]))
    corrections = get_corrections()
    if not terms and not corrections:
        return text

    auto = get_auto_terms()
    confirmed = [t for t in terms if t.lower() not in auto]
    exact = {t.lower() for t in terms}
    by_key: dict[str, str | None] = {}
    for term in confirmed:
        if not _single_word(term) or not _fuzzy_ok(term):
            continue
        key = ortho_key(term)
        # Zwei Begriffe mit gleichem Schlüssel (Meier und Meyer beide gewollt): nicht raten.
        by_key[key] = term if key not in by_key or (by_key[key] or "").lower() == term.lower() else None

    def fix_word(match: re.Match) -> str:
        word = match.group(0)
        low = word.lower()
        if _in_address(text, match.start(), match.end()):
            return word
        if low in corrections:
            right = corrections[low]
            return word if _already_right(text, match.start(), match.end(), right) else right
        if low in exact:
            return word                                  # steht schon richtig im Vokabular
        # Genitiv: "Torbens" → "Thorbens". Nur bei Namen (groß, lang genug) – sonst würde
        # mit "Han -> Hahn" aus "Hans" ein "Hahns".
        if low.endswith("s") and low[:-1] in corrections and _fuzzy_ok(word[:-1]):
            right = corrections[low[:-1]]
            return word if right.lower() == low else right + "s"
        if not _fuzzy_ok(word):
            return word
        right = by_key.get(ortho_key(word))
        if right:
            return right
        if low.endswith("s") and low[:-1] not in exact and _fuzzy_ok(word[:-1]):
            right = by_key.get(ortho_key(word[:-1]))
            if right:
                return right + "s"
        return word

    text = _WORD.sub(fix_word, text)

    # Korrekturen, deren falsche Form kein einzelnes Wort ist ("KI Server", "z.B.", "k8s").
    for wrong, right in corrections.items():
        if _single_word(wrong):
            continue

        def fix_phrase(m: re.Match, r: str = right) -> str:
            if _already_right(m.string, m.start(), m.end(), r) or _in_address(m.string, m.start(), m.end()):
                return m.group(0)
            return r

        text = _correction_pattern(wrong).sub(fix_phrase, text)

    # Mehrteilige bestätigte Begriffe: Trennung angleichen ("Online KI" → "Online-KI").
    # Stimmt nur die Groß-/Kleinschreibung nicht, bleibt der Text – am Satzanfang steht
    # "Künstliche Intelligenz" zu Recht groß.
    for term in confirmed:
        if _single_word(term):
            continue

        def unify(m: re.Match, r: str = term) -> str:
            found = m.group(0)
            if found.lower() == r.lower() or _in_address(m.string, m.start(), m.end()):
                return found
            if r[:1].islower() and found[:1].isupper():
                return found[:1] + r[1:]
            return r

        text = _phrase_pattern(term).sub(unify, text)
    return text


_NEVER = re.compile(r"(?!)")
_SEPARATORS = r"[ \t\-]*"        # innerhalb einer Zeile – ein Zeilenumbruch trennt


def _phrase_pattern(phrase: str) -> re.Pattern:
    parts = [re.escape(p) for p in re.split(r"[\s\-]+", phrase.strip()) if p]
    # Ein "Begriff" ohne Buchstaben ("-") ergäbe ein leeres Muster, das überall passt.
    if len(parts) < 2 or not any(_WORD.search(p) for p in parts):
        return _NEVER
    return re.compile(r"(?<![\w@])" + _SEPARATORS.join(parts) + r"(?![\w@])", re.IGNORECASE)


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
