"""VOCIX — Voice Capture & Intelligent eXpression.

Push-to-Talk: Pause halten → sprechen → loslassen (Hotkey konfigurierbar via VOCIX_HOTKEY_RECORD).
Moduswechsel: Ctrl+Shift+1 (Clean) / 2 (Business) / 3 (Rage).
"""

import gc
import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from functools import partial
from pathlib import Path

import keyboard

from vocix import __version__, i18n, install_info, single_instance, updater
from vocix.audio.recorder import MAX_SECONDS, SAMPLE_RATE, AudioRecorder
from vocix.config import DEFAULT_LOG_FILE, Config, load_state, update_state
from vocix.history import History
from vocix.hotkeys import HOTKEY_FIELDS, HotkeyBindError
from vocix.i18n import t
from vocix.output.injector import InsertBlocked, TextInjector
from vocix.snippets import SnippetExpander, SnippetsFileError
from vocix.stats import Stats
from vocix import wakeword
from vocix.processing.base import TextProcessor
from vocix.processing.business import BusinessProcessor
from vocix.processing.clean import CleanProcessor
from vocix.processing.latex import LatexProcessor
from vocix.processing.providers import ModelNotFoundError
from vocix.processing.rage import RageProcessor
from vocix.stt.base import STTEngine
from vocix.stt.whisper_stt import (
    ProgressCallback, WhisperSTT, cuda_available, load_any_local_stt, load_failure_reason, load_stt,
)
from vocix.ui import native_dialog
from vocix.ui.overlay import StatusOverlay
from vocix.ui.tray import TrayApp

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def _setup_logging(config: Config) -> None:
    """Konfiguriert Logging auf Console + Logfile mit konfigurierbarem Level."""
    level = getattr(logging, config.log_level, logging.INFO)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Console-Handler
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(level)
    console.setFormatter(logging.Formatter(_LOG_FORMAT, datefmt=_LOG_DATE_FORMAT))
    root_logger.addHandler(console)

    # Datei-Handler (RotatingFile: max 5 MB, 3 Backups)
    try:
        file_handler = logging.handlers.RotatingFileHandler(
            config.log_file,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(logging.Formatter(_LOG_FORMAT, datefmt=_LOG_DATE_FORMAT))
        root_logger.addHandler(file_handler)
    except OSError as e:
        root_logger.warning("Failed to create log file: %s", e)


logger = logging.getLogger(__name__)


class VocixApp:
    # Länger als normale Statusmeldungen: erscheint nur einmal und muss gelesen
    # werden können.
    _LONG_NOTICE_SECONDS = 8.0

    _STATE_PERSISTED_FIELDS = (
        "language", "translate_to_english",
        "default_mode", "hotkey_record", "hotkey_mode_a", "hotkey_mode_b", "hotkey_mode_c", "hotkey_mode_d",
        "log_level", "log_file",
        "overlay_display_seconds",
        "rdp_mode", "clipboard_delay", "paste_delay",
        "silence_threshold", "min_duration", "input_device", "history_enabled",
        "anthropic_api_key", "anthropic_model", "anthropic_timeout",
        "whisper_language_override",
    )

    def __init__(self):
        self._config = Config.load()
        _setup_logging(self._config)
        i18n.set_language(self._config.language)

        self._current_mode = self._config.default_mode
        self._running = True
        self._processing = False
        self._state_lock = threading.Lock()
        self._quit_event = threading.Event()

        logger.info("=" * 50)
        logger.info("VOCIX v%s starting...", __version__)
        logger.info("Log level: %s | Log file: %s", self._config.log_level, self._config.log_file)
        logger.info("Hotkey (PTT): %s", self._config.hotkey_record)
        for r in self._config.replaced_hotkeys:
            logger.warning("Invalid hotkey %s=%r from %s, using %r instead",
                           r.field, r.value, r.source, r.replacement)
        logger.info("Default mode: %s", self._config.default_mode)
        logger.info("API key: %s", "set" if self._config.anthropic_api_key else "NOT set (modes B/C fall back to A)")
        if self._config.rdp_mode:
            logger.info("RDP mode: active")
        logger.info("=" * 50)

        # Komponenten
        self._overlay = StatusOverlay(self._config)
        self._loading_text = t("overlay.loading_model")
        self._overlay.show(self._loading_text, "processing")

        self._recorder = AudioRecorder(self._config, on_limit=self._on_record_limit)
        self._overlay.set_level_source(
            lambda: self._recorder.current_level, is_recording=lambda: self._recorder.is_recording)
        self._startup_notice: str | None = None
        self._stt: STTEngine | None = None  # lädt _finish_start
        self._stt_reload_lock = threading.Lock()
        self._injector = TextInjector(self._config)
        self._history = History()
        self._stats = Stats()
        self._snippets = SnippetExpander()
        self._wakeword: wakeword.WakeWordListener | None = None
        self._wakeword_enabled = bool(load_state().get("wakeword_enabled", False))

        # Prozessoren
        self._processors: dict[str, TextProcessor] = {
            "clean": CleanProcessor(self._config),
            "business": BusinessProcessor(self._config),
            "rage": RageProcessor(self._config),
            "latex": LatexProcessor(self._config),
        }
        self._llm_notice: str | None = None
        self._wire_llm_fallback()

        # Tray
        self._tray = TrayApp(
            current_mode=self._current_mode,
            on_mode_change=self._set_mode,
            on_quit=self._quit,
            config=self._config,
            on_language_change=self._set_language,
            on_translate_toggle=self._set_translate,
            history=self._history,
            stats=self._stats,
            snippets=self._snippets,
            on_history_open=self._open_history,
            on_install_update=self._install_update,
            wakeword_available=wakeword.is_available(),
            wakeword_enabled=self._wakeword_enabled,
            on_wakeword_toggle=self._set_wakeword_enabled,
            on_show_about=self._show_about,
            on_show_stats=self._overlay.show_stats,
            on_overlay_message=self._overlay.show_temporary,
            on_whisper_model_change=self._set_whisper_model,
            on_whisper_acceleration_change=self._set_whisper_acceleration,
            cuda_available=cuda_available(),
            on_open_settings=self.open_settings,
        )

    _exit_code = 0

    @property
    def is_loading(self) -> bool:
        """Ob gerade ein Modell geladen oder heruntergeladen wird."""
        return self._stt_reload_lock.locked()

    def _finish_start(self) -> None:
        """Lädt das Modell und macht VOCIX bereit. Läuft im Hintergrund, damit
        das Tray auch während eines langen Downloads reagiert. Hält bis zum Ende
        des Ladens `_stt_reload_lock`, den der Aufrufer vorher nimmt."""
        try:
            loaded = self._load_initial_stt()
        except Exception:
            logger.critical("Start failed", exc_info=True)
            loaded = False
        finally:
            self._stt_reload_lock.release()
        if self._quit_event.is_set() or self._setup_cancelled:
            return
        if not loaded:
            self._exit_code = 1
            self._quit()
            return

        self._tray.refresh()  # Haken beim geladenen Modell
        if self._startup_notice:
            self._overlay.show_temporary(self._startup_notice, "error", seconds=self._LONG_NOTICE_SECONDS)
        elif not self._setup_open:  # dort steht es auch, mit kurzer Anleitung
            self._overlay.show_temporary(t("overlay.ready"), "done")
        self._maybe_show_llm_migration_hint()
        self._report_replaced_hotkeys()
        if self._setup_open:
            self._overlay.setup_ready(self._config.hotkey_record)
        logger.info("VOCIX ready — mode: %s | language: %s",
                    self._current_mode, self._config.language)

        # Erst jetzt: Bis hierher kann der Update-Helfer noch zur alten Version zurück
        self._finish_update()
        self._sync_install_info()
        if self._wakeword_enabled and wakeword.is_available():
            self._start_wakeword()
        for mode in ("business", "rage", "latex"):
            self._processors[mode].warm_up()

    def _show_download(self, model: str) -> ProgressCallback:
        """Liefert den Callback, der den Fortschritt im Overlay anzeigt."""
        shown = -1

        def show(done: int, total: int) -> None:
            nonlocal shown
            if not total:
                return
            percent = min(100, done * 100 // total)
            if percent == shown or self._quit_event.is_set():
                return
            shown = percent
            self._loading_text = t("overlay.downloading_model", name=model, percent=percent,
                                   total=round(total / 1_000_000))
            self._overlay.show(self._loading_text, "processing")
        return show

    _setup_open = False  # Fenster für den ersten Start, siehe _show_setup()
    _setup_cancelled = False

    def _show_setup(self) -> ProgressCallback:
        """Liefert den Callback für einen Download beim Start. Er öffnet ein
        Fenster mit Fortschritt, „Abbrechen“ und danach einer kurzen Anleitung:
        Neue Nutzer kennen weder das Overlay noch das Tray."""
        def show(done: int, total: int) -> None:
            if self._quit_event.is_set():
                return
            if not self._setup_open:
                self._setup_open = True
                self._overlay.open_setup(on_cancel=self._cancel_setup)
            if total and done >= total:
                self._overlay.setup_preparing()
            else:
                self._overlay.setup_progress(done, total)
        return show

    def _cancel_setup(self) -> None:
        """Beendet VOCIX während des ersten Downloads, der nächste Start setzt ihn
        fort. Die Pause lässt Zeit, den Hinweis darauf im Fenster zu lesen."""
        logger.info("First download cancelled by user")
        self._setup_cancelled = True
        quit_later = threading.Timer(1.5, self._quit)
        quit_later.daemon = True
        quit_later.start()

    def _load_initial_stt(self) -> bool:
        """Lädt das eingestellte Modell, notfalls ein anderes von der Platte.

        Klappt beides nicht, nennt ein Dialog die Ursache und es kommt False. Das
        Ausweichmodell gilt nur für diesen Lauf: In state.json bleibt der Wunsch
        des Nutzers stehen, damit er beim nächsten Start wieder versucht wird.
        """
        config = self._config
        wanted, folder = config.whisper_model, config.whisper_model_dir
        try:
            self._stt, fell_back_to_cpu = load_stt(config, on_progress=self._show_setup())
        except Exception as e:
            if self._setup_cancelled:
                return False
            if self._setup_open:
                self._overlay.close_setup()
                self._setup_open = False
            reason = load_failure_reason(e)
            logger.critical("Failed to load Whisper model '%s' (%s): %s", wanted, reason, e, exc_info=True)
            fallback = load_any_local_stt(config) if reason != "cpu" else None
            if fallback is None:
                native_dialog.show_error(
                    t("error.startup_title"),
                    t(f"error.startup.{reason}", model=wanted, folder=folder,
                      log=config.log_file, details=str(e)[:200]),
                )
                return False
            logger.warning("Using local model '%s' from %s instead", config.whisper_model, config.whisper_model_dir)
            self._stt = fallback
            if config.whisper_model == wanted:
                self._startup_notice = t("overlay.model_dir_fallback")
            else:
                self._startup_notice = t("overlay.model_fallback", wanted=wanted, active=config.whisper_model)
            return True
        if fell_back_to_cpu:
            logger.warning("GPU path unavailable — switched permanently to CPU")
            with update_state() as state:
                state["whisper_acceleration"] = "cpu"
            self._startup_notice = t("overlay.gpu_unavailable")
        return True

    def _wire_llm_fallback(self) -> None:
        """Verkabelt den Fallback-Hinweis der LLM-Modi. Er wird nur vorgemerkt:
        `_process_pipeline` zeigt ihn nach dem Einfügen statt „Eingefügt" — vorher
        angezeigt, wäre er nach Sekundenbruchteilen überschrieben."""
        def _on_llm_fallback(mode_name: str, reason: str, processor) -> None:
            logger.info("LLM fallback for %s: %s", mode_name, reason)
            error = processor.last_error
            if isinstance(error, ModelNotFoundError):
                self._llm_notice = t("provider.fallback.model_not_found",
                                     mode=mode_name, model=error.model)
            else:
                self._llm_notice = t("provider.fallback.toast", mode=mode_name)
        for mode in ("business", "rage", "latex"):
            processor = self._processors[mode]
            processor.set_fallback_callback(partial(_on_llm_fallback, processor=processor))

    def _set_mode(self, mode: str) -> None:
        self._current_mode = mode
        self._tray.update_mode(mode)
        proc = self._processors.get(mode)
        name = proc.name if proc else mode
        self._overlay.show_temporary(t("overlay.mode_switched", name=name), "done")
        logger.info("Mode: %s", mode)

    def _set_language(self, code: str) -> None:
        """Tray-Callback: UI + Whisper-STT + Prozessor-Prompts umschalten."""
        if code == self._config.language:
            return
        i18n.set_language(code)
        self._config.language = code
        with update_state() as state:
            state["language"] = code
        # Tray-Menü neu aufbauen (Labels jetzt in neuer Sprache)
        self._tray.refresh()
        self._overlay.show_temporary(t("overlay.ready"), "done")
        logger.info("Language switched: %s", code)

    def _set_whisper_model(self, model: str) -> None:
        if model == self._config.whisper_model:
            return
        self._reload_stt(model=model)

    def _set_whisper_acceleration(self, acceleration: str) -> None:
        if acceleration == self._config.whisper_acceleration:
            return
        self._reload_stt(acceleration=acceleration)

    def _reload_stt(self, model: str | None = None, acceleration: str | None = None,
                    model_dir: str | None = None) -> None:
        """Lädt WhisperSTT mit neuem Modell/Beschleunigung in einem Worker-Thread.

        Config und state.json bekommen die neuen Werte erst nach erfolgreichem
        Laden. Scheitert es, beschreiben beide weiter das aktive Modell.

        Pipeline-Aufrufe in einem parallelen Thread halten ihre eigene Referenz
        auf das alte STT-Objekt — der Tausch hier ist also race-frei. Ein zweiter
        Reload-Versuch während eines laufenden Reloads wird abgewiesen.
        """
        # Nur, was ausdrücklich gewählt wurde: Läuft ein Ausweichmodell, soll in
        # state.json der eigentliche Wunsch stehen bleiben. Ein Ordner dort hätte
        # außerdem Vorrang vor VOCIX_MODEL_DIR.
        changes = {name: value for name, value in (
            ("whisper_model", model), ("whisper_acceleration", acceleration), ("whisper_model_dir", model_dir),
        ) if value is not None}
        target_model = model or self._config.whisper_model
        target_accel = acceleration or self._config.whisper_acceleration
        if not self._stt_reload_lock.acquire(blocking=False):
            self._overlay.show_temporary(t("overlay.model_reload_busy"), "error")
            return
        self._pending_whisper = changes

        def _worker():
            try:
                self._overlay.show(t("overlay.loading_model_named", name=target_model), "processing")
                try:
                    new_stt = WhisperSTT(replace(self._config, **changes),
                                         on_progress=self._show_download(target_model))
                except Exception as e:
                    logger.error("Model switch failed (model=%s, accel=%s): %s",
                                 target_model, target_accel, e, exc_info=True)
                    self._overlay.show_temporary(
                        t("overlay.model_load_failed_active", active=self._config.whisper_model),
                        "error",
                    )
                    return
                old_stt = self._stt
                self._stt = new_stt
                # Nur die geladenen Werte in die gemeinsame Config schreiben. Der
                # Nutzer kann während des Ladens anderes umgestellt haben. Die
                # neue STT liest translate/language live von dieser Instanz.
                for name, value in changes.items():
                    setattr(self._config, name, value)
                new_stt._config = self._config
                # CUDA-VRAM des alten Modells deterministisch freigeben — sonst
                # bleibt es belegt, bis der Pipeline-Thread seine Referenz fallen
                # lässt (auf 4 GB-Karten OOM-Risiko bei large→tiny-Wechsel).
                del old_stt
                gc.collect()
                with update_state() as state:
                    state.update(changes)
                self._tray.refresh()
                logger.info("Whisper STT reloaded: model=%s, device=%s",
                            target_model, new_stt.device)
                self._overlay.show_temporary(
                    t("overlay.model_loaded", name=target_model, device=new_stt.device.upper()),
                    "done",
                )
            finally:
                self._pending_whisper = {}
                self._stt_reload_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def _set_translate(self, enabled: bool) -> None:
        self._config.translate_to_english = enabled
        with update_state() as state:
            state["translate_to_english"] = enabled
        logger.info("Translate-to-English: %s", enabled)

    def _open_history(self) -> None:
        """Tray-Callback: schreibt eine Textdatei mit allen History-Einträgen
        und öffnet sie im Default-Editor."""
        try:
            path = self._history.dump_text()
            os.startfile(str(path))
        except Exception as e:
            logger.error("History open failed: %s", e, exc_info=True)
            self._overlay.show_temporary(t("overlay.error"), "error")

    # Solange die Taste gehalten wird, meldet Windows den Druck laufend neu, nach
    # spätestens 1 s zum ersten Mal. Ein größerer Abstand ist ein neuer Druck,
    # auch wenn das Loslassen nie ankam (Sperrbildschirm).
    _KEY_REPEAT_GAP = 1.5
    _last_key_down = float("-inf")
    _ignore_held_key = False

    def _on_record_key_down(self) -> None:
        now = time.monotonic()
        is_repeat = now - self._last_key_down < self._KEY_REPEAT_GAP
        self._last_key_down = now
        if not is_repeat:
            self._ignore_held_key = False
            with self._state_lock:
                if self._processing:
                    # Unter dem Lock: Die Verarbeitung zeigt ihr Ergebnis danach
                    # an, der Hinweis bleibt also nicht stehen.
                    self._overlay.show(t("overlay.busy"), "processing")
                elif self._stt is None and not self._setup_open:
                    self._overlay.show(self._loading_text, "processing")
        if not self._ignore_held_key:
            self._on_record_start()

    def _on_record_key_up(self) -> None:
        self._last_key_down = float("-inf")
        self._on_record_stop()

    def _on_record_limit(self) -> None:
        """Höchstdauer erreicht: verarbeiten, was bis hierher gesprochen wurde."""
        self._ignore_held_key = True
        self._on_record_stop(limit_reached=True)

    def _on_record_start(self) -> None:
        if self._recorder.is_recording or self._stt is None:
            return
        with self._state_lock:
            if self._processing:
                logger.debug("Recording ignored — pipeline still running")
                return
        try:
            self._recorder.start()
            badge = t("overlay.translate_badge") if self._config.translate_to_english else None
            text = "overlay.recording_default_mic" if self._recorder.uses_replacement else "overlay.recording"
            self._overlay.show(t(text), "recording", badge=badge)
            logger.info(">> Recording started (hotkey pressed)")
        except RuntimeError as e:
            logger.error("Recording failed: %s", e)
            self._overlay.show_temporary(str(e), "error")
            self._ignore_held_key = True  # erst beim nächsten Druck wieder versuchen

    def _on_record_stop(self, limit_reached: bool = False) -> None:
        if not self._recorder.is_recording:
            return
        with self._state_lock:
            if self._processing:
                return  # Pipeline läuft bereits — zweiten Stop ignorieren
            self._processing = True
            # Modus beim Aufnahmeende einfrieren, damit ein Moduswechsel
            # während STT/Processing die laufende Pipeline nicht beeinflusst
            mode_snapshot = self._current_mode
        self._injector.remember_target()
        logger.info(">> Recording stopped (%s)", "limit reached" if limit_reached else "hotkey released")
        # Pipeline in separatem Thread, damit Hotkey-Handler nicht blockiert
        threading.Thread(target=self._process_pipeline, args=(mode_snapshot, limit_reached),
                         name="Pipeline", daemon=True).start()

    def _process_pipeline(self, mode: str, limit_reached: bool = False) -> None:
        text, status, seconds = t("overlay.error"), "error", None
        try:
            text, status, seconds = self._dictate(mode)
        except Exception as e:
            logger.error("Pipeline error: %s", e, exc_info=True)
        finally:
            if limit_reached:
                text = f"{t('overlay.recording_limit', minutes=MAX_SECONDS // 60)}\n{text}"
                seconds = self._LONG_NOTICE_SECONDS
            with self._state_lock:
                self._processing = False
                if seconds is None:
                    self._overlay.show_temporary(text, status)
                else:
                    self._overlay.show_temporary(text, status, seconds=seconds)

    def _dictate(self, mode: str) -> tuple[str, str, float | None]:
        """Von der Aufnahme bis zum Einfügen. Liefert die Abschlussmeldung für
        das Overlay: Text, Status und Anzeigedauer (None = wie eingestellt)."""
        audio = self._recorder.stop()
        if audio is None:
            logger.warning("No usable recording (too short or too quiet)")
            return t("overlay.no_speech"), "error", None

        logger.info("   Audio: %.1fs recorded", len(audio) / SAMPLE_RATE)

        # STT
        self._overlay.show(t("overlay.transcribing"), "processing")
        stt = self._stt
        device = stt.device
        raw_text = stt.transcribe(audio)
        gpu_failed = stt.device != device
        if not raw_text.strip():
            logger.warning("STT returned empty text")
            return t("overlay.no_text"), "error", None

        # Transformation — Modus-Snapshot vom Aufnahmeende verwenden
        processor = self._processors.get(mode, self._processors["clean"])
        self._overlay.show(t("overlay.processing", name=processor.name), "processing")
        self._llm_notice = None
        processed_text = processor.process(raw_text)

        if not processed_text.strip():
            logger.warning("Processor returned empty result")
            return t("overlay.empty_result"), "error", None

        # Snippet-Expansion (z.B. /sig → Signatur). Läuft nach dem Modus-
        # Prozessor, sodass Claude den Platzhalter unangetastet lässt.
        snippets_broken = False
        try:
            self._snippets.reload()
        except SnippetsFileError:
            snippets_broken = True
        try:
            processed_text = self._snippets.expand(processed_text)
        except Exception:
            logger.exception("Expanding snippets failed, using the text as it is")

        logger.info("   Result (%s): %d chars", processor.name, len(processed_text))
        logger.debug("   Result: %s", processed_text)

        # Vor dem Einfügen sichern: Scheitert es, ist der Text noch da.
        keep_history = self._config.history_enabled
        if keep_history:
            try:
                self._history.add(processed_text, mode)
            except Exception:
                logger.exception("Saving to history failed")
            self._tray.refresh_history()

        try:
            self._injector.inject(processed_text)
        except InsertBlocked as e:
            logger.warning("Not inserted, text is in the clipboard: %s", e.message_key)
            return t(e.message_key), "error", self._LONG_NOTICE_SECONDS
        except Exception:
            logger.exception("Inserting failed")
            message = t("overlay.insert_failed" if keep_history else "overlay.insert_failed_no_history")
            return message, "error", self._LONG_NOTICE_SECONDS
        logger.info("   Text injected (%d chars)", len(processed_text))
        self._stats.record(processed_text, mode)

        if gpu_failed:
            return t("overlay.gpu_unavailable"), "error", self._LONG_NOTICE_SECONDS
        if self._llm_notice:
            return self._llm_notice, "error", None
        if snippets_broken:
            return t("overlay.snippets_broken"), "error", self._LONG_NOTICE_SECONDS
        return t("overlay.inserted"), "done", None

    def _register_hotkeys(self, config: Config | None = None) -> None:
        config = config if config is not None else self._config
        # Push-to-Talk: Einzeltaste via on_press_key/on_release_key. Kombos
        # werden bereits in Config.__post_init__ abgelehnt (ADR 004).
        record_key = config.hotkey_record
        keyboard.on_press_key(record_key, lambda e: self._on_record_key_down(), suppress=False)
        keyboard.on_release_key(record_key, lambda e: self._on_record_key_up(), suppress=False)

        # Moduswechsel
        keyboard.add_hotkey(config.hotkey_mode_a, lambda: self._set_mode("clean"))
        keyboard.add_hotkey(config.hotkey_mode_b, lambda: self._set_mode("business"))
        keyboard.add_hotkey(config.hotkey_mode_c, lambda: self._set_mode("rage"))
        keyboard.add_hotkey(config.hotkey_mode_d, lambda: self._set_mode("latex"))

        logger.info("Hotkeys registered: '%s' (PTT), %s/%s/%s/%s (modes)",
                     record_key,
                     config.hotkey_mode_a,
                     config.hotkey_mode_b,
                     config.hotkey_mode_c,
                     config.hotkey_mode_d)

    def _rebind_hotkeys(self, new_config: Config) -> None:
        """Hotkeys auf den Stand von `new_config` umbinden.

        `keyboard.unhook_all()` wirft alle vorhandenen Bindings weg, danach
        registriert `_register_hotkeys()` PTT- und Modus-Hotkeys neu. Scheitert
        das, werden die Hotkeys der laufenden Config wiederhergestellt und
        `HotkeyBindError` geworfen.
        """
        keyboard.unhook_all()
        try:
            self._register_hotkeys(new_config)
        except Exception as e:
            logger.error("Binding new hotkeys failed, restoring previous ones: %s", e)
            keyboard.unhook_all()
            try:
                self._register_hotkeys()
            except Exception as restore_error:
                logger.error("Restoring previous hotkeys failed: %s", restore_error)
            raise HotkeyBindError(str(e)) from e

    def _report_replaced_hotkeys(self) -> None:
        """Meldet beim Laden ersetzte Hotkeys und korrigiert state.json.

        Nur Werte aus state.json werden überschrieben, damit der Hinweis genau
        einmal erscheint. Kam der Wert aus der Umgebung/.env, bleibt state.json
        unberührt: Ein Eintrag dort hätte Vorrang und würde eine spätere
        Korrektur der .env unwirksam machen.
        """
        replaced = self._config.replaced_hotkeys
        if not replaced:
            return
        corrections = {r.field: r.replacement for r in replaced if r.from_state}
        if corrections:
            with update_state() as state:
                state.update(corrections)
        self._overlay.show_temporary(
            "\n".join(
                t("overlay.hotkey_replaced", field=t(f"settings.field.{r.field}"),
                  value=r.value, replacement=r.replacement)
                for r in replaced
            ),
            "error",
            seconds=self._LONG_NOTICE_SECONDS,
        )

    # Felder, die nur beim Programmstart konsumiert werden (Log-Handler werden
    # einmalig angehängt) — Änderungen daran greifen erst nach einem Neustart.
    _RESTART_REQUIRED_FIELDS = ("log_level", "log_file")
    # Schreibt nur _reload_stt, und zwar erst, wenn das Modell geladen ist.
    _WHISPER_FIELDS = ("whisper_model", "whisper_acceleration", "whisper_model_dir")
    _pending_whisper: dict = {}  # was gerade geladen wird

    def apply_settings(self, new_config) -> bool:
        """Übernimmt einen neuen Config-Stand: Hotkeys neu binden,
        persistieren, dann selektiv Sprache umschalten, Tray refreshen und
        Whisper neu laden — abhängig vom Diff zur alten Config.

        Die Hotkeys kommen zuerst, weil nur sie scheitern können: Bei
        `HotkeyBindError` sind die alten wieder aktiv, Config und state.json
        unverändert.

        Aktualisiert die *gemeinsame* Config-Instanz in-place (`update_from`),
        damit alle Komponenten, die eine Referenz halten, den neuen Stand live
        sehen. Gibt True zurück, wenn ein Feld geändert wurde, das erst nach
        einem Neustart wirksam wird (Log-Level/Log-Datei)."""
        # Snapshot VOR der In-place-Mutation — sonst zeigt `old` bereits die
        # neuen Werte, weil es dieselbe Instanz wäre.
        old = replace(self._config)

        if any(getattr(old, f) != getattr(new_config, f) for f in HOTKEY_FIELDS):
            self._rebind_hotkeys(new_config)

        with update_state() as s:
            for field_name in self._STATE_PERSISTED_FIELDS:
                if field_name in ("anthropic_api_key", "anthropic_model", "anthropic_timeout"):
                    continue
                s[field_name] = getattr(new_config, field_name)
            if Path(new_config.log_file) == DEFAULT_LOG_FILE:
                del s["log_file"]  # zieht so mit dem Programmordner um
            # Neues llm-Schema (führt) — komplett aus draft.llm übernehmen
            if isinstance(new_config.llm, dict) and new_config.llm:
                s["llm"] = new_config.llm
                # Legacy-Felder ausräumen, sobald neues Schema vorhanden ist
                for legacy in ("anthropic_api_key", "anthropic_model",
                               "anthropic_timeout", "anthropic_key_validated"):
                    s.pop(legacy, None)
            else:
                # Pre-Migration-Pfad — alte Felder weiter pflegen
                s["anthropic_api_key"] = new_config.anthropic_api_key
                s["anthropic_model"] = new_config.anthropic_model
                s["anthropic_timeout"] = new_config.anthropic_timeout

        # Gemeinsame Instanz in-place aktualisieren (statt Referenz ersetzen).
        self._config.update_from(new_config, skip=self._WHISPER_FIELDS)

        if old.language != new_config.language:
            i18n.set_language(new_config.language)

        if self._tray is not None:
            self._tray.refresh()

        changed = any(
            getattr(old, f) != getattr(new_config, f)
            for f in self._STATE_PERSISTED_FIELDS + self._WHISPER_FIELDS
        ) or old.llm != new_config.llm
        if changed and self._overlay is not None:
            self._overlay.show_temporary(t("settings.notice.saved"), "done")

        listener = getattr(self, "_wakeword", None)
        if old.input_device != new_config.input_device and listener is not None and listener.is_running:
            listener.stop()
            listener.start()

        # Zuletzt, damit „Lade Modell…“ nicht sofort von „Gespeichert“ verdeckt wird
        model, acceleration, model_dir = (
            getattr(new_config, f) if getattr(new_config, f) != getattr(old, f) else None
            for f in self._WHISPER_FIELDS)
        if model or acceleration or model_dir:
            self._reload_stt(model, acceleration, model_dir)

        return any(
            getattr(old, f) != getattr(new_config, f)
            for f in self._RESTART_REQUIRED_FIELDS
        )

    def restart(self) -> None:
        """Startet VOCIX neu, um Einstellungen wirksam zu machen, die nur beim
        Start konsumiert werden. Die Settings sind zu diesem Zeitpunkt bereits
        in state.json persistiert. Spawnt einen neuen Prozess, fährt den
        aktuellen sauber herunter und erzwingt nach kurzer Frist os._exit —
        analog zum Update-Helper (non-daemon Threads würden sonst hängen)."""
        logger.info("Restarting VOCIX to apply restart-only settings")
        if self._pending_whisper:
            # Das Laden endet mit diesem Prozess, die neue Instanz übernimmt es.
            with update_state() as state:
                state.update(self._pending_whisper)
        single_instance.release()
        try:
            if getattr(sys, "frozen", False):
                args = [sys.executable]
            else:
                args = [sys.executable, "-m", "vocix.main"]
            flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
            subprocess.Popen(args, creationflags=flags, close_fds=True)
        except Exception as e:
            logger.error("Restart spawn failed: %s", e, exc_info=True)
            single_instance.acquire()
            if self._overlay is not None:
                self._overlay.show_temporary(t("overlay.error"), "error")
            return
        threading.Timer(2.0, lambda: os._exit(0)).start()
        # Der Dialog ruft aus dem Overlay-Thread auf, und _quit() wartet auf ihn.
        threading.Thread(target=self._quit, name="Restart", daemon=True).start()

    def open_settings(self) -> None:
        """Tray-Callback: Settings-Dialog im Overlay-Tk-Thread öffnen."""
        if self._overlay is not None:
            self._overlay.show_settings(self._config, self.apply_settings, self.restart)

    def _quit(self) -> None:
        logger.info("VOCIX shutting down...")
        self._running = False
        if self._wakeword is not None:
            self._wakeword.stop()
        keyboard.unhook_all()
        try:
            self._tray.stop()
        except Exception as e:
            logger.warning("Tray stop failed: %s", e)
        self._overlay.destroy()
        # Main-Thread aus run() entlassen. sys.exit() hier wirkt nur im
        # Tray-Thread (Daemon) und würde den Prozess nicht beenden.
        self._quit_event.set()

    def _maybe_show_llm_migration_hint(self) -> None:
        """Einmaliger Hinweis bei Update von einer Vorversion mit Alt-Key."""
        state = load_state()
        if state.get("llm_migration_seen"):
            return
        if not self._config.anthropic_api_key:
            return
        # Wenn der User schon ein neues llm-Schema hat, ist nichts zu sagen.
        # Config statt state: Dort ist geprüft, dass llm ein Objekt ist.
        if self._config.llm.get("providers"):
            return
        self._overlay.show_temporary(t("migration.llm.headline"), "error")
        with update_state() as s:
            s["llm_migration_seen"] = True

    def _show_about(self) -> None:
        """Tray-Callback: About-Dialog im Overlay-Tk-Thread öffnen."""
        self._overlay.show_about(
            title=t("about.title"),
            version=f"VOCIX v{__version__}",
            tagline=t("about.tagline"),
            description=t("about.description"),
            url="https://vocix.de",
        )

    def _set_wakeword_enabled(self, enabled: bool) -> None:
        """Tray-Toggle: Wake-Word ein/aus. Persistiert in state.json."""
        self._wakeword_enabled = enabled
        with update_state() as state:
            state["wakeword_enabled"] = enabled
        if enabled:
            self._start_wakeword()
        else:
            self._stop_wakeword()

    def _start_wakeword(self) -> None:
        if not wakeword.is_available():
            logger.warning("Wake-word requested but openwakeword is missing")
            self._overlay.show_temporary(t("overlay.wakeword_unavailable"), "error")
            return
        if self._wakeword is None:
            self._wakeword = wakeword.WakeWordListener(
                on_detect=self._on_wakeword_triggered,
                input_device=lambda: self._config.input_device,
            )
        try:
            self._wakeword.start()
            self._overlay.show_temporary(t("overlay.wakeword_on"), "done")
        except Exception as e:
            logger.error("Wake-word start failed: %s", e, exc_info=True)
            self._overlay.show_temporary(t("overlay.error"), "error")

    def _stop_wakeword(self) -> None:
        if self._wakeword is not None:
            self._wakeword.stop()
        self._overlay.show_temporary(t("overlay.wakeword_off"), "done")

    def _on_wakeword_triggered(self) -> None:
        """Vom Listener-Thread aufgerufen, sobald das Wake-Word fällt.

        Startet die Aufnahme wie ein PTT-Press und überwacht den RMS-Pegel —
        nach `silence_seconds` ohne Signal wird die Pipeline ausgelöst.
        """
        if self._recorder.is_recording:
            return
        with self._state_lock:
            if self._processing:
                return
        self._on_record_start()
        threading.Thread(
            target=self._wakeword_silence_watch,
            args=(self._current_mode,),
            name="WakeWordSilenceWatch",
            daemon=True,
        ).start()

    def _wakeword_silence_watch(self, mode: str) -> None:
        """Stoppt die Aufnahme automatisch nach Stille — Pendant zum PTT-Release.

        - `min_speech_seconds` muss erst Sprache erkannt worden sein, bevor
          Stille überhaupt zählt (sonst stoppt es noch vor dem ersten Wort).
        - `silence_seconds` ununterbrochene Stille = Pipeline auslösen.
        - `max_seconds` als Sicherheitsnetz, falls Stille-Erkennung versagt.
        """
        poll_interval = 0.1
        min_speech_seconds = 0.6
        silence_seconds = 1.5
        max_seconds = 30.0

        start = time.monotonic()
        speech_started = False
        silence_run = 0.0

        while self._recorder.is_recording:
            time.sleep(poll_interval)
            elapsed = time.monotonic() - start
            level = self._recorder.current_level
            if level >= self._config.silence_threshold:
                speech_started = True
                silence_run = 0.0
            elif speech_started:
                silence_run += poll_interval
                if silence_run >= silence_seconds:
                    break
            if elapsed >= max_seconds:
                logger.info("Wake-word recording: max_seconds reached")
                break

        if self._recorder.is_recording:
            self._on_record_stop()

    def _install_update(self, info: updater.UpdateInfo) -> None:
        """Tray-Callback: ZIP herunterladen, verifizieren, Helper-Batch starten,
        VOCIX beenden — Helper tauscht die Dateien aus und startet neu."""
        try:
            updater.install_update(info)
        except Exception as e:
            logger.error("install_update failed: %s", e, exc_info=True)
            self._overlay.show_temporary(t("overlay.error"), "error")
            raise
        # Helper läuft bereits und wartet auf Prozessende — sauber beenden.
        logger.info("Update helper started, shutting down VOCIX for replacement")
        self._quit()
        # Sicherheitsnetz: non-daemon Threads (audio, keyboard hooks, pystray)
        # können _quit() überleben und den Prozess am Leben halten — der
        # Helper-Batch würde dann ewig auf das Prozess-Ende warten.
        threading.Timer(2.0, lambda: os._exit(0)).start()

    def _finish_update(self) -> None:
        """Gibt nach einem Update die alte Version zum Löschen frei und meldet,
        wenn der Helfer sie stattdessen wiederherstellen musste."""
        if updater.finish_update() is False:
            self._overlay.show_temporary(
                t("overlay.update_rolled_back"), "error", seconds=self._LONG_NOTICE_SECONDS)

    def _sync_install_info(self) -> None:
        """Hält die Version unter „Installierte Apps“ nach einem Update aktuell."""
        if not updater.is_frozen_bundle():
            return
        try:
            if install_info.sync_display_version(__version__, updater.install_dir()):
                logger.info("Installed version updated to %s", __version__)
        except OSError as e:
            logger.warning("Installed version could not be updated: %s", e)

    def _start_update_check(self) -> None:
        """Startet asynchronen Update-Check im Hintergrund. Silent bei Fehlern."""
        skip_version = load_state().get("skip_update_version")
        updater.check_async(
            current_version=__version__,
            skip_version=skip_version,
            on_update_found=self._tray.set_update_available,
        )

    def run(self) -> int:
        """Läuft bis zum Beenden und liefert den Exit-Code."""
        self._tray.start()
        self._register_hotkeys()
        self._start_update_check()
        self._stt_reload_lock.acquire()
        threading.Thread(target=self._finish_start, name="Start", daemon=True).start()

        logger.info("VOCIX running. To quit: tray icon -> Quit")
        try:
            # Blockiert bis _quit() das Event setzt (aus Tray-Thread oder Ctrl+C).
            # keyboard.wait() blockiert auch nach unhook_all() weiter, daher
            # verwenden wir ein eigenes Event.
            while not self._quit_event.wait(timeout=0.5):
                pass
        except KeyboardInterrupt:
            self._quit()
        return self._exit_code


def _notify_already_running() -> None:
    """Zweitinstanz: kurze Overlay-Meldung anzeigen und sauber beenden."""
    config = Config.load()
    i18n.set_language(config.language)
    overlay = StatusOverlay(config)
    overlay.show_temporary(t("overlay.already_running"), "error")
    # Overlay blendet sich nach overlay_display_seconds selbst aus — danach
    # noch kurz Luft für das Hide-Rendering, dann Tk sauber abbauen.
    time.sleep(config.overlay_display_seconds + 0.4)
    overlay.destroy()


def main():
    if not single_instance.acquire():
        _notify_already_running()
        return
    app = VocixApp()
    exit_code = app.run()
    if app.is_loading:
        # Python wartet beim Beenden auf die Download-Threads von huggingface_hub.
        # Der nächste Start setzt den Download fort.
        logging.shutdown()
        os._exit(exit_code)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
