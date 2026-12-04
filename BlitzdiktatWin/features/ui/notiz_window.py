# Copyright (c) 2026 Thorben Meier. MIT License.
"""
Blitzdiktat Notiz – kleines Fenster zum Diktieren, Einfügen, Überarbeiten und Kopieren.
Zugleich E-Mail-Lektor: E-Mail einfügen, korrigieren oder im Ton anpassen, prüfen, kopieren.

* Diktierter Text erscheint hier statt im Zielfenster; weiter diktieren hängt an.
* Beliebiger Text lässt sich einfügen (Strg+V oder "Einfügen") und dann überarbeiten.
  Ist etwas markiert, wirkt der Knopf nur auf die Markierung, sonst auf den ganzen Text.
* Das Menü "Überarbeiten" bietet Korrigieren, Verbessern, Beruhigen und Emojis.
* "Korrigieren" berichtigt nur Rechtschreibung, Grammatik und Zeichensetzung.
  "Verbessern" überarbeitet auch die Formulierung – im gewählten Ton.
  Der zitierte Verlauf einer E-Mail bleibt dabei unberührt.
* Nach "Korrigieren" und "Verbessern" sind die geänderten Stellen markiert;
  "Änderungen" listet sie als vorher → nachher.
* "E-Mail" macht aus Stichworten eine fertige E-Mail. Wurde vorher eine erhaltene
  E-Mail gemerkt, wird es die Antwort darauf.
* "Rückgängig" (↶) nimmt die letzte Änderung zurück.
* "Kopieren" legt den Text in die Zwischenablage, "Exportieren" speichert ihn
  als Textdatei oder PDF. Der Entwurf bleibt bis zum nächsten Öffnen erhalten.
"""

import threading
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk

from app_state import AppState
from features.workflows.base_workflow import WorkflowPhase, WorkflowType
from services import lektor, llm_service, note_service, paste_service
from services.error_handler import friendly_message

_W, _H = 500, 560
_SAVE_DELAY_MS = 700
_HISTORY_MAX = 20
_GRAY = ("#6B7280", "#9CA3AF")
_GREEN = ("#16A34A", "#22C55E")
_RED = "#EF4444"
_AMBER = "#F59E0B"

# Überarbeitungen: Art → (Beschriftung, Statustext)
TRANSFORMS = {
    "proofread": ("✔  Korrigieren", "Wird korrigiert …"),
    "improve": ("✨  Verbessern", "Wird verbessert …"),
    "email": ("✉  E-Mail", "E-Mail wird geschrieben …"),
    "calm": ("🔥  Beruhigen", "Wird beruhigt …"),
    "emoji": ("😊  Emojis", "Emojis werden ergänzt …"),
}
# Menü "Überarbeiten": Eintrag → kurze Erklärung (None = Trennlinie)
EDIT_MENU = (
    ("proofread", "nur Rechtschreibung, Grammatik, Zeichensetzung"),
    ("improve", "auch Formulierung und Lesefluss, im gewählten Ton"),
    (None, ""),
    ("calm", "verärgerten Text sachlich fassen"),
    ("emoji", "passende Emojis ergänzen"),
)
# Drei Knopf-Stile statt einer Farbe je Knopf: Blau (Vorgabe des Themas) für die beiden
# Hauptschritte Diktieren und Kopieren, Grau für alles, was Text holt oder umformt,
# nur ein Rahmen für Nebenfunktionen.
_TOOL = {"fg_color": ("#6B7280", "#4B5563"), "hover_color": ("#4B5563", "#374151")}
_PLAIN = {
    "fg_color": "transparent", "border_width": 1, "border_color": ("#D1D5DB", "#4B5563"),
    "text_color": ("#374151", "#D1D5DB"), "hover_color": ("#E5E7EB", "#374151"),
}
# Ton für "Verbessern" und "E-Mail": Anzeige → Schlüssel ("" = wie in den Einstellungen)
TONES = {
    "Ton: wie eingestellt": "",
    "Ton: förmlich": "formal",
    "Ton: freundlich": "friendly",
    "Ton: kurz": "short",
}
# Nach diesen Überarbeitungen werden die geänderten Stellen markiert.
_SHOW_CHANGES = ("proofread", "improve")
_MARK_TAG = "geaendert"
_MARK_COLORS = ("#FDE68A", "#6B5310")          # hell, dunkel
# Ab diesem Anteil geänderter Wörter ist es keine Überarbeitung mehr, sondern ein neuer Text.
_REWRITE_SHARE = 0.6
# Eine Korrektur ändert einzelne Stellen – mehr als das ist verdächtig.
_PROOFREAD_WARN_SHARE = 0.4


class NotizWindow(ctk.CTkToplevel):
    def __init__(self, parent, app_state: AppState):
        super().__init__(parent)
        self._app = app_state
        self._history: list[str] = []
        self._save_job = None
        self._status_job = None
        self._busy = False
        self._placed = False
        self._reference = ""                 # erhaltene E-Mail, auf die geantwortet wird (nur im Speicher)
        self._changes: list[lektor.Change] = []
        self._changes_window = None

        self.title("Blitzdiktat – Notiz und E-Mail-Lektor")
        self.geometry(f"{_W}x{_H}")
        self.minsize(480, 460)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.hide)
        self.update_idletasks()
        paste_service.register_own_window(self.winfo_id())
        self._build()
        self._text.insert("1.0", note_service.load_draft())
        self.refresh()

    # ------------------------------------------------------------------ Aufbau

    def _build(self) -> None:
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(10, 4))
        ctk.CTkLabel(
            head, text="📝  Notiz  ·  ✉  E-Mail-Lektor", font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(side="left")
        self._pin_var = ctk.BooleanVar(value=True)
        ctk.CTkSwitch(
            head, text="Im Vordergrund", variable=self._pin_var, width=40,
            font=ctk.CTkFont(size=11), command=self._toggle_pin,
        ).pack(side="right")

        # Zeile "Antwort auf …" – nur sichtbar, solange eine erhaltene E-Mail gemerkt ist.
        self._ref_bar = ctk.CTkFrame(self, fg_color=("#DBEAFE", "#1E3A5F"), corner_radius=6)
        self._ref_label = ctk.CTkLabel(
            self._ref_bar, text="", font=ctk.CTkFont(size=11), anchor="w", justify="left",
        )
        self._ref_label.pack(side="left", fill="x", expand=True, padx=(8, 4), pady=2)
        ctk.CTkButton(
            self._ref_bar, text="✕", width=24, height=20, command=self._drop_reference,
            fg_color="transparent", text_color=("#1E3A8A", "#BFDBFE"), hover_color=("#BFDBFE", "#1E40AF"),
        ).pack(side="right", padx=(0, 4))

        self._text = ctk.CTkTextbox(self, wrap="word", font=ctk.CTkFont(size=13), undo=True)
        self._text.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self._text.bind("<<Modified>>", self._on_modified)

        self._status = ctk.CTkLabel(
            self, text="", font=ctk.CTkFont(size=11), text_color=_GRAY, anchor="w", justify="left",
            wraplength=_W - 30,
        )
        self._status.pack(fill="x", padx=14)

        # Knöpfe in Zeilen mit festen Breitenverhältnissen (Hälften und Drittel), damit die Kanten
        # fluchten. Jeder Knopf hat seine eigene Spalte – überspannt ein Knopf mehrere, hält Tk
        # die Spalten nicht gleich breit.
        def button_row(weights: tuple[int, ...], pady) -> ctk.CTkFrame:
            row = ctk.CTkFrame(self, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=pady)
            for col, weight in enumerate(weights):
                row.grid_columnconfigure(col, weight=weight, uniform="knopf")
            return row

        def place(widget, col: int) -> None:
            widget.grid(row=0, column=col, sticky="ew", padx=2)

        # Text holen
        row_in = button_row((1, 1), (4, 0))
        self._dictate_btn = ctk.CTkButton(row_in, text="🎙  Diktieren", width=1, command=self._toggle_dictation)
        place(self._dictate_btn, 0)
        self._paste_btn = ctk.CTkButton(
            row_in, text="📥  Einfügen", width=1, command=self._paste_clipboard, **_TOOL,
        )
        place(self._paste_btn, 1)

        # Überarbeiten: zwei Menüs und der Ton (gilt für "Verbessern" und "E-Mail")
        row_edit = button_row((1, 1, 1), (4, 0))
        self._edit_btn = ctk.CTkButton(
            row_edit, text="✨  Überarbeiten  ▾", width=1, command=self._show_edit_menu, **_TOOL,
        )
        place(self._edit_btn, 0)
        self._email_btn = ctk.CTkButton(
            row_edit, text=TRANSFORMS["email"][0] + "  ▾", width=1, command=self._show_email_menu, **_TOOL,
        )
        place(self._email_btn, 1)
        self._tone_var = ctk.StringVar(value=next(iter(TONES)))
        self._tone_menu = ctk.CTkOptionMenu(
            row_edit, variable=self._tone_var, values=list(TONES), width=1, dynamic_resizing=False,
            font=ctk.CTkFont(size=12),
            fg_color=_TOOL["fg_color"], button_color=_TOOL["hover_color"],
            button_hover_color=("#374151", "#1F2937"),
        )
        place(self._tone_menu, 2)

        # Prüfen
        row_check = button_row((1, 1), (4, 0))
        self._undo_btn = ctk.CTkButton(row_check, text="↶  Rückgängig", width=1, command=self._undo, **_PLAIN)
        place(self._undo_btn, 0)
        self._changes_btn = ctk.CTkButton(
            row_check, text="🔍  Änderungen", width=1, command=self._show_changes, **_PLAIN,
        )
        place(self._changes_btn, 1)

        # Ergebnis
        ctk.CTkFrame(self, height=1, fg_color=("#D1D5DB", "#374151")).pack(fill="x", padx=12, pady=(10, 0))
        row_out = button_row((1, 1, 1), (10, 12))
        self._new_btn = ctk.CTkButton(row_out, text="🗑  Neu", width=1, command=self._new_note, **_PLAIN)
        place(self._new_btn, 0)
        self._export_btn = ctk.CTkButton(
            row_out, text="💾  Exportieren  ▾", width=1, command=self._show_export_menu, **_PLAIN,
        )
        place(self._export_btn, 1)
        self._copy_btn = ctk.CTkButton(
            row_out, text="📋  Kopieren", width=1, command=self._copy, font=ctk.CTkFont(weight="bold"),
        )
        place(self._copy_btn, 2)

        self._edit_menu = tk.Menu(self, tearoff=0)
        for key, hint in EDIT_MENU:
            if key is None:
                self._edit_menu.add_separator()
                continue
            self._edit_menu.add_command(
                label=f"{TRANSFORMS[key][0]}  –  {hint}", command=lambda k=key: self._transform(k),
            )

        self._export_menu = tk.Menu(self, tearoff=0)
        self._export_menu.add_command(label="Als Textdatei (.txt) …", command=lambda: self._export("txt"))
        self._export_menu.add_command(label="Als PDF (.pdf) …", command=lambda: self._export("pdf"))

        self._email_menu = tk.Menu(self, tearoff=0)
        self._email_menu.add_command(label="E-Mail aus diesem Text schreiben", command=lambda: self._transform("email"))
        self._email_menu.add_separator()
        self._email_menu.add_command(
            label="Diesen Text als erhaltene E-Mail merken (für eine Antwort)", command=self._keep_reference,
        )
        self._email_menu.add_command(label="Gemerkte E-Mail verwerfen", command=self._drop_reference)

    # --------------------------------------------------------------- Anzeige

    def show(self) -> None:
        if not self._placed:
            self._placed = True
            x = max(0, self.winfo_screenwidth() - 300 - 20 - _W - 12)
            y = max(0, self.winfo_screenheight() - _H - 60)
            self.geometry(f"{_W}x{_H}+{x}+{y}")
        self.deiconify()
        self.lift()
        self.focus_force()

    def hide(self) -> None:
        self._flush_save()
        self.withdraw()

    def _toggle_pin(self) -> None:
        self.attributes("-topmost", bool(self._pin_var.get()))

    def _say(self, text: str, color=_GRAY, reset_after_ms: int = 0) -> None:
        self._status.configure(text=text, text_color=color)
        if self._status_job:
            self.after_cancel(self._status_job)
            self._status_job = None
        if reset_after_ms:
            self._status_job = self.after(reset_after_ms, lambda: self._status.configure(text=""))

    def refresh(self) -> None:
        """Passt Knöpfe und Hinweis an den Zustand der Aufnahme an (aus dem Hauptthread)."""
        wf = self._app.active_workflow
        note_wf = wf if wf and wf.workflow_type == WorkflowType.NOTIZ else None
        phase = note_wf.state.phase if note_wf else WorkflowPhase.IDLE
        other_active = bool(wf and not note_wf and wf.state.phase.is_active)

        if phase == WorkflowPhase.RECORDING:
            self._dictate_btn.configure(text="■  Stopp", fg_color=_RED, hover_color="#DC2626", state="normal")
            self._say("🔴  Aufnahme läuft … Sprechen, dann Stopp.", _RED)
        elif phase == WorkflowPhase.PROCESSING:
            self._dictate_btn.configure(text=f"⏳  {note_wf.state.status_text}"[:28], state="disabled")
            self._say(f"⏳  {note_wf.state.status_text}", _AMBER)
        else:
            label = "🎙  Weiter diktieren" if self._text.get("1.0", "end").strip() else "🎙  Diktieren"
            self._dictate_btn.configure(
                text=label, fg_color=["#3B8ED0", "#1F6AA5"], hover_color=["#36719F", "#144870"],
                state="disabled" if (other_active or self._busy) else "normal",
            )
            if phase == WorkflowPhase.ERROR and note_wf and note_wf.state.error_text:
                self._say("⚠️  " + note_wf.state.error_text.split("\n")[0][:120], _RED)

    # ---------------------------------------------------------------- Text

    def get_text(self) -> str:
        return self._text.get("1.0", "end-1c")

    def set_text(self, text: str, remember: bool = True) -> None:
        if remember and text != self.get_text():
            self._remember()
        self._clear_changes()
        self._text.delete("1.0", "end")
        self._text.insert("1.0", text)
        self._text.edit_modified(False)
        self._schedule_save()
        self.refresh()

    def _selection(self) -> tuple[str, str] | None:
        try:
            return self._text.index("sel.first"), self._text.index("sel.last")
        except tk.TclError:
            return None

    def append_dictation(self, text: str) -> None:
        """Hängt diktierten Text ans Ende an und zeigt das Fenster."""
        self._remember()
        self.set_text(note_service.join_dictation(self.get_text(), text), remember=False)
        self._text.see("end")
        self.show()
        self._say("✅  Text hinzugefügt.", _GREEN, 4000)

    def _remember(self) -> None:
        current = self.get_text()
        if self._history and self._history[-1] == current:
            return
        self._history.append(current)
        del self._history[:-_HISTORY_MAX]

    def _undo(self) -> None:
        if not self._history:
            self._say("Nichts zum Zurücknehmen.", _GRAY, 3000)
            return
        self.set_text(self._history.pop(), remember=False)
        self._say("↶  Letzte Änderung zurückgenommen.", _GRAY, 3000)

    def _new_note(self) -> None:
        if not self.get_text().strip():
            return
        self._remember()
        self.set_text("", remember=False)
        self._set_reference("")
        self._say("Neue Notiz. Mit ↶ lässt sich die alte zurückholen.", _GRAY, 5000)

    # ------------------------------------------------------------ Entwurf

    def _on_modified(self, _event=None) -> None:
        if self._text.edit_modified():
            self._text.edit_modified(False)
            self._schedule_save()
            self.refresh()

    def _schedule_save(self) -> None:
        if self._save_job:
            self.after_cancel(self._save_job)
        self._save_job = self.after(_SAVE_DELAY_MS, self._flush_save)

    def _flush_save(self) -> None:
        if self._save_job:
            self.after_cancel(self._save_job)
            self._save_job = None
        note_service.save_draft(self.get_text())

    # --------------------------------------------------------- Diktieren

    def _toggle_dictation(self) -> None:
        busy = getattr(self._app, "setup_busy", lambda: None)()
        if busy:
            self._say(f"⏳  Blitzdiktat richtet sich noch ein – bitte warten. {busy}", _AMBER)
            return
        wf = self._app.active_workflow
        if wf and wf.workflow_type == WorkflowType.NOTIZ and wf.is_recording:
            self._app.stop_workflow()
        else:
            self._app.capture_target_window()
            self._app.start_workflow(WorkflowType.NOTIZ)

    # ------------------------------------------------- Einfügen / Kopieren

    def _clipboard_text(self) -> str:
        try:
            return self.clipboard_get()
        except tk.TclError:
            return ""

    def _paste_clipboard(self) -> None:
        text = self._clipboard_text()
        if not text.strip():
            self._say("Die Zwischenablage enthält keinen Text.", _AMBER, 4000)
            return
        self._remember()
        sel = self._selection()
        if sel:
            self._text.delete(*sel)
            self._text.insert(sel[0], text)
        elif not self.get_text().strip():
            self._text.delete("1.0", "end")
            self._text.insert("1.0", text)
        else:
            self._text.insert("insert", text)
        self._schedule_save()
        self.refresh()
        self._say("📥  Text eingefügt. Jetzt korrigieren, verbessern oder kopieren.", _GREEN, 5000)

    def _copy(self) -> None:
        sel = self._selection()
        text = self._text.get(*sel) if sel else self.get_text()
        if not text.strip():
            self._say("Kein Text zum Kopieren.", _AMBER, 3000)
            return
        paste_service.copy_to_clipboard(text)
        self._say("✅  Auswahl kopiert." if sel else "✅  Text kopiert.", _GREEN, 3000)

    # ------------------------------------------------------------- Export

    def _show_export_menu(self) -> None:
        if not self.get_text().strip():
            self._say("Kein Text zum Exportieren.", _AMBER, 3000)
            return
        x = self._export_btn.winfo_rootx()
        y = self._export_btn.winfo_rooty() + self._export_btn.winfo_height()
        self._export_menu.tk_popup(x, y)

    def _export(self, kind: str) -> None:
        text = self.get_text()
        path = filedialog.asksaveasfilename(
            parent=self, title="Notiz exportieren",
            defaultextension=f".{kind}", initialfile=note_service.suggested_filename(kind),
            filetypes=[("PDF-Dokument", "*.pdf")] if kind == "pdf" else [("Textdatei", "*.txt")],
        )
        if not path:
            return
        try:
            if kind == "pdf":
                if not note_service.export_pdf(path, text):
                    self._say("❌  PDF-Export nicht verfügbar (reportlab fehlt).", _RED)
                    return
            else:
                note_service.export_text(path, text)
        except OSError as e:
            self._say(f"❌  Speichern nicht möglich: {str(e)[:100]}", _RED)
            return
        self._say(f"✅  Gespeichert: {path}", _GREEN, 8000)

    # ------------------------------------------------------- Überarbeiten

    def _tone(self) -> str:
        return TONES.get(self._tone_var.get(), "")

    def _transform(self, kind: str) -> None:
        if self._busy:
            return
        problem = llm_service.config_problem()
        if problem:
            self._say(f"⚠️  {problem}", _AMBER)
            return
        sel = self._selection()
        source = self._text.get(*sel) if sel else self.get_text()
        if not source.strip():
            if kind == "email" and self._reference:
                self._say("Erst Stichworte für die Antwort diktieren oder tippen.", _AMBER, 5000)
            else:
                self._say("Erst Text diktieren oder einfügen.", _AMBER, 4000)
            return
        before = self.get_text()         # Stand, auf den sich das Ergebnis bezieht

        coro_factory = self._coroutine_for(kind, source)
        self._set_busy(True, TRANSFORMS[kind][1])
        result: dict = {}

        def work() -> None:
            import asyncio
            loop = asyncio.new_event_loop()
            try:
                result["text"] = loop.run_until_complete(coro_factory())
            except Exception as e:
                result["error"] = e
            finally:
                loop.close()

        def poll() -> None:
            if not self.winfo_exists():
                return
            if not result:
                self.after(150, poll)
                return
            self._set_busy(False)
            if "error" in result:
                self._say("⚠️  " + friendly_message(result["error"]).split("\n")[0][:140], _RED)
                return
            self._apply_result(result["text"], sel, before, kind=kind, source=source)

        threading.Thread(target=work, daemon=True).start()
        self.after(150, poll)

    def _coroutine_for(self, kind: str, text: str):
        s = self._app.settings
        if kind == "proofread":
            return lambda: llm_service.proofread(text)
        if kind == "improve":
            tone = self._tone()
            return lambda: llm_service.lektorat(text, s.text_improvement, tone)
        if kind == "email":
            tone, reference = self._tone(), self._reference
            terms = list(getattr(s.text_improvement, "custom_terms", None) or [])
            return lambda: llm_service.write_email(text, reference, tone, terms)
        if kind == "calm":
            return lambda: llm_service.dampf_ablassen(text, getattr(s.dampf_ablassen, "system_prompt", "") or "")
        return lambda: llm_service.add_emojis(text, getattr(s.emoji_text, "emoji_density", "mittel"))

    def _apply_result(
        self, text: str, sel: tuple[str, str] | None, before: str | None = None,
        kind: str = "", source: str | None = None,
    ) -> None:
        """Setzt das Ergebnis ein. Kam während der Überarbeitung Text dazu (diktiert oder
        getippt), bleibt er erhalten: Angehängtes steht danach hinter dem Ergebnis; wurde
        der Text an anderer Stelle geändert, wird nichts ersetzt – das Ergebnis liegt dann
        in der Zwischenablage, damit die Wartezeit nicht umsonst war."""
        now = self.get_text()
        added = ""
        if before is not None and now != before:
            if not now.startswith(before):
                paste_service.copy_to_clipboard(text)
                self._say(
                    "⚠️  Der Text wurde inzwischen geändert – das Ergebnis wurde nicht eingesetzt. "
                    "Es liegt in der Zwischenablage (Strg+V).", _AMBER,
                )
                return
            added = now[len(before):]
        self._remember()
        self._clear_changes()
        base = sel[0] if sel else "1.0"
        if sel:
            self._text.delete(*sel)
            self._text.insert(sel[0], text)
        else:
            self._text.delete("1.0", "end")
            self._text.insert("1.0", text + added)
        self._schedule_save()
        self.refresh()
        if kind in _SHOW_CHANGES and source is not None:
            self._report_changes(kind, source, text, base)
        elif kind == "email":
            self._say(
                "✅  E-Mail geschrieben – bitte lesen, bevor sie rausgeht. ↶ holt die Stichworte zurück.",
                _GREEN, 9000,
            )
        else:
            self._say("✅  Fertig. Mit ↶ lässt sich die Änderung zurücknehmen.", _GREEN, 6000)

    # ---------------------------------------------------------- Änderungen

    def _report_changes(self, kind: str, source: str, result: str, base: str) -> None:
        """Markiert, was sich geändert hat, und sagt es in der Statuszeile."""
        found = lektor.changes(source, result)
        if not found:
            self._say("✅  Nichts zu ändern gefunden.", _GREEN, 6000)
            return
        share = lektor.changed_share(source, result)
        if kind == "proofread" and share > _PROOFREAD_WARN_SHARE:
            # Das Modell hat umformuliert oder den Text beantwortet statt korrigiert.
            self._say(
                "⚠️  Das Ergebnis weicht stark vom Text ab – das ist mehr als eine Korrektur. "
                "Bitte prüfen; ↶ nimmt es zurück.", _AMBER,
            )
            return
        if share > _REWRITE_SHARE:
            self._say("✅  Weitgehend neu formuliert. Mit ↶ lässt sich das zurücknehmen.", _GREEN, 8000)
            return
        self._changes = found
        dark = ctk.get_appearance_mode().lower() == "dark"
        self._text.tag_config(_MARK_TAG, background=_MARK_COLORS[1 if dark else 0])
        for change in found:
            if change.end > change.start:
                self._text.tag_add(_MARK_TAG, f"{base}+{change.start}c", f"{base}+{change.end}c")
        count = len(found)
        self._say(
            f"✅  {count} {'Stelle' if count == 1 else 'Stellen'} geändert und markiert. "
            "„Änderungen“ zeigt vorher → nachher, ↶ nimmt alles zurück.", _GREEN,
        )

    def _clear_changes(self) -> None:
        self._changes = []
        try:
            self._text.tag_remove(_MARK_TAG, "1.0", "end")
        except tk.TclError:
            pass
        self._close_changes_window()

    def _close_changes_window(self) -> None:
        window, self._changes_window = self._changes_window, None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass

    def _show_changes(self) -> None:
        if not self._changes:
            self._say("Keine Änderungen zum Anzeigen – erst „Korrigieren“ oder „Verbessern“.", _GRAY, 5000)
            return
        self._close_changes_window()
        window = ctk.CTkToplevel(self)
        self._changes_window = window
        window.title("Änderungen")
        window.geometry(f"420x320+{self.winfo_rootx() + 30}+{self.winfo_rooty() + 60}")
        window.attributes("-topmost", bool(self._pin_var.get()))
        window.protocol("WM_DELETE_WINDOW", self._close_changes_window)
        window.update_idletasks()
        paste_service.register_own_window(window.winfo_id())
        count = len(self._changes)
        ctk.CTkLabel(
            window, text=f"{count} geänderte {'Stelle' if count == 1 else 'Stellen'} (vorher → nachher)",
            font=ctk.CTkFont(size=12, weight="bold"), anchor="w",
        ).pack(fill="x", padx=12, pady=(10, 4))
        box = ctk.CTkTextbox(window, wrap="word", font=ctk.CTkFont(size=12))
        box.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        box.insert("1.0", "\n".join(f"{i}.  {lektor.describe(c)}" for i, c in enumerate(self._changes, 1)))
        box.configure(state="disabled")
        row = ctk.CTkFrame(window, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkButton(
            row, text="Markierungen entfernen", command=self._clear_changes,
            fg_color=("#6B7280", "#4B5563"), hover_color=("#4B5563", "#374151"),
        ).pack(side="left", expand=True, fill="x", padx=(0, 4))
        ctk.CTkButton(row, text="Schließen", command=self._close_changes_window).pack(
            side="left", expand=True, fill="x")

    # -------------------------------------------------------------- E-Mail

    def _show_email_menu(self) -> None:
        self._email_menu.entryconfigure(
            0, label="Antwort aus diesen Stichworten schreiben" if self._reference
            else "E-Mail aus diesem Text schreiben",
        )
        self._email_menu.entryconfigure(3, state="normal" if self._reference else "disabled")
        self._popup(self._email_menu, self._email_btn)

    def _show_edit_menu(self) -> None:
        self._popup(self._edit_menu, self._edit_btn)

    @staticmethod
    def _popup(menu: tk.Menu, button) -> None:
        """Klappt das Menü direkt unter seinem Knopf auf."""
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def _keep_reference(self) -> None:
        """Merkt den Text (oder die Markierung) als erhaltene E-Mail und macht das Feld frei
        für die Stichworte der Antwort."""
        sel = self._selection()
        text = self._text.get(*sel) if sel else self.get_text()
        if not text.strip():
            self._say("Erst die erhaltene E-Mail einfügen, dann merken.", _AMBER, 5000)
            return
        self._remember()
        self.set_text("", remember=False)
        self._set_reference(text.strip())
        self._say(
            "📎  E-Mail gemerkt. Jetzt Stichworte für die Antwort diktieren oder tippen, dann „E-Mail“.",
            _GREEN,
        )

    def _drop_reference(self) -> None:
        if self._reference:
            self._set_reference("")
            self._say("Gemerkte E-Mail verworfen.", _GRAY, 4000)

    def _set_reference(self, text: str) -> None:
        self._reference = text
        if text:
            first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
            self._ref_label.configure(text=f"📎  Antwort auf:  {first[:52]}{'…' if len(first) > 52 else ''}")
            self._ref_bar.pack(fill="x", padx=12, pady=(0, 4), before=self._text)
        else:
            self._ref_bar.pack_forget()

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        for btn in (
            self._edit_btn, self._email_btn, self._paste_btn, self._new_btn, self._undo_btn,
            self._changes_btn, self._tone_menu,
        ):
            btn.configure(state=state)
        if busy:
            self._say("⏳  " + text, _AMBER)
        self.refresh()
