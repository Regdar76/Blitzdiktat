# Copyright (c) 2026 Thorben Meier. MIT License.
"""
Blitzdiktat darf nur einmal laufen.

Mit Autostart und einem zusätzlichen Klick im Startmenü liefen sonst zwei
Programme: Jedes Tastenkürzel nahm doppelt auf und fügte den Text zweimal ein.
Die zweite Instanz bittet die erste, ihr Fenster zu zeigen, und beendet sich.
"""

import ctypes
import threading
import time
from typing import Callable

_MUTEX_NAME = "Local\\Blitzdiktat-Instanz"
_EVENT_NAME = "Local\\Blitzdiktat-Fenster-zeigen"
_ERROR_ALREADY_EXISTS = 183
_WAIT_OBJECT_0 = 0
_CALLBACK_TRIES = 20              # so oft wird ein gescheiterter Rückruf wiederholt …
_CALLBACK_RETRY_S = 0.5           # … mit dieser Pause dazwischen (zusammen 10 Sekunden)

_handles: list[int] = []          # offen halten, solange das Programm läuft
_events: dict[str, int] = {}      # "Fenster zeigen"-Ereignis der ersten Instanz, je Name


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    k.CreateEventW.restype = ctypes.c_void_p
    k.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_bool, ctypes.c_wchar_p]
    k.SetEvent.argtypes = [ctypes.c_void_p]
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    return k


def acquire(mutex_name: str = _MUTEX_NAME, event_name: str = _EVENT_NAME) -> bool:
    """True = wir sind die einzige Instanz. False = es läuft schon eine; sie wurde gebeten,
    ihr Fenster zu zeigen.

    Die erste Instanz legt das Ereignis "Fenster zeigen" sofort an – nicht erst, wenn ihr
    Fenster steht. Ein Zweitstart in den ersten Sekunden (Autostart plus Klick im
    Startmenü) bleibt so gemerkt und wird nachgeholt, sobald jemand darauf wartet.
    """
    try:
        k = _kernel32()
        mutex = k.CreateMutexW(None, False, mutex_name)
        error = ctypes.get_last_error()
        if mutex and error == _ERROR_ALREADY_EXISTS:
            event = k.CreateEventW(None, False, False, event_name)
            if event:
                k.SetEvent(event)
                k.CloseHandle(event)
            k.CloseHandle(mutex)
            return False
        # Erste Instanz – oder der Mutex ließ sich gar nicht anlegen: dann starten,
        # statt den Nutzer auszusperren.
        if mutex:
            _handles.append(mutex)
        event = k.CreateEventW(None, False, False, event_name)
        if event:
            _handles.append(event)
            _events[event_name] = event
        return True
    except Exception:
        return True               # im Zweifel starten statt den Nutzer auszusperren


def on_second_start(callback: Callable[[], None], event_name: str = _EVENT_NAME) -> None:
    """Ruft ``callback`` auf, sobald jemand Blitzdiktat ein zweites Mal startet –
    auch für einen Zweitstart, der schon vor diesem Aufruf kam."""
    try:
        k = _kernel32()
        event = _events.get(event_name)
        if not event:
            event = k.CreateEventW(None, False, False, event_name)
            if not event:
                return
            _handles.append(event)
            _events[event_name] = event
    except Exception:
        return

    def wait() -> None:
        while True:
            if k.WaitForSingleObject(event, 0xFFFFFFFF) != _WAIT_OBJECT_0:
                return
            # Scheitert der Rückruf (das Fenster ist noch nicht so weit: Tk nimmt Aufrufe aus
            # Nebenthreads erst an, wenn die Hauptschleife läuft), nicht aufgeben – das
            # Ereignis ist verbraucht, niemand holte den Zweitstart sonst nach.
            for _ in range(_CALLBACK_TRIES):
                try:
                    callback()
                    break
                except Exception:
                    time.sleep(_CALLBACK_RETRY_S)

    threading.Thread(target=wait, daemon=True, name="zweitstart").start()
