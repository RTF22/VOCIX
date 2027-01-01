"""Zentraler Einstellungsdialog fuer VOCIX.

Drei Tabs (Basics/Erweitert/Expert) mit allen Config-Feldern. Schreibt
nach state.json ueber VocixApp.apply_settings, das die Reload-Schritte
(Whisper, Hotkeys, i18n, Tray) orchestriert.
"""

from __future__ import annotations

import copy
import logging
import math
import os
import queue
import threading
import tkinter as tk
from dataclasses import fields, replace
from tkinter import ttk
from typing import Callable

from vocix.config import DEFAULT_MODEL_DIR, INPUT_LANGUAGES, Config
from vocix import i18n
from vocix.audio import devices
from vocix.hotkeys import HOTKEY_FIELDS, PTT_FIELD, HotkeyBindError, check_hotkey, hotkey_id
from vocix.i18n import t
from vocix.ui.scroll_frame import ScrollableFrame

logger = logging.getLogger(__name__)


def _ping_anthropic(api_key: str, model: str, timeout: float) -> tuple[bool, str]:
    try:
        from anthropic import Anthropic
        client = Anthropic(api_key=api_key, timeout=timeout)
        client.messages.create(
            model=model, max_tokens=1,
            messages=[{"role": "user", "content": "ok"}],
        )
        return True, ""
    except Exception as e:
        logger.info("Anthropic ping failed: %s", e)
        from vocix.processing.providers.anthropic_provider import is_model_not_found
        if is_model_not_found(e):
            return False, t("provider.test.model_not_found", model=model)
        return False, str(e)


def _ping_openai(api_key: str, base_url: str, model: str, timeout: float) -> tuple[bool, str]:
    try:
        from vocix.processing.providers import ProviderConfig, TruncatedResponseError
        from vocix.processing.providers.openai_provider import OpenAICompatibleProvider
        cfg = ProviderConfig(kind="openai", api_key=api_key, base_url=base_url,
                             model=model or "gpt-4o-mini", timeout=timeout)
        p = OpenAICompatibleProvider(cfg)
        try:
            p.complete(system="ping", user="ok", max_tokens=1)
        except TruncatedResponseError:
            pass  # bei einem Token erwartet, der Anbieter hat geantwortet
        return True, ""
    except Exception as e:
        return False, str(e)


def _ping_ollama(base_url: str, model: str, timeout: float) -> tuple[bool, str]:
    try:
        from vocix.processing.providers import ProviderConfig, TruncatedResponseError
        from vocix.processing.providers.ollama_provider import OllamaProvider
        cfg = ProviderConfig(kind="ollama", base_url=base_url, model=model, timeout=timeout)
        p = OllamaProvider(cfg)
        try:
            p.complete(system="ping", user="ok", max_tokens=1)
        except TruncatedResponseError:
            pass  # bei einem Token erwartet, der Anbieter hat geantwortet
        return True, ""
    except Exception as e:
        return False, str(e)


def _ping(slot_id: str, values: dict) -> tuple[bool, str]:
    if slot_id == "anthropic":
        return _ping_anthropic(values["api_key"], values["model"], values["timeout"])
    if slot_id == "openai":
        return _ping_openai(values["api_key"], values["base_url"], values["model"], values["timeout"])
    return _ping_ollama(values["base_url"], values["model"], values["timeout"])


class SettingsDialog:
    def __init__(
        self,
        parent: tk.Misc,
        *,
        config: Config,
        on_apply: Callable[[Config], bool | None],
        on_restart: Callable[[], None] | None = None,
    ):
        self._original = config
        # llm mitkopieren — sonst ändert der Draft das Dict der laufenden Config,
        # auch wenn das Speichern scheitert.
        self._config = config
        self._opened = replace(config, llm=copy.deepcopy(config.llm))  # Stand beim Öffnen
        self._draft = replace(config, llm=copy.deepcopy(config.llm))
        self._running_tests: set[str] = set()
        self._language_changed = False
        self._on_apply_cb = on_apply
        self._on_restart_cb = on_restart

        self._win = tk.Toplevel(parent)
        self._win.title(t("settings.title"))
        # Kein transient(parent): Der Parent ist das Overlay, und mit dessen
        # Meldungen verschwände auch der Dialog.
        self._win.protocol("WM_DELETE_WINDOW", self._on_cancel)

        self.notebook = ttk.Notebook(self._win)

        # Jede Seite ist ein ScrollableFrame: passt der Inhalt (grosser
        # Bildschirm), sieht man keine Scrollbar; muss das Fenster kleiner
        # ausfallen, bleibt alles per Scrollen erreichbar. Die Build-Methoden
        # fuellen jeweils `.inner`.
        self._tab_basics = ScrollableFrame(self.notebook, padding=12)
        self._tab_llm = ScrollableFrame(self.notebook, padding=12)
        self._tab_advanced = ScrollableFrame(self.notebook, padding=12)
        self._tab_expert = ScrollableFrame(self.notebook, padding=12)
        self.notebook.add(self._tab_basics, text=t("settings.tab.basics"))
        self.notebook.add(self._tab_llm, text=t("settings.tab.llm"))
        self.notebook.add(self._tab_advanced, text=t("settings.tab.advanced"))
        self.notebook.add(self._tab_expert, text=t("settings.tab.expert"))

        self._build_basics(self._tab_basics.inner)
        self._build_llm(self._tab_llm.inner)
        self._build_advanced(self._tab_advanced.inner)
        self._build_expert(self._tab_expert.inner)

        # Pack-Reihenfolge ist hier entscheidend: Buttonleiste und Fehlerzeile
        # werden VOR dem Notebook (und mit side="bottom") gepackt. pack() bedient
        # früher gepackte Slaves zuerst — läge das Notebook vorn, würde es bei
        # zu kleinem Fenster den gesamten Platz beanspruchen und die Buttons aus
        # dem sichtbaren Bereich drängen. So bleiben sie immer unten sichtbar,
        # das Notebook bekommt nur den Rest.
        #
        # Nur zwei Buttons: Speichern übernimmt+persistiert alle Änderungen,
        # Abbrechen verwirft den kompletten Draft (inkl. nicht gespeicherter
        # Provider-Test-Ergebnisse). Es gibt bewusst kein „Übernehmen" mehr —
        # nichts wird wirksam, bevor Speichern gedrückt wurde.
        btn_bar = ttk.Frame(self._win)
        btn_bar.pack(side="bottom", fill="x", padx=10, pady=10)
        self._save_btn = ttk.Button(btn_bar, text=t("settings.button.save"), command=self._on_save)
        self._save_btn.pack(side="right", padx=4)
        ttk.Button(btn_bar, text=t("settings.button.cancel"), command=self._on_cancel).pack(side="right", padx=4)

        self._error_var = tk.StringVar()
        ttk.Label(self._win, textvariable=self._error_var, foreground="#c0392b", wraplength=600).pack(
            side="bottom", anchor="w", padx=12
        )

        self.notebook.pack(side="top", fill="both", expand=True, padx=10, pady=(10, 0))

        # Fenstergröße aus dem tatsächlichen Platzbedarf ableiten statt fest
        # 640x540 — sonst schneidet der höchste Tab (LLM) den unteren Bereich ab.
        # Nach oben auf die Arbeitsfläche begrenzt, minsize hält die Buttonleiste
        # auch beim manuellen Verkleinern sichtbar.
        self._win.update_idletasks()
        # Platz fuer die Scrollbar mitreservieren, damit ihr Erscheinen den
        # Inhalt nicht seitlich beschneidet.
        req_w = max(640, self._win.winfo_reqwidth() + 18)
        req_h = self._win.winfo_reqheight()
        max_h = self._win.winfo_screenheight() - 100
        win_h = min(req_h, max_h)
        self._win.geometry(f"{req_w}x{win_h}")
        # Mindestbreite = Inhaltsbreite: vertikal wird bei Bedarf gescrollt,
        # horizontal soll nie etwas abgeschnitten werden.
        self._win.minsize(req_w, min(360, win_h))

        # Sichtbarkeit + Fokus erzwingen (Parent kann ein versteckter
        # overrideredirect-Root sein); grab_set() erst NACH dem Mappen,
        # sonst läuft ein Geist-Grab auf einem unsichtbaren Fenster.
        self._win.update_idletasks()
        self._win.deiconify()
        self._win.lift()
        self._win.attributes("-topmost", True)
        self._win.after(100, lambda: self._win.attributes("-topmost", False))
        self._win.focus_force()
        try:
            self._win.grab_set()
        except tk.TclError:
            pass

        # If the user switches the UI language via the tray while this dialog
        # is open, we don't rebuild every label live — we just disable the
        # save buttons and surface a notice telling them to reopen the dialog.
        i18n.register_language_listener(self._on_external_language_change)

    def _build_basics(self, frame: ttk.Frame) -> None:
        from vocix.ui.tooltip import Tooltip
        from vocix.ui.help_popup import HelpButton
        from vocix.stt.whisper_stt import cuda_available

        for col, weight in ((0, 0), (1, 1), (2, 0), (3, 0)):
            frame.columnconfigure(col, weight=weight)

        row = 0

        # Sprache der Oberfläche
        lbl = ttk.Label(frame, text=t("settings.field.ui_language"))
        lbl.grid(row=row, column=0, sticky="w", pady=4)
        self._var_ui_lang = tk.StringVar(value=self._draft.language)
        sub = ttk.Frame(frame)
        sub.grid(row=row, column=1, sticky="w")
        for code in ("de", "en"):
            ttk.Radiobutton(sub, text=t(f"settings.lang.{code}"), value=code,
                            variable=self._var_ui_lang).pack(side="left", padx=(0, 8))
        Tooltip(lbl, lambda: t("settings.tooltip.ui_language"))
        row += 1

        # Eingabesprache
        ttk.Label(frame, text=t("settings.field.input_language")).grid(row=row, column=0, sticky="w", pady=4)
        code = self._draft.whisper_language_override
        self._var_input_lang = tk.StringVar(
            value=INPUT_LANGUAGES.get(code, code) or t("settings.lang.follow_ui"))
        in_combo = ttk.Combobox(frame, state="readonly", width=24, textvariable=self._var_input_lang,
                                values=(t("settings.lang.follow_ui"), *INPUT_LANGUAGES.values()))
        in_combo.grid(row=row, column=1, sticky="w")
        Tooltip(in_combo, lambda: t("settings.tooltip.input_language"))
        row += 1

        # Ausgabesprache
        ttk.Label(frame, text=t("settings.field.output_language")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_output_lang = tk.StringVar(
            value="english" if self._draft.translate_to_english else "input"
        )
        out_combo = ttk.Combobox(frame, state="readonly", width=24, textvariable=self._var_output_lang,
                                 values=("input", "english"))
        out_combo.grid(row=row, column=1, sticky="w")
        out_combo.bind("<<ComboboxSelected>>",
                       lambda _e: setattr(self._draft, "translate_to_english",
                                          self._var_output_lang.get() == "english"))
        Tooltip(out_combo, lambda: t("settings.tooltip.output_language"))
        row += 1

        # Whisper-Modell
        ttk.Label(frame, text=t("settings.field.whisper_model")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_whisper_model = tk.StringVar(value=self._draft.whisper_model)
        wm = ttk.Combobox(frame, state="readonly", width=24, textvariable=self._var_whisper_model,
                          values=("tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"))
        wm.grid(row=row, column=1, sticky="w")
        wm.bind("<<ComboboxSelected>>",
                lambda _e: setattr(self._draft, "whisper_model", self._var_whisper_model.get()))
        Tooltip(wm, lambda: t("settings.tooltip.whisper_model"))
        HelpButton(frame,
                   title_provider=lambda: t("settings.help.whisper_model.title"),
                   body_provider=lambda: t("settings.help.whisper_model.body")
                   ).grid(row=row, column=2, padx=4)
        row += 1

        # Beschleunigung
        ttk.Label(frame, text=t("settings.field.acceleration")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_acceleration = tk.StringVar(value=self._draft.whisper_acceleration)
        accel_frame = ttk.Frame(frame)
        accel_frame.grid(row=row, column=1, sticky="w")
        gpu_ok = cuda_available()
        for value, label in (("auto", "Auto"), ("gpu", "GPU"), ("cpu", "CPU")):
            rb = ttk.Radiobutton(accel_frame, text=label, value=value,
                                 variable=self._var_acceleration,
                                 command=lambda: setattr(self._draft,
                                                         "whisper_acceleration",
                                                         self._var_acceleration.get()))
            rb.pack(side="left", padx=4)
            if value == "gpu" and not gpu_ok:
                rb.state(["disabled"])
        Tooltip(accel_frame, lambda: t("settings.tooltip.acceleration"))
        HelpButton(frame,
                   title_provider=lambda: t("settings.help.acceleration.title"),
                   body_provider=lambda: t("settings.help.acceleration.body")
                   ).grid(row=row, column=2, padx=4)
        row += 1

        # Default Mode
        ttk.Label(frame, text=t("settings.field.default_mode")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_default_mode = tk.StringVar(value=self._draft.default_mode)
        self._mode_combo = ttk.Combobox(frame, state="readonly", width=24, textvariable=self._var_default_mode)
        self._update_mode_combo_values()
        self._mode_combo.grid(row=row, column=1, sticky="w")
        self._mode_combo.bind("<<ComboboxSelected>>",
                              lambda _e: setattr(self._draft, "default_mode", self._var_default_mode.get()))
        Tooltip(self._mode_combo, lambda: t("settings.tooltip.default_mode"))
        row += 1

        # Hotkeys
        self._hotkey_vars: dict[str, tk.StringVar] = {}
        self._hotkey_widgets: dict[str, tuple] = {}
        for attr, label_key, allow_combo in (
            ("hotkey_record", "settings.field.hotkey_record", False),
            ("hotkey_mode_a", "settings.field.hotkey_mode_a", True),
            ("hotkey_mode_b", "settings.field.hotkey_mode_b", True),
            ("hotkey_mode_c", "settings.field.hotkey_mode_c", True),
            ("hotkey_mode_d", "settings.field.hotkey_mode_d", True),
        ):
            ttk.Label(frame, text=t(label_key)).grid(row=row, column=0, sticky="w", pady=4)
            var = tk.StringVar(value=getattr(self._draft, attr))
            self._hotkey_vars[attr] = var
            picks = (("pause", "scroll lock", "f7", "f8", "f9", "f10", "f11", "f12", "insert", "apps")
                     if not allow_combo else
                     ("ctrl+shift+1", "ctrl+shift+2", "ctrl+shift+3",
                      "ctrl+alt+1", "ctrl+alt+2", "ctrl+alt+3"))
            cb = ttk.Combobox(frame, textvariable=var, values=picks, width=24)
            cb.grid(row=row, column=1, sticky="w")
            cb.bind("<<ComboboxSelected>>",
                    lambda _e, a=attr, v=var: self._on_hotkey_changed(a, v.get()))
            cb.bind("<FocusOut>",
                    lambda _e, a=attr, v=var: self._on_hotkey_changed(a, v.get()))
            btn = ttk.Button(frame, text=t("settings.button.other_key"),
                             command=lambda a=attr, c=allow_combo: self._capture_hotkey(a, c))
            btn.grid(row=row, column=2, padx=4)
            self._hotkey_widgets[attr] = (cb, btn)
            tooltip_key = f"settings.tooltip.{attr}"
            Tooltip(cb, lambda k=tooltip_key: t(k))
            Tooltip(btn, lambda: t("settings.tooltip.other_key_button"))
            row += 1

        self._refresh_api_gated_widgets()

    def _selected_input_language(self) -> str:
        """Whisper-Code der Eingabesprache, "" = wie die Oberfläche."""
        name = self._var_input_lang.get()
        if name == t("settings.lang.follow_ui"):
            return ""
        return next((code for code, label in INPUT_LANGUAGES.items() if label == name), name)

    def _update_mode_combo_values(self) -> None:
        valid = self._any_llm_validated()
        self._mode_combo["values"] = ("clean", "business", "rage", "latex") if valid else ("clean",)

    def _key_validated(self) -> bool:
        from vocix.config import load_state
        return bool(load_state().get("anthropic_key_validated"))

    def _any_llm_validated(self) -> bool:
        """B/C/L nur freischalten, wenn der für sie gewählte Provider validiert ist."""
        for m in ("business", "rage", "latex"):
            slot = self._draft.llm_mode_slot(m)
            if not self._draft.llm_validated(slot):
                return False
        return True

    def _refresh_api_gated_widgets(self) -> None:
        valid = self._any_llm_validated()
        for attr in ("hotkey_mode_b", "hotkey_mode_c", "hotkey_mode_d"):
            cb, btn = self._hotkey_widgets[attr]
            state = ["!disabled"] if valid else ["disabled"]
            cb.state(state)
            btn.state(state)
        self._update_mode_combo_values()

    def _on_hotkey_changed(self, attr: str, value: str) -> None:
        setattr(self._draft, attr, value.strip())
        self._validate()

    def _capture_hotkey(self, attr: str, allow_combos: bool) -> None:
        from vocix.ui.hotkey_capture import HotkeyCaptureDialog

        def done(hk):
            if hk:
                self._hotkey_vars[attr].set(hk)
                self._on_hotkey_changed(attr, hk)

        HotkeyCaptureDialog(self._win, allow_combos=allow_combos, on_result=done)

    def _displayed_api_key(self) -> str:
        key = self._draft.anthropic_api_key or ""
        if len(key) <= 12:
            return key
        return f"{key[:7]}…{key[-4:]}"

    def _build_advanced(self, frame: ttk.Frame) -> None:
        from tkinter import filedialog
        from vocix.ui.tooltip import Tooltip
        from vocix.ui.help_popup import HelpButton

        for col in (1,):
            frame.columnconfigure(col, weight=1)

        row = 0

        def _path_row(label_key, attr, askdir, tooltip_key=None):
            nonlocal row
            ttk.Label(frame, text=t(label_key)).grid(row=row, column=0, sticky="w", pady=4)
            var = tk.StringVar(value=getattr(self._draft, attr))
            entry = ttk.Entry(frame, textvariable=var)
            entry.grid(row=row, column=1, sticky="ew")
            entry.bind("<FocusOut>", lambda _e: setattr(self._draft, attr, var.get()))
            if tooltip_key:
                Tooltip(entry, lambda k=tooltip_key: t(k))

            def browse():
                import os
                current = var.get() or str(getattr(self._draft, attr) or "")
                if askdir:
                    p = filedialog.askdirectory(initialdir=current or None)
                else:
                    init_dir = os.path.dirname(current) if current else ""
                    init_file = os.path.basename(current) if current else ""
                    # Datei auswählen — vorhandene wird gewählt, nicht
                    # überschrieben (confirmoverwrite=False), neuer Pfad
                    # ist auch erlaubt.
                    p = filedialog.asksaveasfilename(
                        initialdir=init_dir or None,
                        initialfile=init_file or None,
                        defaultextension=".log",
                        filetypes=[
                            (t("settings.filter.log_file"), "*.log"),
                            (t("settings.filter.all_files"), "*.*"),
                        ],
                        confirmoverwrite=False,
                    )
                if p:
                    var.set(p)
                    setattr(self._draft, attr, p)

            browse_btn = ttk.Button(frame, text=t("settings.button.browse"), command=browse)
            browse_btn.grid(row=row, column=2, padx=4)
            Tooltip(browse_btn, lambda: t("settings.tooltip.browse_button"))
            row += 1
            return var

        self._var_model_dir = _path_row("settings.field.model_dir", "whisper_model_dir", askdir=True,
                                        tooltip_key="settings.tooltip.model_dir")
        self._var_log_file = _path_row("settings.field.log_file", "log_file", askdir=False,
                                       tooltip_key="settings.tooltip.log_file")

        ttk.Label(frame, text=t("settings.field.log_level")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_log_level = tk.StringVar(value=self._draft.log_level)
        cb = ttk.Combobox(frame, state="readonly", width=12, textvariable=self._var_log_level,
                          values=("DEBUG", "INFO", "WARNING", "ERROR"))
        cb.grid(row=row, column=1, sticky="w")
        cb.bind("<<ComboboxSelected>>",
                lambda _e: setattr(self._draft, "log_level", self._var_log_level.get()))
        Tooltip(cb, lambda: t("settings.tooltip.log_level"))
        row += 1

        ttk.Label(frame, text=t("settings.field.overlay_seconds")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_overlay = tk.DoubleVar(value=self._draft.overlay_display_seconds)
        sp = ttk.Spinbox(frame, from_=0.5, to=10.0, increment=0.5, width=8,
                        textvariable=self._var_overlay)
        sp.grid(row=row, column=1, sticky="w")
        Tooltip(sp, lambda: t("settings.tooltip.overlay_seconds"))
        row += 1

        ttk.Label(frame, text=t("settings.field.rdp_mode")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_rdp = tk.BooleanVar(value=self._draft.rdp_mode)
        rdp_check = ttk.Checkbutton(frame, variable=self._var_rdp, command=self._on_rdp_changed)
        rdp_check.grid(row=row, column=1, sticky="w")
        Tooltip(rdp_check, lambda: t("settings.tooltip.rdp_mode"))
        HelpButton(frame,
                   title_provider=lambda: t("settings.help.rdp_mode.title"),
                   body_provider=lambda: t("settings.help.rdp_mode.body")
                   ).grid(row=row, column=2)
        row += 1

        ttk.Label(frame, text=t("settings.field.clipboard_delay")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_clipboard = tk.DoubleVar(value=self._draft.clipboard_delay)
        self._clipboard_spin = ttk.Spinbox(frame, from_=0.01, to=1.0, increment=0.05, width=8,
                                          textvariable=self._var_clipboard)
        self._clipboard_spin.grid(row=row, column=1, sticky="w")
        Tooltip(self._clipboard_spin, lambda: t("settings.tooltip.clipboard_delay"))
        row += 1

        ttk.Label(frame, text=t("settings.field.paste_delay")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_paste = tk.DoubleVar(value=self._draft.paste_delay)
        self._paste_spin = ttk.Spinbox(frame, from_=0.05, to=1.0, increment=0.05, width=8,
                                       textvariable=self._var_paste)
        self._paste_spin.grid(row=row, column=1, sticky="w")
        Tooltip(self._paste_spin, lambda: t("settings.tooltip.paste_delay"))
        row += 1

        ttk.Label(frame, text=t("settings.field.input_device")).grid(row=row, column=0, sticky="w", pady=4)

        def _choices() -> tuple[str, ...]:
            return (t("settings.device.windows_default"), *devices.names())

        # Bei jedem Aufklappen neu gelesen, falls gerade eines angesteckt wurde
        self._device_combo = ttk.Combobox(
            frame, state="readonly", values=_choices(),
            postcommand=lambda: self._device_combo.configure(values=_choices()))
        self._device_combo.set(self._draft.input_device or t("settings.device.windows_default"))
        self._device_combo.grid(row=row, column=1, sticky="ew")
        Tooltip(self._device_combo, lambda: t("settings.tooltip.input_device"))
        row += 1

        ttk.Label(frame, text=t("settings.field.silence_threshold")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_silence = tk.DoubleVar(value=self._draft.silence_threshold)
        scale = ttk.Scale(frame, from_=0.001, to=0.1, variable=self._var_silence,
                         command=lambda _v: setattr(self._draft, "silence_threshold",
                                                   float(self._var_silence.get())))
        scale.grid(row=row, column=1, sticky="ew")
        ttk.Label(frame, textvariable=self._var_silence, width=8).grid(row=row, column=2)
        HelpButton(frame,
                   title_provider=lambda: t("settings.help.silence_threshold.title"),
                   body_provider=lambda: t("settings.help.silence_threshold.body")
                   ).grid(row=row, column=3, padx=4)
        row += 1

        ttk.Label(frame, text=t("settings.field.history_enabled")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_history = tk.BooleanVar(value=self._draft.history_enabled)
        history_check = ttk.Checkbutton(frame, variable=self._var_history)
        history_check.grid(row=row, column=1, sticky="w")
        Tooltip(history_check, lambda: t("settings.tooltip.history_enabled"))
        row += 1

        ttk.Label(frame, text=t("settings.field.min_duration")).grid(row=row, column=0, sticky="w", pady=4)
        self._var_min_dur = tk.DoubleVar(value=self._draft.min_duration)
        min_dur_spin = ttk.Spinbox(frame, from_=0.1, to=5.0, increment=0.1, width=8,
                                   textvariable=self._var_min_dur)
        min_dur_spin.grid(row=row, column=1, sticky="w")
        Tooltip(min_dur_spin, lambda: t("settings.tooltip.min_duration"))
        row += 1

        self._on_rdp_changed()

    def _on_rdp_changed(self) -> None:
        self._draft.rdp_mode = self._var_rdp.get()
        if self._draft.rdp_mode:
            self._clipboard_spin.state(["disabled"])
            self._paste_spin.state(["disabled"])
        else:
            self._clipboard_spin.state(["!disabled"])
            self._paste_spin.state(["!disabled"])

    def _build_expert(self, frame: ttk.Frame) -> None:
        import os
        from vocix.ui.help_popup import HelpButton
        from vocix.ui.tooltip import Tooltip

        for col in (1,):
            frame.columnconfigure(col, weight=1)
        row = 0

        # Buttons
        cfg_btn = ttk.Button(frame, text=t("settings.button.open_config_dir"),
                             command=lambda: os.startfile(self._config_dir()))
        cfg_btn.grid(row=row + 2, column=0, sticky="w", pady=(20, 4))
        Tooltip(cfg_btn, lambda: t("settings.tooltip.open_config_dir_button"))
        reset_btn = ttk.Button(frame, text=t("settings.button.reset"),
                               command=self._on_factory_reset)
        reset_btn.grid(row=row + 2, column=1, sticky="w", pady=(20, 4))
        Tooltip(reset_btn, lambda: t("settings.tooltip.reset_button"))

    def _config_dir(self) -> str:
        from vocix.config import STATE_FILE
        return str(STATE_FILE.parent)

    def _on_factory_reset(self) -> None:
        from tkinter import messagebox
        from vocix.config import save_state, windows_ui_language
        if not messagebox.askyesno(t("settings.title"), t("settings.confirm.factory_reset")):
            return
        # Ohne gespeicherte Sprache gälte er beim nächsten Start als bestehender
        # Nutzer und bekäme Deutsch. Eine Sprache in der .env soll aber wirken.
        save_state({} if os.getenv("VOCIX_LANGUAGE") else {"language": windows_ui_language()})
        messagebox.showinfo(t("settings.title"), t("settings.confirm.factory_reset_done"))
        self._on_cancel()

    def _validate(self) -> bool:
        self._error_var.set("")
        problem = self._find_hotkey_problem()
        if problem is not None:
            attr, key = problem
            self._error_var.set(
                f"{t(f'settings.field.{attr}')}: {t(key, value=getattr(self._draft, attr))}")
            return False
        for label, var in self._number_fields():
            if self._read_number(var) is None:
                self._error_var.set(f"{label}: {t('settings.error.number_invalid')}")
                return False
        return True

    def _number_fields(self) -> list[tuple[str, tk.Variable]]:
        """Alle Zahlenfelder mit der Bezeichnung für Fehlermeldungen."""
        fields = [
            (t("settings.field.overlay_seconds"), self._var_overlay),
            (t("settings.field.clipboard_delay"), self._var_clipboard),
            (t("settings.field.paste_delay"), self._var_paste),
            (t("settings.field.silence_threshold"), self._var_silence),
            (t("settings.field.min_duration"), self._var_min_dur),
        ]
        for slot_id, variables in self._llm_fields.items():
            fields.append((f"{t(f'provider.{slot_id}.name')}, {t('settings.llm.field.timeout')}",
                           variables["timeout"]))
        return fields

    def _read_number(self, var: tk.Variable) -> float | None:
        """Wert eines Zahlenfelds, None wenn keine Zahl größer 0 darin steht.

        Liest an `DoubleVar.get()` vorbei: Das wirft bei leerem Feld und kennt
        kein Dezimalkomma.
        """
        try:
            number = float(str(self._win.getvar(str(var))).strip().replace(",", "."))
        except ValueError:
            return None
        return number if math.isfinite(number) and number > 0 else None

    def _find_hotkey_problem(self) -> tuple[str, str] | None:
        """Erstes Hotkey-Feld, das nicht gebunden werden kann oder doppelt ist,
        mit dem Übersetzungs-Key der Meldung."""
        seen = set()
        for attr in HOTKEY_FIELDS:
            value = getattr(self._draft, attr)
            key = check_hotkey(value, allow_combos=attr != PTT_FIELD)
            if key is not None:
                return attr, key
            if hotkey_id(value) in seen:
                return attr, "settings.error.duplicate_hotkey"
            seen.add(hotkey_id(value))
        return None

    def _commit_vars_to_draft(self) -> None:
        """Übernimmt ALLE UI-Variablen in den Draft — unabhängig davon, ob das
        jeweilige Widget-Event gefeuert hat. Schließt die Lücke, dass z.B. in
        Spinboxen *getippte* (statt per Pfeil gesetzte) Werte sonst nie in den
        Draft gelangen."""
        d = self._draft

        d.language = self._var_ui_lang.get()
        d.whisper_language_override = self._selected_input_language()
        device = self._device_combo.get()
        d.input_device = "" if device == t("settings.device.windows_default") else device
        d.translate_to_english = (self._var_output_lang.get() == "english")
        d.whisper_model = self._var_whisper_model.get()
        d.whisper_acceleration = self._var_acceleration.get()
        d.default_mode = self._var_default_mode.get()

        for attr, var in self._hotkey_vars.items():
            setattr(d, attr, var.get().strip())

        d.whisper_model_dir = self._var_model_dir.get().strip() or str(DEFAULT_MODEL_DIR)
        d.log_file = self._var_log_file.get()
        d.log_level = self._var_log_level.get()
        d.rdp_mode = bool(self._var_rdp.get())
        d.history_enabled = bool(self._var_history.get())

        for var, attr in (
            (self._var_overlay, "overlay_display_seconds"),
            (self._var_clipboard, "clipboard_delay"),
            (self._var_paste, "paste_delay"),
            (self._var_silence, "silence_threshold"),
            (self._var_min_dur, "min_duration"),
        ):
            number = self._read_number(var)
            if number is not None:  # sonst meldet _validate das Feld
                setattr(d, attr, number)

    def _on_save(self) -> None:
        """Speichern: validieren, Draft persistieren/anwenden, ggf. Neustart
        anbieten, dann Dialog schließen. Erst hier wird irgendetwas wirksam."""
        self._commit_vars_to_draft()
        if not self._validate():
            return
        self._persist_llm_draft()
        try:
            restart_needed = bool(self._on_apply_cb(self._result()))
        except HotkeyBindError as e:
            self._error_var.set(t("settings.error.hotkey_bind_failed", detail=str(e)))
            return
        if restart_needed and self._on_restart_cb is not None:
            from tkinter import messagebox
            do_restart = messagebox.askyesno(
                t("settings.confirm.restart_needed.title"),
                t("settings.confirm.restart_needed.body"),
                parent=self._win,
            )
            self.destroy()
            if do_restart:
                self._on_restart_cb()
            return
        self.destroy()

    def _result(self) -> Config:
        """Aktuelle Config mit den Feldern, die im Dialog geändert wurden.

        Der Rest kommt nicht aus dem Dialog: Das Tray oder ein fertig geladenes
        Modell können ihn inzwischen geändert haben."""
        changes = {
            f.name: getattr(self._draft, f.name) for f in fields(Config)
            if f.init and getattr(self._draft, f.name) != getattr(self._opened, f.name)
        }
        return replace(self._config, **changes)

    def _update_save_button(self) -> None:
        locked = self._language_changed or bool(self._running_tests)
        self._save_btn.state(["disabled" if locked else "!disabled"])

    def _on_cancel(self) -> None:
        self.destroy()

    def destroy(self) -> None:
        try:
            i18n.unregister_language_listener(self._on_external_language_change)
        except Exception:
            pass
        try:
            self._win.grab_release()
            self._win.destroy()
        except tk.TclError:
            pass

    def _build_llm(self, frame: ttk.Frame) -> None:
        for col in (0, 1, 2):
            frame.columnconfigure(col, weight=1 if col == 1 else 0)

        # ---- Routing-Sektion (oben) -----------------------------------
        routing = ttk.LabelFrame(frame, text=t("settings.llm.section.routing"), padding=8)
        routing.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        for col in (0, 1):
            routing.columnconfigure(col, weight=0)
        routing.columnconfigure(2, weight=1)

        slot_labels = (
            ("anthropic", t("provider.anthropic.name")),
            ("openai", t("provider.openai.name")),
            ("ollama", t("provider.ollama.name")),
        )
        slot_values = [k for k, _ in slot_labels]

        # Default
        ttk.Label(routing, text=t("settings.llm.default")).grid(row=0, column=0, sticky="w", pady=2)
        self._var_llm_default = tk.StringVar(value=self._draft.llm_default_slot())
        cb_default = ttk.Combobox(routing, state="readonly", width=22, textvariable=self._var_llm_default,
                                  values=tuple(slot_values))
        cb_default.grid(row=0, column=1, sticky="w")
        cb_default.bind("<<ComboboxSelected>>", lambda _e: self._on_routing_changed())

        # Business override
        ttk.Label(routing, text=t("settings.llm.business_override")).grid(row=1, column=0, sticky="w", pady=2)
        self._var_llm_business = tk.StringVar(value=(self._draft.llm.get("business") or "__default__"))
        cb_b = ttk.Combobox(routing, state="readonly", width=22, textvariable=self._var_llm_business,
                            values=("__default__", *slot_values))
        cb_b.grid(row=1, column=1, sticky="w")
        cb_b.bind("<<ComboboxSelected>>", lambda _e: self._on_routing_changed())

        # Rage override
        ttk.Label(routing, text=t("settings.llm.rage_override")).grid(row=2, column=0, sticky="w", pady=2)
        self._var_llm_rage = tk.StringVar(value=(self._draft.llm.get("rage") or "__default__"))
        cb_r = ttk.Combobox(routing, state="readonly", width=22, textvariable=self._var_llm_rage,
                            values=("__default__", *slot_values))
        cb_r.grid(row=2, column=1, sticky="w")
        cb_r.bind("<<ComboboxSelected>>", lambda _e: self._on_routing_changed())

        # LaTeX override
        ttk.Label(routing, text=t("settings.llm.latex_override")).grid(row=3, column=0, sticky="w", pady=2)
        self._var_llm_latex = tk.StringVar(value=(self._draft.llm.get("latex") or "__default__"))
        cb_l = ttk.Combobox(routing, state="readonly", width=22, textvariable=self._var_llm_latex,
                            values=("__default__", *slot_values))
        cb_l.grid(row=3, column=1, sticky="w")
        cb_l.bind("<<ComboboxSelected>>", lambda _e: self._on_routing_changed())

        # ---- Provider-Karten -----------------------------------------
        self._llm_status_vars: dict[str, tk.StringVar] = {}
        self._llm_fields: dict[str, dict[str, tk.Variable]] = {}
        self._llm_test_buttons: dict[str, ttk.Button] = {}

        # Anthropic
        anth = ttk.LabelFrame(frame, text=t("settings.llm.section.anthropic"), padding=8)
        anth.grid(row=1, column=0, columnspan=3, sticky="ew", pady=4)
        anth.columnconfigure(1, weight=1)
        # Nach dem ersten Speichern stehen die Werte nur noch im llm-Block. Die
        # alten Felder sind dann nach einem Neustart leer und dienen nur noch als
        # Rückfall (Bestand vor der Migration, Key aus der .env).
        slot_anth = (self._draft.llm.get("providers") or {}).get("anthropic") or {}
        self._var_llm_anth_key = tk.StringVar(
            value=slot_anth.get("api_key") or self._draft.anthropic_api_key or "")
        self._var_llm_anth_model = tk.StringVar(
            value=slot_anth.get("model") or self._draft.anthropic_model)
        self._var_llm_anth_timeout = tk.DoubleVar(
            value=slot_anth.get("timeout") or self._draft.anthropic_timeout)
        self._llm_status_vars["anthropic"] = tk.StringVar(value="")
        self._build_provider_card(
            anth, slot_id="anthropic",
            fields=[
                ("api_key", self._var_llm_anth_key, "password"),
                ("model", self._var_llm_anth_model, "text"),
                ("timeout", self._var_llm_anth_timeout, "spin"),
            ],
        )

        # OpenAI-kompatibel
        oai = ttk.LabelFrame(frame, text=t("settings.llm.section.openai"), padding=8)
        oai.grid(row=2, column=0, columnspan=3, sticky="ew", pady=4)
        oai.columnconfigure(1, weight=1)
        slot_oai = (self._draft.llm.get("providers") or {}).get("openai") or {}
        self._var_llm_oai_key = tk.StringVar(value=slot_oai.get("api_key", ""))
        self._var_llm_oai_url = tk.StringVar(value=slot_oai.get("base_url", ""))
        self._var_llm_oai_model = tk.StringVar(value=slot_oai.get("model", "gpt-4o-mini"))
        self._var_llm_oai_timeout = tk.DoubleVar(value=slot_oai.get("timeout", 15.0))
        self._llm_status_vars["openai"] = tk.StringVar(value="")
        self._build_provider_card(
            oai, slot_id="openai",
            fields=[
                ("base_url", self._var_llm_oai_url, "text"),
                ("api_key", self._var_llm_oai_key, "password"),
                ("model", self._var_llm_oai_model, "text"),
                ("timeout", self._var_llm_oai_timeout, "spin"),
            ],
            help_key="settings.llm.help.openai_base_url",
        )

        # Ollama
        oll = ttk.LabelFrame(frame, text=t("settings.llm.section.ollama"), padding=8)
        oll.grid(row=3, column=0, columnspan=3, sticky="ew", pady=4)
        oll.columnconfigure(1, weight=1)
        slot_oll = (self._draft.llm.get("providers") or {}).get("ollama") or {}
        self._var_llm_oll_url = tk.StringVar(value=slot_oll.get("base_url", "http://localhost:11434"))
        self._var_llm_oll_model = tk.StringVar(value=slot_oll.get("model", "llama3.1:8b"))
        self._var_llm_oll_timeout = tk.DoubleVar(value=slot_oll.get("timeout", 30.0))
        self._llm_status_vars["ollama"] = tk.StringVar(value="")
        self._build_provider_card(
            oll, slot_id="ollama",
            fields=[
                ("base_url", self._var_llm_oll_url, "text"),
                ("model", self._var_llm_oll_model, "text"),
                ("timeout", self._var_llm_oll_timeout, "spin"),
            ],
            help_key="settings.llm.help.ollama_base_url",
        )

        # Zugangsdaten, für die ein erfolgreicher Test vorliegt. Weichen die
        # Felder beim Speichern davon ab, gilt der Anbieter als ungeprüft.
        self._llm_tested = {
            slot_id: self._llm_identity(self._llm_values(slot_id))
            for slot_id in ("anthropic", "openai") if self._draft.llm_validated(slot_id)
        }

    def _llm_values(self, slot_id: str) -> dict:
        """Aktuelle Feldwerte eines Anbieters im Format des llm-Blocks."""
        return {
            name: self._read_number(var) if name == "timeout" else var.get().strip()
            for name, var in self._llm_fields[slot_id].items()
        }

    @staticmethod
    def _llm_identity(values: dict) -> tuple:
        return tuple(values.get(name, "") for name in ("api_key", "base_url", "model"))

    def _build_provider_card(
        self,
        parent: ttk.LabelFrame,
        *,
        slot_id: str,
        fields: list[tuple[str, tk.Variable, str]],
        help_key: str | None = None,
    ) -> None:
        self._llm_fields[slot_id] = {fname: var for fname, var, _kind in fields}
        row = 0
        for fname, var, kind in fields:
            ttk.Label(parent, text=t(f"settings.llm.field.{fname}")).grid(row=row, column=0, sticky="w", pady=2)
            if kind == "password":
                e = ttk.Entry(parent, textvariable=var, show="*", width=36)
            elif kind == "spin":
                e = ttk.Spinbox(parent, from_=1, to=120, increment=1, width=8, textvariable=var)
            else:
                e = ttk.Entry(parent, textvariable=var, width=36)
            e.grid(row=row, column=1, sticky="ew")
            row += 1

        if help_key:
            ttk.Label(parent, text=t(help_key), foreground="#666", wraplength=560).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(2, 4)
            )
            row += 1

        btn = ttk.Button(parent, text=t("settings.button.test"),
                         command=lambda s=slot_id: self._on_llm_test(s))
        btn.grid(row=row, column=0, sticky="w", pady=(4, 0))
        self._llm_test_buttons[slot_id] = btn
        ttk.Label(parent, textvariable=self._llm_status_vars[slot_id]).grid(
            row=row, column=1, sticky="w", padx=(8, 0), pady=(4, 0)
        )

    def _on_routing_changed(self) -> None:
        self._draft.llm.setdefault("providers", {})
        self._draft.llm["default"] = self._var_llm_default.get()
        b = self._var_llm_business.get()
        r = self._var_llm_rage.get()
        l = self._var_llm_latex.get()
        self._draft.llm["business"] = None if b == "__default__" else b
        self._draft.llm["rage"] = None if r == "__default__" else r
        self._draft.llm["latex"] = None if l == "__default__" else l
        self._refresh_api_gated_widgets()

    def _on_llm_test(self, slot_id: str) -> None:
        status_var = self._llm_status_vars[slot_id]
        values = self._llm_values(slot_id)
        if values["timeout"] is None:
            status_var.set(f"{t('settings.llm.field.timeout')}: {t('settings.error.number_invalid')}")
            return
        status_var.set(t("provider.test.in_progress"))
        self._llm_test_buttons[slot_id].state(["disabled"])
        self._running_tests.add(slot_id)
        self._update_save_button()
        # Der Thread kennt nur die Werte und die Queue: Tk-Objekte dürfen
        # außerhalb des Tk-Threads weder benutzt noch freigegeben werden.
        answer: queue.SimpleQueue = queue.SimpleQueue()
        threading.Thread(target=lambda: answer.put(_ping(slot_id, values)),
                         name="ProviderTest", daemon=True).start()
        self._await_llm_test(slot_id, values, answer)

    def _await_llm_test(self, slot_id: str, values: dict, answer: queue.SimpleQueue) -> None:
        if not self._win.winfo_exists():
            return
        try:
            ok, err = answer.get_nowait()
        except queue.Empty:
            self._win.after(50, self._await_llm_test, slot_id, values, answer)
            return
        self._llm_test_buttons[slot_id].state(["!disabled"])
        self._running_tests.discard(slot_id)
        self._update_save_button()
        status_var = self._llm_status_vars[slot_id]

        # Ergebnis nur in den Draft schreiben — NICHT nach state.json. Erst
        # „Speichern" persistiert (via _persist_llm_draft → apply_settings).
        # So überlebt ein Testergebnis kein „Abbrechen". Die getesteten
        # Feldwerte wandern mit in den Draft, damit das API-Gating
        # (_any_llm_validated) sofort korrekt greift.
        self._draft.llm.setdefault("providers", {})[slot_id] = {**values, "validated": ok}
        identity = self._llm_identity(values)
        if ok:
            self._llm_tested[slot_id] = identity
            status_var.set(t("provider.test.success"))
        else:
            if self._llm_tested.get(slot_id) == identity:
                del self._llm_tested[slot_id]
            status_var.set(t("provider.test.error", detail=(err or "")[:80]))

        self._refresh_api_gated_widgets()

    def _persist_llm_draft(self) -> None:
        """Schreibt die UI-Variablen ins draft.llm-Schema und entfernt Legacy-Felder."""
        providers = self._draft.llm.setdefault("providers", {})
        for slot_id in self._llm_fields:
            values = self._llm_values(slot_id)
            if slot_id != "ollama":  # dort gibt es keinen Prüfstatus
                values["validated"] = self._llm_tested.get(slot_id) == self._llm_identity(values)
            providers[slot_id] = values
        self._draft.anthropic_api_key = providers["anthropic"]["api_key"]
        self._draft.anthropic_model = providers["anthropic"]["model"]
        self._draft.anthropic_timeout = providers["anthropic"]["timeout"]
        # Ein Key aus der .env bleibt dort. llm_resolve greift darauf zurück,
        # solange hier keiner steht.
        if providers["anthropic"]["api_key"] == os.getenv("ANTHROPIC_API_KEY"):
            providers["anthropic"]["api_key"] = ""

    def _on_external_language_change(self, _code: str) -> None:
        """Tray switched the UI language while this dialog is open. We can't
        cheaply rebuild every label, so we lock saving and show a notice
        telling the user to reopen the dialog."""
        try:
            if not self._win.winfo_exists():
                return
        except tk.TclError:
            return

        def _apply():
            try:
                self._error_var.set(t("settings.notice.language_changed"))
                self._language_changed = True
                self._update_save_button()
            except tk.TclError:
                pass

        try:
            self._win.after(0, _apply)
        except tk.TclError:
            pass
