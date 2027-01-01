"""Fenster für den ersten Start: lädt das Sprachmodell, erklärt danach das Diktat."""
import tkinter as tk
from tkinter import ttk
from typing import Callable

from vocix.i18n import t
from vocix.ui.hotkey_capture import format_hotkey

_WRAP = 420


class SetupWindow:
    """Zeigt nacheinander Download, Vorbereitung und „bereit“.

    Alle Methoden laufen im Tk-Thread; von außen geht der Weg über
    `StatusOverlay`. Abbrechen ist nur während des Downloads möglich. Danach
    schließt jede Taste nur noch das Fenster, VOCIX läuft weiter.
    """

    def __init__(self, win: tk.Toplevel, *, on_cancel: Callable[[], None]):
        # Erst hier: overlay importiert dieses Modul
        from vocix.ui.overlay import StatusOverlay as style

        self._win = win
        self._on_cancel = on_cancel
        self._state = "loading"

        def label(size: int, color: str, weight: str = "normal", **pack) -> tk.Label:
            widget = tk.Label(win, font=("Segoe UI", size, weight), fg=color, bg=style._DIALOG_BG,
                              justify="left", wraplength=_WRAP)
            widget.pack(anchor="w", **pack)
            return widget

        self._title = label(14, style._DIALOG_FG, "bold")
        self._body = label(11, style._DIALOG_FG, pady=(6, 14))
        self._bar = ttk.Progressbar(win, length=_WRAP, mode="indeterminate", maximum=100)
        self._bar.pack(anchor="w")
        self._detail = label(10, style._DIALOG_FG_MUTED, pady=(6, 14))
        self._button = tk.Button(win, width=12, font=("Segoe UI", 10), command=self._dismiss)
        self._button.pack(anchor="e")

        win.protocol("WM_DELETE_WINDOW", self._dismiss)
        win.bind("<Escape>", lambda _e: self._dismiss())
        # Enter bricht nichts ab: Wer gerade woanders tippt, soll den Download
        # nicht versehentlich beenden.
        win.bind("<Return>", lambda _e: self._dismiss() if self._state == "ready" else None)

        self._title.configure(text=t("setup.title"))
        self._body.configure(text=t("setup.body"))
        self._button.configure(text=t("setup.cancel"))
        self._bar.start()

    def set_progress(self, done: int, total: int) -> None:
        if self._state != "loading" or total <= 0:
            return
        percent = 100 if done >= total else min(99, round(done / total * 100))
        amount = t("setup.progress", done=round(done / 1_000_000), total=round(total / 1_000_000))
        self._bar.stop()
        self._bar.configure(mode="determinate", value=done / total * 100)
        self._detail.configure(text=f"{percent} %  ·  {amount}")

    def show_preparing(self) -> None:
        if self._state != "loading":
            return
        self._state = "preparing"
        self._detail.configure(text=t("setup.preparing"))
        self._button.configure(state="disabled")
        self._bar.configure(mode="indeterminate")
        self._bar.start()

    def show_ready(self, hotkey: str) -> None:
        if self._state not in ("loading", "preparing"):
            return
        self._state = "ready"
        self._bar.stop()
        self._bar.pack_forget()
        self._title.configure(text=t("setup.ready_title"))
        self._body.configure(text=t("setup.ready_body", hotkey=format_hotkey(hotkey)))
        self._detail.configure(text=t("setup.ready_hint"))
        self._button.configure(text=t("setup.start"), state="normal")
        # Auch ein minimiertes oder verdecktes Fenster kommt nach vorn, bleibt aber
        # nicht dauerhaft oben.
        if self._win.state() == "iconic":
            self._win.deiconify()
        self._win.attributes("-topmost", True)
        self._win.attributes("-topmost", False)

    def close(self) -> None:
        if self._state == "closed":
            return
        self._state = "closed"
        self._win.destroy()

    def _dismiss(self) -> None:
        if self._state == "ready":
            self.close()
        elif self._state == "loading":
            self._state = "cancelled"
            self._bar.stop()
            self._bar.pack_forget()
            self._detail.configure(text="")
            self._body.configure(text=t("setup.cancelled"))
            self._button.configure(state="disabled")
            self._on_cancel()
