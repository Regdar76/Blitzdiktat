# Copyright (c) 2026 Thorben Meier. MIT License.
"""
Blitzdiktat for Windows — entry point.
Run with:  python main.py
Or via:    run.bat
"""

import os
import sys
import threading
import time

import customtkinter as ctk
import app_state as app_state_module
from app_state import AppState
from features.tray.tray_app import TrayApp
from features.ui.main_window import MainWindow
from services import local_server
from services.audio_recorder import cleanup_old_recordings
from services.transcript_store import cleanup_old_transcripts
from services.local_transcription_service import start_preload
from version import __version__


def _cleanup_loop() -> None:
    """Aufnahmen und Transkriptionen löschen, die älter als 14 Tage sind – beim Start und
    danach alle sechs Stunden (ein Rechner, der nur schläft, räumte sonst nie auf)."""
    while True:
        for job in (cleanup_old_recordings, cleanup_old_transcripts):
            try:
                job()
            except Exception:
                pass
        time.sleep(6 * 3600)


def report_load_problems(app_state: AppState) -> None:
    """Sagt dem Nutzer, was beim Laden der Einstellungen schiefging. Die Meldung wartet auf
    das Tray-Symbol (add_notice) und steht zusätzlich in der Statuszeile des Hauptfensters."""
    if app_state_module.SAVE_BLOCKED:
        app_state.add_notice(
            "Die Einstellungen ließen sich nicht lesen (Datei gesperrt?). Blitzdiktat läuft "
            "vorerst mit Standardwerten und speichert nichts. Sobald die Datei wieder lesbar "
            "ist, werden die Einstellungen von selbst geladen.",
            status="⚠️  Einstellungen nicht lesbar – Standardwerte aktiv",
        )
    elif app_state_module.LOAD_PROBLEM:
        name = app_state_module.BROKEN_COPY or "settings.json.defekt"
        app_state.add_notice(
            "Die Einstellungen waren beschädigt und wurden zurückgesetzt. "
            f"Die alte Datei liegt als {name} im Blitzdiktat-Ordner.",
            status=f"⚠️  Einstellungen zurückgesetzt – alte Datei: {name}",
        )


def report_hotkey_problems(app_state: AppState) -> None:
    """Meldet Tastenkürzel aus den Einstellungen, die nicht gebunden werden konnten."""
    if app_state.hotkey_problems:
        app_state.add_notice(
            "Tastenkürzel nicht aktiv – bitte in den Einstellungen ändern. "
            + "; ".join(app_state.hotkey_problems)
        )


def retry_blocked_settings(app_state: AppState, pause: float = 15.0, attempts: int = 40) -> None:
    """Waren die Einstellungen beim Start gesperrt, wird eine Weile immer wieder nachgesehen
    (rund zehn Minuten) – sonst liefe die ganze Sitzung mit Standardwerten."""
    for _ in range(attempts):
        if app_state.retry_blocked_settings():
            return
        time.sleep(pause)


def shutdown(app_state: AppState, tray, tray_thread, exit_process=os._exit) -> None:
    """Beendet die Hintergrund-Teile und dann den Prozess."""
    for stop in (app_state.hotkey_service.stop, tray.stop):
        try:
            stop()
        except Exception:
            pass
    # tray.stop() bittet den Tray-Thread nur ums Beenden. Kurz warten, bis er sein Symbol
    # entfernt hat – sonst bliebe es als totes Symbol in der Taskleiste stehen.
    try:
        tray_thread.join(timeout=2.0)
    except Exception:
        pass
    # Hart beenden: Ein noch laufender Modell-Download hielte den Prozess sonst unsichtbar
    # am Leben – samt der Sperre "läuft schon", und jeder Neustart endete still.
    exit_process(0)


def main() -> None:
    # Läuft Blitzdiktat schon (Autostart + Klick im Startmenü), nur dessen Fenster zeigen.
    from services import single_instance
    if not single_instance.acquire():
        return

    threading.Thread(target=_cleanup_loop, daemon=True, name="aufraeumen").start()

    # Small-Modell beim ersten Start vorausladen, damit es beim ersten Einsatz sofort bereit ist
    start_preload()

    app_state = AppState()
    ctk.set_appearance_mode(app_state.settings.appearance_mode)

    # Läuft die Text-KI über LM Studio auf diesem Rechner, dessen Server schon
    # jetzt starten – sonst wartet das erste Diktat darauf.
    # Die Einrichtung übernimmt alles: LM Studio und Modell nachholen, Server starten,
    # passendes Modell wählen. Ist sie aus (manuelle Wahl), bleibt es beim einfachen Start.
    # Ist schon alles eingerichtet, läuft das still im Hintergrund (kein Fenster, keine
    # Sperre) – siehe AppState.start_local_ai_setup.
    from services import local_ai_setup
    if local_ai_setup.needs_local_ai(app_state.settings):
        app_state.start_local_ai_setup()
    elif app_state.settings.llm_provider == "custom":
        def start_local_ai() -> None:
            if local_server.ensure_running(app_state.settings.custom_llm_base_url):
                app_state.heal_local_model()

        threading.Thread(target=start_local_ai, daemon=True).start()

    main_window = MainWindow(app_state)
    # Erst aus der Hauptschleife heraus zuhören: Der Rückruf holt das Fenster über Tk nach
    # vorn, und Tk nimmt Aufrufe aus Nebenthreads erst an, wenn die Hauptschleife läuft.
    # Ein Zweitstart davor bleibt gemerkt (siehe single_instance).
    main_window.call_when_running(lambda: single_instance.on_second_start(main_window.show))
    report_load_problems(app_state)
    if app_state.setup_busy():
        main_window.show()          # die Einrichtung läuft: Fortschritt sofort sichtbar machen

    tray = TrayApp(
        app_state,
        on_show_window=main_window.show,
        on_quit=main_window.quit,
    )

    tray_thread = threading.Thread(target=tray.run, daemon=True)
    tray_thread.start()

    app_state.bind_hotkeys()
    report_hotkey_problems(app_state)
    if app_state_module.SAVE_BLOCKED:
        threading.Thread(
            target=retry_blocked_settings, args=(app_state,), daemon=True, name="einstellungen",
        ).start()

    is_new_version = app_state.settings.last_seen_version != __version__
    if not app_state.settings.has_seen_onboarding or is_new_version:
        app_state.settings.has_seen_onboarding = True
        app_state.settings.last_seen_version = __version__
        app_state.save_settings()
        main_window.show()

    main_window.mainloop()

    shutdown(app_state, tray, tray_thread)


def smoke_test() -> None:
    """Prüft die gebündelte Oberfläche und Spracherkennung mit einem leeren Profil."""
    from tempfile import TemporaryDirectory
    from keyring import set_keyring
    from keyring.backends.null import Keyring
    from services.local_transcription_service import AVAILABLE, _vad_ready

    set_keyring(Keyring())
    with TemporaryDirectory(prefix="blitzdiktat-smoke-") as profile:
        os.environ["APPDATA"] = os.path.join(profile, "roaming")
        os.environ["LOCALAPPDATA"] = os.path.join(profile, "local")
        if not AVAILABLE or not _vad_ready():
            raise RuntimeError("Lokale Spracherkennung oder Sprechpausenerkennung fehlt im Paket.")
        window = MainWindow(AppState())
        window.call_when_running(window.quit, delay_ms=200)
        window.mainloop()


if __name__ == "__main__":
    if sys.argv[1:] == ["--smoke-test"]:
        smoke_test()
    else:
        main()
