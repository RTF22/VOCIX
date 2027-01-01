import copy
import ctypes
import logging
import math
import os
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field, fields as dataclass_fields
from pathlib import Path
from typing import Iterator

from dotenv import load_dotenv

from vocix import dpapi, safe_json
from vocix.hotkeys import DEFAULT_HOTKEYS, ReplacedHotkey, resolve_hotkeys
from vocix.processing.providers import ProviderConfig

logger = logging.getLogger(__name__)

# Serialisiert Zugriffe auf state.json. Update-Thread (updater) und Tray-Thread
# können parallel laden/schreiben wollen; ohne Lock könnten Schreibvorgänge
# sich gegenseitig überschreiben oder eine halbgeschriebene Datei hinterlassen.
_STATE_LOCK = threading.RLock()


def _get_app_dir() -> Path:
    """Gibt das Anwendungsverzeichnis zurück — funktioniert sowohl als Script als auch als .exe."""
    if getattr(sys, "frozen", False):
        # PyInstaller .exe: Verzeichnis der .exe
        return Path(sys.executable).resolve().parent
    # Normaler Python-Aufruf: Projektverzeichnis (eine Ebene über vocix/)
    return Path(__file__).resolve().parent.parent


APP_DIR = _get_app_dir()

# Wählbare Eingabesprachen (Whisper-Codes) mit Eigennamen. Die Oberfläche gibt
# es nur auf Deutsch und Englisch.
INPUT_LANGUAGES = {
    "de": "Deutsch", "en": "English", "fr": "Français", "es": "Español", "it": "Italiano",
    "nl": "Nederlands", "pl": "Polski", "pt": "Português", "tr": "Türkçe", "ru": "Русский",
    "ja": "日本語", "zh": "中文",
}

DEFAULT_MODEL_DIR = APP_DIR / "models"
DEFAULT_LOG_FILE = APP_DIR / "vocix.log"

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-6"

# Von Anthropic abgeschaltete Modelle, Anfragen enden mit 404. Quelle, dort als
# „Retired" geführt (Stand 27.12.2026):
# https://platform.claude.com/docs/en/about-claude/model-deprecations
RETIRED_ANTHROPIC_MODELS = frozenset({
    "claude-sonnet-4-5-20250929", "claude-sonnet-4-5",
    "claude-opus-4-1-20250805",
    "claude-opus-4-20250514",
    "claude-sonnet-4-20250514",
    "claude-3-7-sonnet-20250219",
    "claude-3-5-sonnet-20241022", "claude-3-5-sonnet-20240620",
    "claude-3-5-haiku-20241022",
    "claude-3-opus-20240229", "claude-3-sonnet-20240229", "claude-3-haiku-20240307",
    "claude-2.1", "claude-2.0",
    "claude-1.3", "claude-1.2", "claude-1.1", "claude-1.0",
    "claude-instant-1.2", "claude-instant-1.1", "claude-instant-1.0",
})


def _is_retired_model(model: object) -> bool:
    return isinstance(model, str) and model.strip() in RETIRED_ANTHROPIC_MODELS


def _migrate_retired_models(state: dict) -> bool:
    """Ersetzt abgeschaltete Claude-Modelle im State durch den Default.

    Betrifft das alte Feld `anthropic_model` und den Anthropic-Slot im
    `llm`-Block. Gibt True zurück, wenn etwas geändert wurde.
    """
    changed = False
    if _is_retired_model(state.get("anthropic_model")):
        state["anthropic_model"] = DEFAULT_ANTHROPIC_MODEL
        changed = True
    llm = state.get("llm")
    providers = llm.get("providers") if isinstance(llm, dict) else None
    slot = providers.get("anthropic") if isinstance(providers, dict) else None
    if isinstance(slot, dict) and _is_retired_model(slot.get("model")):
        slot["model"] = DEFAULT_ANTHROPIC_MODEL
        changed = True
    return changed


def _migrate_input_language(state: dict) -> bool:
    """Übernimmt Eingabesprachen wie „fr“, die der Dialog bis 1.5.2 in
    `language` schrieb. Gibt True zurück, wenn etwas geändert wurde."""
    language = state.get("language")
    if language in ("de", "en") or language not in INPUT_LANGUAGES:
        return False
    del state["language"]
    state["whisper_language_override"] = state.get("whisper_language_override") or language
    return True


def _migrate(state: dict) -> bool:
    return any([_migrate_retired_models(state), _migrate_input_language(state)])


def _positive_number(value: object, default: float) -> float:
    """`value` als Zahl größer 0, sonst `default`."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return default
    try:
        number = float(value)
    except ValueError:
        return default
    return number if math.isfinite(number) and number > 0 else default


def _get_state_file() -> Path:
    """Pfad zur persistenten State-Datei für User-Einstellungen (z.B. übersprungene Update-Versionen)."""
    appdata = os.getenv("APPDATA")
    base = Path(appdata) if appdata else APP_DIR
    return base / "VOCIX" / "state.json"


STATE_FILE = _get_state_file()


def _stored_keys(state: dict) -> Iterator[tuple[dict, str, str]]:
    """Alle API-Keys im State als (Dict, Name, Wert). In state.json stehen sie
    verschlüsselt, im Speicher im Klartext."""
    llm = state.get("llm")
    providers = llm.get("providers") if isinstance(llm, dict) else None
    slots = providers.values() if isinstance(providers, dict) else ()
    for holder, name in ((state, "anthropic_api_key"), *((slot, "api_key") for slot in slots)):
        value = holder.get(name) if isinstance(holder, dict) else None
        if isinstance(value, str) and value:
            yield holder, name, value


def _encrypt_keys(state: dict) -> dict:
    """Kopie von `state` für die Platte. Das Original gehört oft der Config."""
    state = copy.deepcopy(state)
    for holder, name, key in _stored_keys(state):
        try:
            holder[name] = dpapi.protect(key)
        except OSError as e:
            logger.warning("API key could not be encrypted, storing it as it is: %s", e)
    return state


def _decrypt_keys(state: dict) -> dict:
    for holder, name, value in _stored_keys(state):
        if not dpapi.is_protected(value):
            continue  # Bestand bis 1.5.3, siehe _encrypt_existing_keys
        try:
            holder[name] = dpapi.unprotect(value)
        except (OSError, ValueError) as e:
            # Datei stammt von einem anderen Rechner oder Benutzerkonto
            logger.warning("Stored API key cannot be decrypted, please enter it again: %s", e)
            holder[name] = ""
    return state


def _encrypt_existing_keys() -> None:
    """Verschlüsselt Keys, die bis 1.5.3 im Klartext gespeichert wurden."""
    with _STATE_LOCK:
        try:
            stored = safe_json.read_json(STATE_FILE, dict) or {}
        except safe_json.UnreadableError:
            return  # beim nächsten Start wieder
        if any(not dpapi.is_protected(value) for _, _, value in _stored_keys(stored)):
            save_state(_decrypt_keys(stored))


def _read_state() -> tuple[dict, bool]:
    """Liefert (State, überschreibbar). Ist die Datei nur gesperrt, kommt der
    State aus der `.bak` und darf nicht zurückgeschrieben werden."""
    try:
        return _decrypt_keys(safe_json.read_json(STATE_FILE, dict) or {}), True
    except safe_json.UnreadableError as e:
        logger.warning("Failed to read state file, using backup: %s", e)
        return _decrypt_keys(safe_json.read_backup(STATE_FILE, dict) or {}), False


def load_state() -> dict:
    """Lädt persistenten State. Beschädigte oder gesperrte Datei: Stand der
    letzten Sicherung. Liefert {}, wenn die Datei fehlt oder nichts zu retten ist."""
    with _STATE_LOCK:
        return _read_state()[0]


def save_state(state: dict) -> None:
    """Schreibt State-Dict nach STATE_FILE. Fehler werden geloggt, nicht geraised."""
    with _STATE_LOCK:
        try:
            safe_json.write_json(STATE_FILE, _encrypt_keys(state), ensure_ascii=True)
        except OSError as e:
            logger.warning("Failed to save state file: %s", e)


@contextmanager
def update_state():
    """Atomares Read-Modify-Write für state.json.

    Beispiel:
        with update_state() as s:
            s["skip_update_version"] = "1.2.3"
    Der gesamte Zyklus läuft unter `_STATE_LOCK`, sodass parallele Mutationen
    aus verschiedenen Threads sich nicht mehr gegenseitig überschreiben.

    Ist state.json auch nach mehreren Versuchen gesperrt, wird die Änderung nur
    geloggt und nicht gespeichert — wie bei einem fehlgeschlagenen Schreiben.
    """
    with _STATE_LOCK:
        state, writable = _read_state()
        yield state
        if writable:
            save_state(state)
        else:
            logger.warning("State change not saved: state file was not readable")


def windows_ui_language() -> str:
    """„de“ auf einem deutschsprachigen Windows, sonst „en“."""
    try:
        language_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):
        return "en"
    return "de" if language_id & 0x3FF == 0x07 else "en"  # untere 10 Bit = Sprache ohne Land


def _language_without_choice() -> str:
    """Sprache, solange keine gespeichert ist. Neue Nutzer bekommen die ihres
    Windows. Wer VOCIX schon benutzt, behält Deutsch, die Vorgabe bis 1.5.3."""
    try:
        known_user = any(entry.is_file() for entry in STATE_FILE.parent.iterdir())
    except OSError:
        known_user = False
    return "de" if known_user else windows_ui_language()


# Frühere Versionen schrieben auch die Standardpfade in state.json (Log bis 1.5.3,
# Modelle 1.5.0 bis 1.5.2). Nach einem Umzug des Programmordners zeigen sie auf den
# alten. Fehlt dagegen das ganze Laufwerk, ist es wohl nur nicht angeschlossen.

def _log_left_behind(log_file: Path) -> bool:
    return Path(log_file.anchor).exists() and not log_file.parent.is_dir()


def _models_left_behind(folder: Path) -> bool:
    if folder.is_dir() or not Path(folder.anchor).exists():
        return False
    return not folder.parent.is_dir() or DEFAULT_MODEL_DIR.is_dir()


# Längere Wartezeiten für die Clipboard-Synchronisation über Remote Desktop
RDP_CLIPBOARD_DELAY = 0.2
RDP_PASTE_DELAY = 0.4


@dataclass
class Config:
    # Sprache von UI und Claude-Prompts; Whisper folgt ihr, solange
    # `whisper_language_override` leer ist.
    # Priorität: state.json > VOCIX_LANGUAGE > Windows-Sprache beim ersten Start
    language: str = field(default_factory=lambda: os.getenv("VOCIX_LANGUAGE", "de"))

    # Whisper-Modell. faster-whisper akzeptiert tiny/base/small/medium/
    # large-v3/large-v3-turbo sowie HF-Repo-IDs. Override via state.json > env.
    whisper_model: str = field(
        default_factory=lambda: os.getenv("VOCIX_WHISPER_MODEL", "small")
    )
    # Hardware-Beschleunigung: "auto" (CUDA wenn verfügbar, sonst CPU),
    # "gpu" (CUDA erzwingen), "cpu" (CPU erzwingen). Override state.json > env.
    whisper_acceleration: str = field(
        default_factory=lambda: os.getenv("VOCIX_WHISPER_ACCELERATION", "auto")
    )
    # Eingabesprache, falls sie von `language` abweicht (Dialog oder
    # VOCIX_WHISPER_LANGUAGE) — leerer String = koppeln.
    whisper_language_override: str = field(
        default_factory=lambda: os.getenv("VOCIX_WHISPER_LANGUAGE", "")
    )
    whisper_model_dir: str = field(default_factory=lambda: os.getenv(
        "VOCIX_MODEL_DIR", str(DEFAULT_MODEL_DIR)
    ))

    @property
    def whisper_language(self) -> str:
        return self.whisper_language_override or self.language

    # Audio
    input_device: str = ""  # Name des Mikrofons, leer = Windows-Standard
    channels: int = 1
    silence_threshold: float = 0.01  # RMS unter diesem Wert = Stille
    min_duration: float = 0.5        # Mindestaufnahmelänge in Sekunden

    # Hotkeys (konfigurierbar via .env — Werte wie von der 'keyboard'-Library erwartet)
    # Aufnahme: Einzeltaste ("pause", "scroll lock", "f7"), Moduswechsel auch
    # Kombinationen ("ctrl+shift+1"). Geprüft wird in load(), siehe hotkeys.py.
    hotkey_record: str = field(default_factory=lambda: os.getenv("VOCIX_HOTKEY_RECORD", DEFAULT_HOTKEYS["hotkey_record"]))
    hotkey_mode_a: str = field(default_factory=lambda: os.getenv("VOCIX_HOTKEY_MODE_A", DEFAULT_HOTKEYS["hotkey_mode_a"]))
    hotkey_mode_b: str = field(default_factory=lambda: os.getenv("VOCIX_HOTKEY_MODE_B", DEFAULT_HOTKEYS["hotkey_mode_b"]))
    hotkey_mode_c: str = field(default_factory=lambda: os.getenv("VOCIX_HOTKEY_MODE_C", DEFAULT_HOTKEYS["hotkey_mode_c"]))
    hotkey_mode_d: str = field(default_factory=lambda: os.getenv("VOCIX_HOTKEY_MODE_D", DEFAULT_HOTKEYS["hotkey_mode_d"]))
    # Beim Laden ersetzte ungültige Hotkeys — die App meldet sie beim Start.
    replaced_hotkeys: list[ReplacedHotkey] = field(default_factory=list, init=False, repr=False, compare=False)

    # Modus: "clean", "business", "rage", "latex"
    default_mode: str = "clean"

    # Whisper Task: wenn True, übersetzt Whisper das Audio direkt ins Englische
    # (task="translate"). Persistenz via state.json, kein Env-Override.
    translate_to_english: bool = False

    # Anthropic
    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    anthropic_model: str = DEFAULT_ANTHROPIC_MODEL
    anthropic_timeout: float = 15.0  # Sekunden — bei Timeout Fallback auf Clean-Modus

    # Roher llm-Block aus state.json — wird in load() gefüllt.
    # Format siehe docs/superpowers/specs/2026-04-26-llm-provider-abstraction-design.md
    llm: dict = field(default_factory=dict)

    # RDP / Remote Desktop
    rdp_mode: bool = field(default_factory=lambda: os.getenv("VOCIX_RDP_MODE", "").lower() in ("1", "true", "yes"))
    # Eingestellte Wartezeiten in Sekunden. Verwendet werden die
    # effective_*-Properties, die im RDP-Modus einen Mindestwert garantieren.
    clipboard_delay: float = 0.05
    paste_delay: float = 0.1

    @property
    def effective_clipboard_delay(self) -> float:
        return RDP_CLIPBOARD_DELAY if self.rdp_mode and self.clipboard_delay < 0.15 else self.clipboard_delay

    @property
    def effective_paste_delay(self) -> float:
        return RDP_PASTE_DELAY if self.rdp_mode and self.paste_delay < 0.3 else self.paste_delay

    # Verlauf der letzten Diktate in %APPDATA%/VOCIX/history.json
    history_enabled: bool = True

    # Logging
    log_level: str = field(default_factory=lambda: os.getenv("VOCIX_LOG_LEVEL", "INFO").upper())
    log_file: str = field(default_factory=lambda: os.getenv(
        "VOCIX_LOG_FILE", str(DEFAULT_LOG_FILE)
    ))

    # UI
    overlay_display_seconds: float = 1.5

    def __post_init__(self):
        # PTT erfordert eine Einzeltaste — Kombinationen sind nicht zuverlässig
        # hold-to-record-fähig (siehe ADR 004). mode_a/b/c sind davon nicht
        # betroffen, die nutzen keyboard.add_hotkey statt Press/Release-Hooks.
        if "+" in self.hotkey_record:
            raise ValueError(
                f"VOCIX_HOTKEY_RECORD={self.hotkey_record!r} enthält '+' — "
                f"Push-to-Talk benötigt eine Einzeltaste (z.B. 'pause', "
                f"'scroll lock', 'f7'). Siehe .docs/DECISIONS.md ADR 004. "
                f"Default ist 'pause'."
            )

    def update_from(self, other: "Config", *, skip: tuple[str, ...] = ()) -> None:
        """Übernimmt alle Felder von `other` außer `skip` in-place in diese Instanz.

        Kritisch für Live-Settings: `_recorder`, `_injector`, `_overlay`, die
        Prozessoren und `_stt` halten je eine Referenz auf *diese* Config-
        Instanz aus dem Konstruktor. Würde `apply_settings` die Referenz
        ersetzen (`self._config = new`), sähen sie den neuen Stand nie. Durch
        In-place-Mutation der gemeinsamen Instanz greifen Änderungen an allen
        per-Call gelesenen Feldern sofort. `__post_init__` prüft den Hotkey erneut.
        """
        for fld in dataclass_fields(self):
            if fld.name in skip:
                continue
            setattr(self, fld.name, getattr(other, fld.name))
        self.__post_init__()

    @classmethod
    def load(cls, env_file: Path | str | None = None) -> "Config":
        """Lädt die .env-Datei und erzeugt Config aus der resultierenden Umgebung.

        Priorität: Prozess-Env schlägt .env-Werte (dotenv-Default `override=False`).
        Für `language` gilt zusätzlich: state.json > env > Windows-Sprache.
        Tests können stattdessen `Config(...)` direkt aufrufen und die Felder
        explizit setzen, ohne Dateisystem-Nebeneffekte.
        """
        path = Path(env_file) if env_file is not None else APP_DIR / ".env"
        if path.exists():
            load_dotenv(path)
        _encrypt_existing_keys()
        state = load_state()
        if _migrate(state):
            with update_state() as stored_state:
                _migrate(stored_state)
        # Hotkeys vor dem Konstruktor auflösen: ungültige Werte werden ersetzt,
        # statt in __post_init__ (PTT-Kombination) den Start abzubrechen.
        hotkeys, replaced = resolve_hotkeys(state)
        config = cls(**hotkeys)
        config.replaced_hotkeys = replaced
        stored = state.get("language")
        if stored in ("de", "en"):
            config.language = stored
        elif not os.getenv("VOCIX_LANGUAGE"):
            config.language = _language_without_choice()
            with update_state() as stored_state:
                stored_state["language"] = config.language
        if isinstance(state.get("translate_to_english"), bool):
            config.translate_to_english = state["translate_to_english"]
        stored_model = state.get("whisper_model")
        if isinstance(stored_model, str) and stored_model.strip():
            config.whisper_model = stored_model
        stored_accel = state.get("whisper_acceleration")
        if stored_accel in ("auto", "gpu", "cpu"):
            config.whisper_acceleration = stored_accel

        # Modus
        if state.get("default_mode") in ("clean", "business", "rage", "latex"):
            config.default_mode = state["default_mode"]

        # Logging / Pfade
        if isinstance(state.get("log_level"), str):
            config.log_level = state["log_level"].upper()
        for key, left_behind in (("log_file", _log_left_behind), ("whisper_model_dir", _models_left_behind)):
            v = state.get(key)
            if isinstance(v, str) and v.strip() and not left_behind(Path(v)):
                setattr(config, key, v)

        # UI
        v = state.get("overlay_display_seconds")
        if isinstance(v, (int, float)) and v > 0:
            config.overlay_display_seconds = float(v)

        # RDP / Audio
        if isinstance(state.get("rdp_mode"), bool):
            config.rdp_mode = state["rdp_mode"]
        for key in ("clipboard_delay", "paste_delay", "silence_threshold", "min_duration"):
            v = state.get(key)
            if isinstance(v, (int, float)) and v > 0:
                setattr(config, key, float(v))
        # Bis 1.5.2 überschrieben die RDP-Mindestwerte die Felder des Nutzers und
        # galten auch nach dem Ausschalten weiter.
        if (config.rdp_mode and config.clipboard_delay == RDP_CLIPBOARD_DELAY
                and config.paste_delay == RDP_PASTE_DELAY):
            config.clipboard_delay = cls.clipboard_delay
            config.paste_delay = cls.paste_delay
        if isinstance(state.get("history_enabled"), bool):
            config.history_enabled = state["history_enabled"]
        if isinstance(state.get("input_device"), str):
            config.input_device = state["input_device"]

        # Anthropic
        for key in ("anthropic_api_key", "anthropic_model"):
            v = state.get(key)
            if isinstance(v, str) and v.strip():
                setattr(config, key, v)
        v = state.get("anthropic_timeout")
        if isinstance(v, (int, float)) and v > 0:
            config.anthropic_timeout = float(v)

        # Whisper-Sprach-Override (leerer String = an `language` koppeln)
        if isinstance(state.get("whisper_language_override"), str):
            config.whisper_language_override = state["whisper_language_override"]

        # LLM-Provider-Block (rohes Dict; Resolution erfolgt lazy in llm_resolve)
        if isinstance(state.get("llm"), dict):
            config.llm = state["llm"]

        return config

    # ---- LLM-Provider-Resolution -------------------------------------------

    _LLM_SLOTS = ("anthropic", "openai", "ollama")

    def _llm_slot_dict(self, slot_id: str) -> dict:
        return (self.llm.get("providers") or {}).get(slot_id) or {}

    def _legacy_anthropic_present(self) -> bool:
        return bool(self.anthropic_api_key)

    def llm_resolve(self, slot_id: str) -> ProviderConfig:
        """Liefert ProviderConfig für einen Slot. Berücksichtigt:
        env-Overrides > state.json llm-Block > Legacy-Anthropic-Felder.
        """
        if slot_id not in self._LLM_SLOTS:
            raise ValueError(f"Unknown LLM slot: {slot_id!r}")

        slot = self._llm_slot_dict(slot_id)
        api_key = slot.get("api_key", "")
        base_url = slot.get("base_url", "")
        model = slot.get("model", "")
        timeout = _positive_number(slot.get("timeout"), 15.0 if slot_id != "ollama" else 30.0)

        # Legacy-Fallback nur für anthropic, nur wenn neues Schema leer
        if slot_id == "anthropic" and not api_key and self._legacy_anthropic_present():
            api_key = self.anthropic_api_key
            model = model or self.anthropic_model
            timeout = _positive_number(slot.get("timeout"), self.anthropic_timeout)

        # Env-Overrides (höchste Priorität)
        prefix = f"VOCIX_LLM_{slot_id.upper()}_"
        env_key = os.getenv(prefix + "API_KEY")
        if env_key is not None:
            api_key = env_key
        env_url = os.getenv(prefix + "BASE_URL")
        if env_url is not None:
            base_url = env_url
        env_model = os.getenv(prefix + "MODEL")
        if env_model is not None:
            model = env_model
        env_timeout = os.getenv(prefix + "TIMEOUT")
        if env_timeout is not None:
            timeout = _positive_number(env_timeout, timeout)

        # Umgebung und Dialog-Eingaben laufen nicht durch die State-Migration,
        # deshalb hier noch einmal. Ein fehlendes Modell heißt ebenfalls Default.
        if slot_id == "anthropic":
            model = model or self.anthropic_model
            if _is_retired_model(model):
                model = DEFAULT_ANTHROPIC_MODEL

        return ProviderConfig(
            kind=slot_id, api_key=api_key, base_url=base_url, model=model, timeout=timeout,
        )

    def llm_default_slot(self) -> str:
        """Default-Provider-Slot. Env > state.json > impliziter Legacy-Default."""
        env = os.getenv("VOCIX_LLM_DEFAULT")
        if env in self._LLM_SLOTS:
            return env
        configured = self.llm.get("default")
        if configured in self._LLM_SLOTS:
            return configured
        if self._legacy_anthropic_present():
            return "anthropic"
        # Fallback: anthropic — der Resolve liefert dann eine leere Config,
        # build_provider wirft ProviderError, LLMBackedProcessor fällt auf Clean.
        return "anthropic"

    def llm_mode_slot(self, mode: str) -> str:
        """Slot für business/rage/latex. Env > state.json > Default."""
        if mode not in ("business", "rage", "latex"):
            raise ValueError(f"Unknown LLM mode: {mode!r}")
        env = os.getenv(f"VOCIX_LLM_{mode.upper()}")
        if env in self._LLM_SLOTS:
            return env
        override = self.llm.get(mode)
        if override in self._LLM_SLOTS:
            return override
        return self.llm_default_slot()

    def llm_provider_for(self, mode: str) -> ProviderConfig:
        return self.llm_resolve(self.llm_mode_slot(mode))

    def llm_validated(self, slot_id: str) -> bool:
        """Ob ein Slot benutzbar konfiguriert ist (für UI-Gating).
        - anthropic/openai: explizites validated-Flag oder Legacy-Flag.
        - ollama: base_url + model gesetzt reicht.
        """
        cfg = self.llm_resolve(slot_id)
        if slot_id == "ollama":
            return bool(cfg.base_url and cfg.model)
        if not cfg.api_key:
            return False
        slot = self._llm_slot_dict(slot_id)
        if slot.get("validated") is True:
            return True
        # Legacy: alter anthropic_key_validated-Flag in state.json
        if slot_id == "anthropic":
            return bool(load_state().get("anthropic_key_validated"))
        return False
