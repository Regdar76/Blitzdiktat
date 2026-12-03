# Copyright (c) 2026 Thorben Meier. MIT License.
import ctypes
import threading
import time
from typing import Callable
from pynput import keyboard

PressCallback = Callable[[], None]

# Tasten außerhalb von Buchstaben und Ziffern, die je nach Tastaturlayout ein Zeichen tragen
# (ö, ä, ü, ß, Komma, Punkt, Minus, # …). Der Ziffernblock gehört bewusst nicht dazu.
_OEM_VKS = frozenset({*range(0xBA, 0xC1), *range(0xDB, 0xE0), 0xE2})
_MAPVK_VK_TO_CHAR = 2
# AltGr wird nie so lange gehalten. Geht das Loslassen einmal verloren (Sperrbildschirm,
# Abfrage der Benutzerkontensteuerung), blieben sonst alle Tastenkürzel für immer stumm.
_ALTGR_MAX_HOLD_S = 8.0


_user32_dll = None


def _user32():
    """Eigene Instanz von user32 – die gemeinsame (ctypes.windll) teilen sich pynput und
    pystray, deren Aufrufe sollen unsere Typangaben nicht erben."""
    global _user32_dll
    if _user32_dll is None:
        dll = ctypes.WinDLL("user32")
        dll.MapVirtualKeyW.restype = ctypes.c_uint
        dll.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
        dll.VkKeyScanW.restype = ctypes.c_short
        dll.VkKeyScanW.argtypes = [ctypes.c_wchar]
        _user32_dll = dll
    return _user32_dll


def _vk_base_char(vk: int) -> str | None:
    """Das Zeichen, das diese Taste ohne Zusatztasten schreibt (aktuelles Tastaturlayout)."""
    try:
        code = _user32().MapVirtualKeyW(int(vk), _MAPVK_VK_TO_CHAR)
    except Exception:
        return None
    code &= 0x7FFFFFFF                      # oberstes Bit: "tote Taste" (^, ´)
    return chr(code).lower() if code else None


def _key_for_char(char: str) -> tuple[int, int] | None:
    """(Tastencode, Zusatztasten) der Taste, die dieses Zeichen schreibt. Zusatztasten 0 = die
    Taste allein. (-1, 0) = das Zeichen gibt es auf dieser Tastatur nicht; None = unbekannt."""
    try:
        result = _user32().VkKeyScanW(char)
    except Exception:
        return None
    if result == -1:
        return -1, 0
    return result & 0xFF, (result >> 8) & 0xFF


class HotkeyService:
    """
    Global hotkey listener with press+release support for hold-to-record behavior.
    Combo format: 'ctrl+shift+r' (modifiers: ctrl, shift, alt; then the key char).

    Callbacks are invoked directly on the pynput listener thread so that
    press/release order is preserved — they must return quickly (e.g. only
    enqueue work) and never block.

    Die Taste wird an ihrem Tastencode erkannt, nicht an dem Zeichen, das sie gerade
    schreibt: Mit Strg+Alt oder Strg+Ziffer liefert Windows gar kein Zeichen (oder das
    AltGr-Zeichen, Q → @), solche Kürzel lösten deshalb nie aus.
    """

    def __init__(self):
        self._bindings: dict[frozenset[str], tuple[PressCallback, PressCallback]] = {}
        self._active_mods: set[str] = set()
        self._active_chars: set[str] = set()
        self._triggered: set[frozenset[str]] = set()
        # Ausgelöst, aber nicht gemeldet: ein kürzeres Kürzel, das in einem gleichzeitig
        # gedrückten längeren steckt (Strg+R in Strg+Umschalt+R).
        self._suppressed: set[frozenset[str]] = set()
        # AltGr gedrückt: Der Nutzer schreibt ein Zeichen (@, €, {), er meint kein Kürzel.
        self._altgr = False
        self._altgr_since = 0.0
        self._listener: keyboard.Listener | None = None
        self._lock = threading.Lock()

    def register(self, combo: str, on_press: PressCallback, on_release: PressCallback) -> None:
        key_set = self._parse(combo)
        with self._lock:
            self._bindings[key_set] = (on_press, on_release)

    def unregister_all(self) -> None:
        with self._lock:
            self._bindings.clear()

    def start(self) -> None:
        if self._listener:
            return
        self._listener = keyboard.Listener(
            on_press=self._on_down,
            on_release=self._on_up,
        )
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        if self._listener:
            self._listener.stop()
            self._listener = None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    # Deutsche Tastennamen und Leerzeichen verstehen: "Strg + Umschalt + R" passte früher
    # nie auf ein Tastenkürzel und blieb ohne jede Meldung wirkungslos.
    _ALIASES = {
        "strg": "ctrl", "steuerung": "ctrl", "control": "ctrl",
        "umschalt": "shift", "umschalttaste": "shift", "option": "alt",
    }

    _MODIFIERS = frozenset({"ctrl", "shift", "alt"})

    @classmethod
    def _parse(cls, combo: str) -> frozenset[str]:
        parts = (p.strip() for p in combo.lower().split("+"))
        return frozenset(cls._ALIASES.get(p, p) for p in parts if p)

    @classmethod
    def problem(cls, combo) -> str | None:
        """Warum sich dieses Kürzel nicht verwenden lässt (None = in Ordnung).

        Ein leeres Feld ist in Ordnung: Die Funktion hat dann kein Kürzel. "+" oder
        "Strg+Umschalt+" dagegen ergäben ein Kürzel aus nichts bzw. nur aus Zusatztasten –
        jede Taste oder jedes Strg+Umschalt würde eine Aufnahme starten.
        """
        if not isinstance(combo, str):
            return "kein gültiger Eintrag (Text wie Strg+Umschalt+R erwartet)"
        if not combo.strip():
            return None
        keys = cls._parse(combo)
        chars = keys - cls._MODIFIERS
        if not chars:
            return "es fehlt die eigentliche Taste, z. B. Strg+Umschalt+R"
        if not keys & {"ctrl", "alt"}:
            # Umschalt+R ist ein großes R: Das Kürzel löste bei jedem Tippen aus.
            return "es fehlt Strg oder Alt – Umschalt allein genügt nicht, sonst löst normales Tippen aus"
        if any(len(c) != 1 for c in chars):
            return "nur Strg, Umschalt, Alt und einzelne Zeichen sind möglich, z. B. Strg+Umschalt+R"
        for char in sorted(chars):
            reason = cls._key_problem(char)
            if reason:
                return reason
        return None

    @classmethod
    def _key_problem(cls, char: str) -> str | None:
        """Lässt sich dieses Zeichen einer Taste zuordnen, die auch mit Strg/Alt erkannt wird?"""
        if char.isascii() and char.isalnum():
            return None                              # Buchstaben und Ziffern: am Tastencode erkannt
        found = _key_for_char(char)
        if found is None:
            return None                              # nicht feststellbar: nicht aussperren
        vk, state = found
        if vk == -1:
            return f"die Taste „{char}“ gibt es auf dieser Tastatur nicht"
        if state or cls._vk_name(vk) != char:
            return (f"„{char}“ liegt auf dieser Tastatur nur mit Umschalt oder AltGr – bitte die "
                    "Taste selbst angeben (z. B. 1 statt !) oder einen Buchstaben wählen")
        return None

    @classmethod
    def overlap(cls, a: str, b: str) -> str | None:
        """Kommen sich zwei Kürzel in die Quere? "same" = dieselbe Kombination, "subset" = eines
        steckt im anderen (Strg+R in Strg+Umschalt+R – beim Drücken passten beide), None = nein."""
        if not (isinstance(a, str) and isinstance(b, str)) or not a.strip() or not b.strip():
            return None
        first, second = cls._parse(a), cls._parse(b)
        if not first or not second:
            return None
        if first == second:
            return "same"
        if first < second or second < first:
            return "subset"
        return None

    def _current(self) -> frozenset[str]:
        return frozenset(self._active_mods | self._active_chars)

    def _on_down(self, key) -> None:
        mod = self._mod_name(key)
        char = self._char_name(key)
        triggers = []

        with self._lock:
            if key == keyboard.Key.alt_gr and "ctrl" in self._active_mods:
                # AltGr: Windows schickt dazu selbst ein Strg voraus. Zählte AltGr als Alt,
                # startete jedes @ (AltGr+Q) ein Kürzel wie Strg+Alt+Q oder Strg+Q.
                self._altgr = True
                self._altgr_since = time.monotonic()
                mod = None
            if mod:
                self._active_mods.add(mod)
            if char:
                self._active_chars.add(char)
            current = self._current()
            if self._altgr and time.monotonic() - self._altgr_since > _ALTGR_MAX_HOLD_S:
                self._altgr = False                          # Loslassen ging verloren
            if not self._altgr:
                matching = [combo for combo in self._bindings if combo.issubset(current)]
                for combo in matching:
                    if combo in self._triggered:
                        continue
                    self._triggered.add(combo)
                    if any(combo < other for other in matching):
                        self._suppressed.add(combo)          # das längere Kürzel ist gemeint
                    else:
                        triggers.append(self._bindings[combo][0])

        for cb in triggers:
            try:
                cb()
            except Exception:
                pass

    def _on_up(self, key) -> None:
        mod = self._mod_name(key)
        char = self._char_name(key)
        releases = []

        with self._lock:
            if key == keyboard.Key.alt_gr and self._altgr:
                self._altgr = False
                mod = None                                   # wurde nie als Alt gezählt
            if mod:
                self._active_mods.discard(mod)
            if char:
                self._active_chars.discard(char)
            current_after = self._current()

            for combo in list(self._triggered):
                if not combo.issubset(current_after):
                    self._triggered.discard(combo)
                    if combo in self._suppressed:
                        self._suppressed.discard(combo)
                    elif combo in self._bindings:
                        releases.append(self._bindings[combo][1])

        for cb in releases:
            try:
                cb()
            except Exception:
                pass

    @staticmethod
    def _mod_name(key) -> str | None:
        if not isinstance(key, keyboard.Key):
            return None
        name = key.name
        if "ctrl" in name:
            return "ctrl"
        if "shift" in name:
            return "shift"
        if "alt" in name:
            return "alt"
        return None

    @staticmethod
    def _vk_name(vk) -> str | None:
        """Name der Taste nach ihrem Tastencode – unabhängig davon, welche Zusatztasten
        gerade gedrückt sind."""
        if not isinstance(vk, int):
            return None
        if 0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39:        # A–Z, 0–9
            return chr(vk).lower()
        if vk in _OEM_VKS:
            return _vk_base_char(vk)
        return None

    @staticmethod
    def _char_name(key) -> str | None:
        if isinstance(key, keyboard.Key):
            return None
        name = HotkeyService._vk_name(getattr(key, "vk", None))
        if name:
            return name
        try:
            char = key.char
            if not char:
                return None
            # When Ctrl is held pynput returns a control character instead of
            # the plain letter, e.g. Ctrl+R → '\x12' (ASCII 18).
            # Map it back: '\x01'=a … '\x1a'=z  (ord - 1 + ord('a'))
            if len(char) == 1 and ord(char) < 32:
                char = chr(ord(char) + ord("a") - 1)
            return char.lower()
        except AttributeError:
            return None
