"""Zentrale Prüfung der Hotkeys für Config, App und Einstellungsdialog.

Geprüft wird mit denselben Parsern, die `keyboard` beim Binden in
`VocixApp._register_hotkeys` selbst aufruft — „gültig" heißt damit „bindbar":
Push-to-Talk über `key_to_scan_codes` (on_press_key/on_release_key),
Moduswechsel über `parse_hotkey_combinations` (add_hotkey). Beide lesen nur
Namenstabellen und installieren keinen Hook.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import keyboard

PTT_FIELD = "hotkey_record"
DEFAULT_HOTKEYS = {
    PTT_FIELD: "pause",
    "hotkey_mode_a": "ctrl+shift+1",
    "hotkey_mode_b": "ctrl+shift+2",
    "hotkey_mode_c": "ctrl+shift+3",
    "hotkey_mode_d": "ctrl+shift+l",
}
HOTKEY_FIELDS = tuple(DEFAULT_HOTKEYS)

# Ausweichwerte, falls der Standard eines ungültigen Hotkeys schon anderweitig
# belegt ist. Je Liste mehr Einträge, als andere Hotkeys belegen können.
_PTT_ALTERNATIVES = ("scroll lock", "f7", "f8", "f9")
_MODE_ALTERNATIVES = ("ctrl+shift+1", "ctrl+shift+2", "ctrl+shift+3",
                      "ctrl+alt+1", "ctrl+alt+2", "ctrl+alt+3")


class HotkeyBindError(ValueError):
    """Neue Hotkeys ließen sich nicht binden — die bisherigen gelten weiter."""


@dataclass(frozen=True)
class ReplacedHotkey:
    """Ungültiger Hotkey aus state.json/Umgebung und sein Ersatz."""
    field: str
    value: object
    replacement: str
    source: str  # "state.json" oder Name der Umgebungsvariable

    @property
    def from_state(self) -> bool:
        return self.source == "state.json"


def check_hotkey(value, *, allow_combos: bool) -> str | None:
    """Prüft einen Hotkey. None = gültig, sonst der Übersetzungs-Key der
    Fehlermeldung (Platzhalter `value`)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return "settings.error.hotkey_empty"
    if not isinstance(value, str):
        return "settings.error.hotkey_unknown"
    if not allow_combos and "+" in value:
        return "settings.error.ptt_combo_not_allowed"
    # Mehrstufige Hotkeys („ctrl+k, ctrl+c") bewusst nicht: Bricht man die Folge
    # ab, sendet `keyboard` die schon gedrückten Tasten erneut — VOCIX bindet
    # ohne suppress, sie kämen also doppelt in der aktiven Anwendung an.
    if "," in value and value != ",":
        return "settings.error.hotkey_sequence"
    try:
        if allow_combos:
            bindable = all(keyboard.parse_hotkey_combinations(value))
        else:
            bindable = bool(keyboard.key_to_scan_codes(value))
    except ValueError:
        bindable = False
    return None if bindable else "settings.error.hotkey_unknown"


def hotkey_id(value: str) -> frozenset[int]:
    """Vergleichsform eines gültigen Hotkeys, unabhängig von Reihenfolge und
    Schreibweise („Shift+Ctrl+1" == „ctrl+shift+1").

    Zählt je Taste nur den ersten Scancode: „1" steht auch für die Ziffernblock-1,
    die sich ihren Scancode mit „end" teilt — das sind trotzdem zwei Hotkeys."""
    [step] = keyboard.parse_hotkey(value)
    return frozenset(codes[0] for codes in step)


def resolve_hotkeys(state: dict) -> tuple[dict[str, str], list[ReplacedHotkey]]:
    """Ermittelt alle Hotkeys (state.json > Umgebung > Standard).

    Ein ungültiger Wert wird durch den nächsten gültigen der Kette ersetzt, der
    noch nicht belegt ist. Liefert die Hotkeys und die Liste der Ersetzungen."""
    resolved: dict[str, str] = {}
    invalid = []
    for name in HOTKEY_FIELDS:
        env_name = f"VOCIX_{name.upper()}"
        allow_combos = name != PTT_FIELD
        configured = [
            (source, value.strip() if isinstance(value, str) else value)
            for source, value in (("state.json", state.get(name)), (env_name, os.getenv(env_name)))
            if value is not None
        ]
        if not configured:
            resolved[name] = DEFAULT_HOTKEYS[name]
            continue
        source, value = configured[0]
        if check_hotkey(value, allow_combos=allow_combos) is None:
            resolved[name] = value
            continue
        candidates = [v for _, v in configured[1:] if check_hotkey(v, allow_combos=allow_combos) is None]
        candidates.append(DEFAULT_HOTKEYS[name])
        candidates.extend(_MODE_ALTERNATIVES if allow_combos else _PTT_ALTERNATIVES)
        invalid.append((name, source, value, candidates))

    # Erst jetzt ersetzen: So hat jeder gültig konfigurierte Hotkey Vorrang.
    replaced = []
    for name, source, value, candidates in invalid:
        taken = {hotkey_id(v) for v in resolved.values()}
        resolved[name] = next(c for c in candidates if hotkey_id(c) not in taken)
        replaced.append(ReplacedHotkey(name, value, resolved[name], source))
    return resolved, replaced
