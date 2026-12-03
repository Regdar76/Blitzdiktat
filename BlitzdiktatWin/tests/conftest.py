# Copyright (c) 2026 Thorben Meier. MIT License.
"""Macht das App-Verzeichnis (BlitzdiktatWin/) importierbar, egal von wo pytest läuft –
und hält alle Tests vom echten Benutzerprofil und vom Windows-Anmeldeinformationsspeicher fern."""

import os
import sys

import pytest

_app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)


class _FakeKeyring:
    """Schlüsselspeicher nur im Arbeitsspeicher – jeder Test beginnt ohne hinterlegte Schlüssel."""

    def __init__(self):
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service, name):
        return self._store.get((service, name))

    def set_password(self, service, name, value):
        self._store[(service, name)] = value

    def delete_password(self, service, name):
        self._store.pop((service, name), None)


@pytest.fixture(autouse=True)
def _kein_echtes_profil(tmp_path_factory):
    """Kein Test liest oder schreibt die echten Einstellungen, Notizen, Transkripte oder
    hinterlegten Schlüssel.

    Eigenes MonkeyPatch-Objekt: Ein ``monkeypatch.undo()`` mitten in einem Test nimmt
    diese Umleitung nicht mit zurück (so las ein Test schon einmal den echten Notiz-Entwurf).
    """
    import app_state
    from services import credentials_service, note_service

    base = tmp_path_factory.mktemp("profil")
    mp = pytest.MonkeyPatch()
    mp.setenv("APPDATA", str(base / "roaming"))
    mp.setenv("LOCALAPPDATA", str(base / "local"))
    mp.setattr(credentials_service, "keyring", _FakeKeyring())
    # Zustand der Module, der sonst von einem Test in den nächsten wanderte.
    mp.setattr(app_state, "LOAD_PROBLEM", False)
    mp.setattr(app_state, "SAVE_BLOCKED", False)
    mp.setattr(app_state, "BROKEN_COPY", "")
    mp.setattr(app_state, "_READ_RETRY_S", 0.0)          # kein Warten auf eine "gesperrte" Datei
    mp.setattr(note_service, "_unreadable", False)
    mp.setattr(note_service, "_LOAD_RETRY_S", 0.0)
    yield
    mp.undo()
