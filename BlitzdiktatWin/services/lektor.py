# Copyright (c) 2026 Thorben Meier. MIT License.
"""
E-Mail-Lektor im Notiz-Fenster: die Teile ohne KI und ohne Oberfläche.

* split_quoted   trennt den eigenen Text vom zitierten Verlauf einer E-Mail – der
                 Verlauf geht nie an die KI und bleibt Zeichen für Zeichen stehen.
* split_blocks   teilt lange Texte an Absätzen, damit auch ein kleines lokales
                 Modell (8192 Tokens Kontext) sie vollständig korrigieren kann.
* keep_edges     gibt dem Ergebnis die Leerzeilen am Anfang und Ende zurück, die
                 Modelle abschneiden.
* changes        vergleicht vorher und nachher wortweise, damit das Fenster die
                 geänderten Stellen markieren und auflisten kann.
"""

import difflib
import re
from dataclasses import dataclass

# ── Zitierter Verlauf ───────────────────────────────────────────────────────

_SEPARATOR = re.compile(
    r"^\s*-{2,}\s*(Ursprüngliche Nachricht|Original Message|Weitergeleitete Nachricht|"
    r"Forwarded message|Original-Nachricht)\s*-{2,}\s*$",
    re.I,
)
_HEADER_FROM = re.compile(r"^\s*(Von|From)\s*:\s*\S", re.I)
_HEADER_NEXT = re.compile(r"^\s*(Gesendet|Sent|Datum|Date|An|To)\s*:\s*\S", re.I)
_WROTE = re.compile(r"^\s*(Am\s.+\sschrieb\s.+|On\s.+\swrote)\s*:\s*$", re.I)
_QUOTE_LINE = re.compile(r"^\s*>")


def split_quoted(text: str) -> tuple[str, str]:
    """(eigener Text, zitierter Verlauf). Der Verlauf beginnt an der ersten Zeile, die
    wie der Kopf einer zitierten E-Mail aussieht, und reicht bis zum Ende. Steht davor
    kein eigener Text, gilt alles als eigener Text (dann ist die E-Mail selbst gemeint)."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if _is_quote_start(lines, i):
            own = "".join(lines[:i])
            if not own.strip():
                return text, ""
            return own, "".join(lines[i:])
    return text, ""


def _is_quote_start(lines: list[str], i: int) -> bool:
    line = lines[i]
    if _SEPARATOR.match(line) or _WROTE.match(line):
        return True
    if _HEADER_FROM.match(line):
        # "Von: …" allein kann auch eigener Text sein – erst mit "Gesendet:/An:" darunter.
        return any(_HEADER_NEXT.match(nxt) for nxt in lines[i + 1:i + 5])
    if _QUOTE_LINE.match(line):
        # Ein Block aus ">"-Zeilen bis zum Ende (Leerzeilen dazwischen erlaubt).
        rest = [ln for ln in lines[i:] if ln.strip()]
        return len(rest) >= 2 and all(_QUOTE_LINE.match(ln) for ln in rest)
    return False


# ── Du oder Sie ─────────────────────────────────────────────────────────────
# Kleine lokale Modelle erkennen das nicht verlässlich (sie duzen zurück, sobald unter der
# E-Mail ein Vorname steht). Deshalb bestimmt das Programm die Anrede und gibt sie vor.

_SAYS_DU = re.compile(r"\b(du[- ]form|duzen|per du|mit du)\b", re.I)
_SAYS_SIE = re.compile(r"\b(sie[- ]form|siezen|per sie|förmliche anrede)\b", re.I)
_DU_WORD = re.compile(r"\b(du|dir|dich|dein(?:e[mnrs]?)?|euch|euer|eure[mnrs]?)\b", re.I)
# "Sie"/"Ihr" groß geschrieben mitten im Satz ist die Höflichkeitsform; "Ihnen" ist es immer.
_SIE_WORD = re.compile(r"\bIhnen\b|(?<=[a-zäöüß,;] )(?:Sie|Ihre?[mnrs]?)\b")


def said_address(notes: str) -> str:
    """"du" oder "sie", wenn die Stichworte es ausdrücklich sagen ("Du-Form", "siezen"), sonst ""."""
    if _SAYS_DU.search(notes):
        return "du"
    if _SAYS_SIE.search(notes):
        return "sie"
    return ""


def used_address(text: str) -> str:
    """"du" oder "sie", je nachdem, wie der Text den Leser anspricht; "" wenn unklar."""
    du, sie = len(_DU_WORD.findall(text)), len(_SIE_WORD.findall(text))
    if du > sie:
        return "du"
    if sie > du:
        return "sie"
    return ""


# ── Lange Texte ─────────────────────────────────────────────────────────────

BLOCK_CHARS = 3000
_PARAGRAPH_GAP = re.compile(r"(\n[ \t]*\n\s*)")


def split_blocks(text: str, limit: int = BLOCK_CHARS) -> list[str]:
    """Teilt an Leerzeilen in Stücke von höchstens etwa `limit` Zeichen. Zusammengesetzt
    ergeben die Stücke wieder genau den Text. Ein einzelner Absatz wird nie zerschnitten."""
    if len(text) <= limit:
        return [text]
    parts = _PARAGRAPH_GAP.split(text)            # Absatz, Lücke, Absatz, Lücke, …
    blocks: list[str] = []
    current = ""
    for i in range(0, len(parts), 2):
        piece = parts[i] + (parts[i + 1] if i + 1 < len(parts) else "")
        if current and len(current) + len(piece) > limit:
            blocks.append(current)
            current = ""
        current += piece
    if current:
        blocks.append(current)
    return blocks


def keep_edges(source: str, result: str) -> str:
    """Leerraum am Anfang und Ende so wie in der Vorlage (Modelle schneiden ihn ab)."""
    core = source.strip()
    if not core:
        return source
    start = source.index(core)
    return source[:start] + result.strip() + source[start + len(core):]


# ── Vorher / nachher ────────────────────────────────────────────────────────

_TOKEN = re.compile(r"\w+|\s+|[^\w\s]")


@dataclass(frozen=True)
class Change:
    old: str        # was vorher dastand ("" = neu eingefügt)
    new: str        # was jetzt dasteht ("" = gestrichen)
    start: int      # Position im neuen Text (Zeichen)
    end: int


def changes(old: str, new: str) -> list[Change]:
    """Die geänderten Stellen, wortweise. Reine Leerraum-Änderungen zählen nicht;
    Änderungen, zwischen denen nur ein Leerzeichen liegt, werden zu einer Stelle."""
    a, b = _TOKEN.findall(old), _TOKEN.findall(new)
    offsets = [0]
    for token in b:
        offsets.append(offsets[-1] + len(token))

    raw: list[tuple[int, int, int, int]] = []       # (i1, i2, j1, j2) in Tokens
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if raw and i1 - raw[-1][1] == 1 and j1 - raw[-1][3] == 1 and a[i1 - 1].isspace():
            raw[-1] = (raw[-1][0], i2, raw[-1][2], j2)      # nur ein Leerzeichen dazwischen
        else:
            raw.append((i1, i2, j1, j2))

    out: list[Change] = []
    for i1, i2, j1, j2 in raw:
        before, after = "".join(a[i1:i2]), "".join(b[j1:j2])
        if before.split() == after.split():
            continue                                        # nur Leerraum
        start, end = offsets[j1], offsets[j2]
        # Leerraum am Rand gehört nicht zur markierten Stelle.
        start += len(after) - len(after.lstrip())
        end -= len(after) - len(after.rstrip())
        out.append(Change(before.strip(), after.strip(), start, max(start, end)))
    return out


def changed_share(old: str, new: str) -> float:
    """Anteil der Wörter, die nicht übernommen wurden (0 = gleich, 1 = alles neu)."""
    a = [t for t in _TOKEN.findall(old) if not t.isspace()]
    b = [t for t in _TOKEN.findall(new) if not t.isspace()]
    if not a and not b:
        return 0.0
    same = sum(m.size for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return 1.0 - same / max(len(a), len(b))


def describe(change: Change, limit: int = 60) -> str:
    """Eine Zeile für die Liste der Änderungen."""
    def cut(s: str) -> str:
        s = " ".join(s.split())
        if not any(ch.isalnum() for ch in s):
            return f"„{s}“"                       # ein einzelnes Satzzeichen wäre sonst kaum zu sehen
        return s if len(s) <= limit else s[:limit - 1] + "…"

    if not change.old:
        return f"neu:  {cut(change.new)}"
    if not change.new:
        return f"gestrichen:  {cut(change.old)}"
    return f"{cut(change.old)}  →  {cut(change.new)}"
