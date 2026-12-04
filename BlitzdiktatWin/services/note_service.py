# Copyright (c) 2026 Thorben Meier. MIT License.
r"""
Notiz-Fenster: Entwurf sichern und Text exportieren.

* Der Entwurf liegt unter %LOCALAPPDATA%\Blitzdiktat\notiz_entwurf.txt und
  wird beim nächsten Öffnen wiederhergestellt.
* Export als Textdatei (UTF-8 mit Kennung, damit Word und Editor Umlaute
  richtig lesen) oder als PDF (reportlab, wie das Protokoll).
"""

import datetime
import os
import time
from xml.sax.saxutils import escape

DRAFT_NAME = "notiz_entwurf.txt"


def _base_dir() -> str:
    base = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
    path = os.path.join(base, "Blitzdiktat")
    os.makedirs(path, exist_ok=True)
    return path


def draft_path() -> str:
    return os.path.join(_base_dir(), DRAFT_NAME)


# True: Beim letzten load_draft() gab es einen Entwurf, er ließ sich aber nicht lesen
# (z. B. kurz von einem anderen Programm gesperrt). Das Notiz-Fenster ist dann leer, obwohl
# auf der Platte noch Text liegt – save_draft() darf ihn in diesem Zustand nicht löschen
# und nicht überschreiben.
_unreadable = False
_LOAD_ATTEMPTS = 3
_LOAD_RETRY_S = 0.15


def load_draft() -> str:
    """Liest den Entwurf. Ein beschädigter Entwurf (halbes Zeichen am Ende) darf das
    Notiz-Fenster nicht unbrauchbar machen – was lesbar ist, wird übernommen.

    Lässt sich die Datei gar nicht lesen, kommt "" zurück wie bei "kein Entwurf" – das
    Modul merkt sich aber den Unterschied (siehe draft_unreadable und save_draft).
    """
    global _unreadable
    path = draft_path()
    for attempt in range(_LOAD_ATTEMPTS):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
            _unreadable = False
            return text
        except FileNotFoundError:
            _unreadable = False
            return ""
        except (OSError, ValueError):
            if attempt + 1 < _LOAD_ATTEMPTS:
                time.sleep(_LOAD_RETRY_S)
    _unreadable = True
    return ""


def draft_unreadable() -> bool:
    """True, wenn der Entwurf beim letzten Laden vorhanden, aber nicht lesbar war."""
    return _unreadable


def save_draft(text: str) -> None:
    """Sichert den Entwurf; ein leerer Text löscht ihn. Erst vollständig in eine
    Nebendatei, dann ersetzen – scheitert das Schreiben, bleibt der alte Entwurf.

    War der Entwurf beim Laden nicht lesbar, hat der Nutzer ihn nie gesehen: Ein leerer Text
    löscht dann nichts, und neuer Text ersetzt ihn nicht – der alte Entwurf wird vorher als
    notiz_entwurf_alt_<Zeit>.txt daneben gelegt.
    """
    global _unreadable
    path = draft_path()
    try:
        if text.strip():
            if _unreadable and os.path.exists(path):
                stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                os.replace(path, os.path.join(os.path.dirname(path), f"notiz_entwurf_alt_{stamp}.txt"))
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8", errors="replace") as f:
                f.write(text)
            os.replace(tmp, path)
            _unreadable = False
        elif _unreadable:
            return
        elif os.path.exists(path):
            os.remove(path)
    except (OSError, ValueError):
        pass


def suggested_filename(extension: str) -> str:
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
    return f"Notiz_{stamp}.{extension.lstrip('.')}"


def export_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(text)


def export_pdf(path: str, text: str) -> bool:
    """Schreibt den Text als PDF (A4). False, wenn reportlab fehlt."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    except ImportError:
        return False

    doc = SimpleDocTemplate(
        path, pagesize=A4, leftMargin=2.5 * cm, rightMargin=2.5 * cm,
        topMargin=2.5 * cm, bottomMargin=2.5 * cm, title="Blitzdiktat Notiz",
    )
    style = ParagraphStyle("BD_Note", parent=getSampleStyleSheet()["Normal"], fontSize=11, leading=16, spaceAfter=6)
    story = []
    for block in text.replace("\r\n", "\n").split("\n"):
        if block.strip():
            story.append(Paragraph(escape(block).replace("  ", "&nbsp;&nbsp;"), style))
        else:
            story.append(Spacer(1, 8))
    doc.build(story or [Spacer(1, 1)])
    return True


def join_dictation(existing: str, new: str) -> str:
    """Hängt diktierten Text an: mit Leerzeichen, nach einem Zeilenumbruch ohne."""
    new = new.strip()
    if not new:
        return existing
    if not existing or existing.endswith(("\n", " ")):
        return existing + new
    return existing + " " + new
