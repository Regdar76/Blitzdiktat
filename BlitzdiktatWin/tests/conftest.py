# Copyright (c) 2026 Thorben Meier. MIT License.
"""Macht das App-Verzeichnis (BlitzdiktatWin/) importierbar, egal von wo pytest läuft –
und hält alle Tests vom echten Benutzerprofil fern."""

import os
import sys

import pytest

_app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)


@pytest.fixture(autouse=True)
def _kein_echtes_profil(tmp_path_factory):
    """Kein Test liest oder schreibt die echten Einstellungen, Notizen oder Transkripte.

    Eigenes MonkeyPatch-Objekt: Ein ``monkeypatch.undo()`` mitten in einem Test nimmt
    diese Umleitung nicht mit zurück (so las ein Test schon einmal den echten Notiz-Entwurf).
    """
    base = tmp_path_factory.mktemp("profil")
    mp = pytest.MonkeyPatch()
    mp.setenv("APPDATA", str(base / "roaming"))
    mp.setenv("LOCALAPPDATA", str(base / "local"))
    yield
    mp.undo()
