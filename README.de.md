**🌐 [English](README.md) · [Deutsch](README.de.md)**

<p align="center">
  <a href="https://vocix.de/">
    <img src="https://img.shields.io/badge/%F0%9F%8C%90_Landing_Page-vocix.de-1a3d8f?style=for-the-badge" alt="VOCIX Landing Page">
  </a>
</p>

# VOCIX — Voice Capture & Intelligent eXpression

![Release](https://img.shields.io/github/v/release/RTF22/VOCIX)
![Downloads](https://img.shields.io/github/downloads/RTF22/VOCIX/total)
![License](https://img.shields.io/github/license/RTF22/VOCIX)
![Platform](https://img.shields.io/badge/platform-Windows-blue)

Lokale Sprachdiktion-App für Windows 11 mit globalem Hotkey. Sprache aufnehmen, transkribieren, intelligent transformieren und systemweit an der Cursorposition einfügen — in jeder Anwendung (Browser, Word, Outlook, IDEs, etc.).

<p align="center">
  <img src="docs/assets/demo/vocix-demo-de.gif" alt="Animierte Illustration: Pause halten, sprechen, und VOCIX fügt den umformulierten Text an der Cursorposition ein" width="800">
</p>

## Features

- **Push-to-Talk** per globalem Hotkey (Standard: `Pause`)
- **Vier Modi:**
  - **A — Clean:** Saubere Transkription, entfernt Füllwörter (äh, ähm, hm, ...), leichte Korrektur
  - **B — Business:** Wandelt Sprache in professionelle Geschäftssprache um (LLM-gestützt)
  - **C — Rage:** Deeskaliert aggressive Sprache in höfliche Formulierungen (LLM-gestützt)
  - **L — LaTeX:** Schreibt gesprochene Mathematik als LaTeX (`$...$` / `$$...$$`) und lässt den übrigen Text unverändert (LLM-gestützt)
- **Multi-Provider-LLM für Business, Rage und LaTeX** — Backend frei wählbar im Einstellungsdialog: Anthropic Claude, jede OpenAI-kompatible API (OpenAI, Groq, OpenRouter, LM Studio, llama.cpp-Server, vLLM via `base_url`) oder lokale Ollama-Modelle. Per-Mode-Override (z. B. Business über Cloud-Claude, Rage über lokales Llama). Fällt ein Provider aus, fügt VOCIX stattdessen das Clean-Ergebnis ein (LaTeX: die reine Transkription) und meldet das in Orange.
- **Einstellungsdialog** im Tray-Menü — vier Tabs (Basics / Erweitert / Expert / KI-Provider) mit Test-Buttons, Hotkey-Capture und Validierung pro Modus. Änderungen folgen einem strikten Entwurfsmodell: nichts wird wirksam, bevor du **Speichern** drückst, **Abbrechen** verwirft alles. Fast jede Einstellung greift sofort; nur Log-Level / Log-Datei erfordern einen Neustart (es wird nachgefragt, und VOCIX startet sich bei Bestätigung selbst neu)
- **System Tray** mit farbcodiertem Mikrofon-Icon und Moduswechsel
- **Status-Overlay** mit Live-VU-Meter während der Aufnahme — sofortiges visuelles Feedback, dass das Mikrofon Pegel sieht
- **Verlauf der letzten 20 Diktate** — öffnet sich über das Tray-Menü als Textdatei, aus der du einen Text kopieren kannst, der im falschen Fenster gelandet ist. Dort lässt sich der Verlauf auch löschen, in den Einstellungen ausschalten
- **Nutzungsstatistik** — Wörter pro Tag/Woche/Gesamt, geschätzte gesparte Tippzeit (200 Anschläge/Min), Verteilung über die Modi
- **Snippet-Expansion** — eigene Kürzel (`/sig`, `/adr`, …) im Diktat werden vor dem Einfügen durch Volltext ersetzt; Whisper-Transkripte wie „Schrägstrich Sig" werden automatisch normalisiert
- **Auto-Update aus dem Tray** — neue Releases werden im Hintergrund erkannt; ein Klick lädt das Win-x64-ZIP, prüft den SHA256 und tauscht die Dateien automatisch aus. Scheitert das oder startet die neue Version nicht, läuft die bisherige weiter
- **Lokale Verarbeitung** — Speech-to-Text läuft vollständig offline (faster-whisper)
- **Konfigurierbares Whisper-Modell** — `tiny` / `base` / `small` (Standard) / `medium` / `large-v3` / `large-v3-turbo` zur Laufzeit über das Tray-Menü umschaltbar (größer = genauer, langsamer)
- **Optionale NVIDIA-GPU-Beschleunigung** — erkennt CUDA automatisch, fällt sonst auf CPU zurück; im Tray-Menü umschaltbar (`Auto` / `GPU` / `CPU`). Braucht cuBLAS aus dem CUDA-Toolkit 12 oder, in der Source-Installation, aus `requirements-gpu.txt`
- **Mehrsprachige Oberfläche** (Deutsch / Englisch) — zur Laufzeit über das Tray-Menü umschaltbar, steuert auch die LLM-Prompts. Die Spracherkennung richtet sich danach, solange du in den Einstellungen keine eigene Eingabesprache wählst (12 zur Auswahl)
- **Optionale Offline-Übersetzung ins Englische** — Tray-Toggle: Deutsch oder eine der anderen in den Einstellungen wählbaren Whisper-Sprachen sprechen, und VOCIX fügt englischen Text an der Cursorposition ein. Läuft offline, kein API-Key nötig. Das Modell `large-v3-turbo` kann nicht übersetzen
- **Konfigurierbare Hotkeys** im Einstellungsdialog oder via `.env`
- **Mikrofonauswahl** — dem Windows-Standard folgen oder in den Einstellungen ein Gerät wählen. Später angesteckte Headsets funktionieren ohne Neustart
- **RDP-Modus** für Remote-Desktop-Sessions
- **Logfile** mit konfigurierbarem Log-Level
- **Installer oder portables ZIP** — keine Adminrechte, kein Python nötig

## Voraussetzungen

- Windows 10/11
- Mikrofon
- Optional für Business, Rage und LaTeX: einer von
  - [Anthropic API-Key](https://console.anthropic.com/), oder
  - OpenAI-kompatibler Endpoint (OpenAI, Groq, OpenRouter, LM Studio, llama.cpp-Server, vLLM …), oder
  - lokales [Ollama](https://ollama.com/) — kein API-Key nötig

## Installation

### Option A: Installer (empfohlen)

1. **[VOCIX-Setup.exe herunterladen](https://github.com/RTF22/VOCIX/releases/latest/download/VOCIX-Setup.exe)** (Windows 10/11, 64 Bit, keine Adminrechte nötig)
2. Datei öffnen. Zeigt Windows „Der Computer wurde durch Windows geschützt“, auf **Weitere Informationen → Trotzdem ausführen** klicken. Die Warnung erscheint, weil VOCIX noch keine digitale Signatur hat
3. Dem Installer folgen und VOCIX starten

Beim ersten Start lädt VOCIX einmalig das Sprachmodell (rund 500 MB).

### Option B: winget

```powershell
winget install RTF22.VOCIX
```

### Option C: Scoop

```powershell
scoop bucket add vocix https://github.com/RTF22/scoop-vocix
scoop install vocix
```

### Option D: Portables ZIP

1. `VOCIX-v…-win-x64.zip` aus dem [neuesten Release](https://github.com/RTF22/VOCIX/releases/latest) herunterladen
2. Ordner an beliebigen Ort entpacken
3. Optional: `.env.example` zu `.env` umbenennen und API-Key eintragen
4. `VOCIX.exe` starten

Das Whisper-Modell (~500 MB) wird beim ersten Start automatisch in den `models/`-Unterordner heruntergeladen.

### Option E: Aus Quellcode

```bash
git clone https://github.com/RTF22/VOCIX.git
cd VOCIX
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python -m vocix.main
```

### GPU-Beschleunigung (optional, nur NVIDIA)

```bash
pip install -r requirements-gpu.txt
```

Installiert cuBLAS (rund 740 MB). Mit der Einstellung `Auto` nutzt VOCIX die GPU
danach von selbst. Ist das CUDA-Toolkit 12 schon installiert, brauchst du das Paket
nicht. Das gepackte Win-x64-ZIP enthält cuBLAS **nicht** und nutzt die GPU nur mit
installiertem CUDA-Toolkit 12.

### .exe selbst bauen

Nutze dafür die virtuelle Umgebung aus Option E, sonst packt PyInstaller fremde Pakete von deinem System mit ein. `requirements-lock.txt` nennt die Versionen, mit denen die Releases getestet und gebaut werden (Python 3.12).

```bash
pip install -r requirements.txt pyinstaller -c requirements-lock.txt
build_exe.bat
```

Ergebnis liegt in `dist\VOCIX\` — der gesamte Ordner ist portabel.

### Tests ausführen

```bash
pip install -r requirements.txt -r requirements-dev.txt -c requirements-lock.txt
python -m pytest tests -q
```

## Konfiguration

Empfohlener Weg: **Einstellungsdialog** (Tray-Icon → Einstellungen…). Der Tab `KI-Provider` hat drei Slots — Anthropic, OpenAI-kompatibel und Ollama — jeweils mit eigenem Test-Button. Default wählen und optional pro Modus (Business / Rage / LaTeX) überschreiben. Nichts wird geschrieben, bevor du **Speichern** drückst — **Abbrechen** verwirft jede Änderung, auch Provider-Test-Ergebnisse.

Für Headless-Setups stehen alle Werte zusätzlich in der `.env` zur Verfügung:

```ini
# --- LLM-Provider (Business, Rage, LaTeX) --------------------------------
# Default-Provider: anthropic | openai | ollama
VOCIX_LLM_DEFAULT=anthropic
# Optionaler Override pro Modus
# VOCIX_LLM_BUSINESS=ollama
# VOCIX_LLM_RAGE=ollama
# VOCIX_LLM_LATEX=ollama

# Anthropic Claude
VOCIX_LLM_ANTHROPIC_API_KEY=sk-ant-dein-key-hier
VOCIX_LLM_ANTHROPIC_MODEL=claude-sonnet-5-6
VOCIX_LLM_ANTHROPIC_TIMEOUT=15

# OpenAI-kompatibel (OpenAI, Groq, OpenRouter, LM Studio, llama.cpp, vLLM …)
VOCIX_LLM_OPENAI_API_KEY=
VOCIX_LLM_OPENAI_BASE_URL=https://api.openai.com/v1
VOCIX_LLM_OPENAI_MODEL=gpt-4o-mini
VOCIX_LLM_OPENAI_TIMEOUT=15

# Ollama (lokal, kein API-Key)
VOCIX_LLM_OLLAMA_BASE_URL=http://localhost:11434
VOCIX_LLM_OLLAMA_MODEL=llama3.1
VOCIX_LLM_OLLAMA_TIMEOUT=30

# --- App ------------------------------------------------------------------
# Sprache — steuert UI, LLM-Prompts und, falls nicht eigens gesetzt, Whisper-STT (de, en)
# Tray-Auswahl (in state.json) überschreibt diesen Wert.
VOCIX_LANGUAGE=de

# Whisper-Modell — tiny | base | small (Standard) | medium | large-v3 | large-v3-turbo
# Tray-Auswahl (state.json) überschreibt diesen Wert.
VOCIX_WHISPER_MODEL=small

# Beschleunigung — auto (GPU wenn verfügbar) | gpu (CUDA erzwingen) | cpu (CPU erzwingen)
# Die GPU braucht cuBLAS: CUDA-Toolkit 12 oder (Source-Install) requirements-gpu.txt.
VOCIX_WHISPER_ACCELERATION=auto

# Hotkeys — Push-to-Talk benötigt eine Einzeltaste, Moduswechsel dürfen Kombos sein
VOCIX_HOTKEY_RECORD=pause
VOCIX_HOTKEY_MODE_A=ctrl+shift+1
VOCIX_HOTKEY_MODE_B=ctrl+shift+2
VOCIX_HOTKEY_MODE_C=ctrl+shift+3
VOCIX_HOTKEY_MODE_D=ctrl+shift+l

# Logging (DEBUG, INFO, WARNING, ERROR)
VOCIX_LOG_LEVEL=INFO
VOCIX_LOG_FILE=vocix.log

# RDP-Modus (längere Clipboard-Delays) — nur für Remote-Desktop-Sitzungen
# VOCIX_RDP_MODE=true
```

**`VOCIX_LLM_*`-Variablen haben Vorrang vor dem Einstellungsdialog.** Setze nur die, die du fest vorgeben willst: Ein Key oder Modell aus dem Dialog wirkt nicht, solange die passende Variable gesetzt ist.

Ohne konfigurierten Provider fallen Business und Rage auf Clean zurück, LaTeX fügt die reine Transkription ein. Ein vorhandener `ANTHROPIC_API_KEY` in der `.env` und von VOCIX 1.3.x gespeicherte Anthropic-Einstellungen funktionieren weiter — einmal im Einstellungsdialog speichern migriert sie.

**Env-Priorität:** Variablen, die bereits in der Prozess-Umgebung gesetzt sind, werden von der `.env` nicht überschrieben (Standard-Verhalten von `python-dotenv`). Wer einen Wert temporär überschreiben möchte, exportiert ihn vor dem Start der App.

## Bedienung

| Tastenkombination | Aktion |
|---|---|
| `Pause` (halten) | Push-to-Talk — sprechen, loslassen zum Verarbeiten |
| `Ctrl+Shift+1` | Modus A: Clean Transcription |
| `Ctrl+Shift+2` | Modus B: Business Mode |
| `Ctrl+Shift+3` | Modus C: Rage Mode |
| `Ctrl+Shift+L` | Modus L: LaTeX Mode |

**Ablauf:**
1. Cursor in das Zielfeld setzen (z.B. E-Mail, Chat, Texteditor)
2. `Pause` gedrückt halten und sprechen
3. Loslassen — der Text wird transkribiert, transformiert und automatisch eingefügt

**Tray-Menü:** Rechtsklick auf das Tray-Icon → Moduswechsel, **Sprache / Language** (Deutsch / English — schaltet UI und LLM-Prompts, außerdem die Spracherkennung, solange keine eigene Eingabesprache gewählt ist), **Ins Englische übersetzen**, **Whisper-Modell** (`tiny` … `large-v3-turbo` zur Laufzeit), **Beschleunigung** (Auto / GPU / CPU — GPU ist ausgegraut, wenn kein CUDA erkannt wird), **Verlauf**, **Statistik…**, **Snippets bearbeiten…**, **Nach Updates suchen…**, **Einstellungen…**, **Info** (Version + Repo-Link), **Beenden**

> Hinweis: Im Tray gewählte Werte für Sprache, Übersetzung, Whisper-Modell und Beschleunigung werden in `state.json` gespeichert und überschreiben die entsprechenden `.env`-Werte beim nächsten Start. Ein Moduswechsel gilt nur bis zum Beenden — den Startmodus legst du im Einstellungsdialog fest.

## Fehlerbehebung

| Problem | Lösung |
|---|---|
| SmartScreen: „Der Computer wurde durch Windows geschützt“ beim Öffnen von `VOCIX-Setup.exe` oder `VOCIX.exe` | Auf **Weitere Informationen → Trotzdem ausführen** klicken. VOCIX hat noch keine digitale Signatur. VOCIX ist Open Source, du kannst die .exe also auch selbst bauen (siehe oben). |
| Kein Tray-Icon sichtbar | Versteckte Symbole in der Taskleiste prüfen (Pfeil nach oben) |
| „VOCIX kann nicht starten" | Die Meldung nennt die Ursache: keine Internetverbindung für den ersten Modell-Download, ein nicht nutzbarer Modellordner oder eine CPU ohne AVX (älter als ~2012), auf der VOCIX nicht läuft. |
| „Modell … nicht verfügbar — nutze …" beim Start | Das gewählte Whisper-Modell ließ sich nicht laden, deshalb nutzt VOCIX ein anderes, das schon auf dem Rechner liegt. Deine Wahl bleibt gespeichert und wird beim nächsten Start wieder versucht. |
| Hotkey reagiert nicht | App als Administrator starten |
| Laptop ohne `Pause`-Taste | Im Einstellungsdialog eine andere Taste wählen oder `VOCIX_HOTKEY_RECORD=scroll lock` (oder `f7`) in `.env` setzen |
| „Mikrofon nicht verfügbar" | Mikrofon in Windows-Einstellungen prüfen, Zugriff erlauben oder unter Einstellungen → Erweitert ein anderes Mikrofon wählen |
| Aufnahme endet von selbst | Eine Aufnahme endet spätestens nach 10 Minuten. Das bis dahin Gesprochene wird eingefügt. |
| Business / Rage liefern nur das Clean-Ergebnis | Einstellungen → KI-Provider öffnen, mindestens einen Slot konfigurieren und „Test" drücken |
| Whisper-Download schlägt fehl | Internetverbindung prüfen, Proxy/Firewall ggf. konfigurieren |
| Text enthält falsche Zeichen | Sicherstellen, dass die Zielanwendung Ctrl+V / Einfügen unterstützt |
| RDP: Text wird nicht eingefügt | `VOCIX_RDP_MODE=true` in `.env` setzen |

## Projektstruktur

```
vocix/
├── main.py              # Entry Point, Orchestrierung
├── config.py            # Einstellungen (.env, Pfade, Hotkeys)
├── dpapi.py             # Verschlüsselung der API-Keys mit Windows DPAPI
├── safe_json.py         # Sicheres Schreiben und Sicherungskopien (Einstellungen, Verlauf, Statistik)
├── hotkeys.py           # Prüfung und Standardwerte der Hotkeys
├── i18n.py              # Übersetzungen
├── locales/             # JSON-Sprachdateien (de.json, en.json)
├── history.py           # Letzte 20 Diktate
├── stats.py             # Nutzungsstatistik
├── snippets.py          # Snippet-Expansion
├── updater.py           # Update-Prüfung und In-App-Update
├── wakeword.py          # Optionales Wake-Word (benötigt openwakeword)
├── single_instance.py   # Verhindert eine zweite laufende Instanz
├── audio/
│   ├── devices.py       # Mikrofonliste, Auswahl und Gerätewechsel
│   └── recorder.py      # Mikrofon-Aufnahme (sounddevice)
├── stt/
│   ├── base.py          # Abstrakte STT-Schnittstelle
│   └── whisper_stt.py   # faster-whisper Implementierung
├── processing/
│   ├── base.py          # Abstrakte Prozessor-Schnittstelle
│   ├── clean.py         # Modus A: Füllwörter + Korrektur (lokal)
│   ├── llm_backed.py    # Gemeinsamer LLM-gestützter Prozessor (Business, Rage, LaTeX)
│   ├── business.py      # Modus B: Geschäftssprache
│   ├── rage.py          # Modus C: Deeskalation
│   ├── latex.py         # Modus L: gesprochene Mathematik als LaTeX
│   ├── passthrough.py   # Reine Transkription (LaTeX-Fallback)
│   └── providers/       # Anthropic / OpenAI-kompatibel / Ollama Backends
├── output/injector.py   # Clipboard-basierte Texteinfügung
├── output/clipboard.py  # Zwischenablage mit allen Formaten sichern und wiederherstellen
├── output/window.py     # Prüft das Zielfenster
└── ui/
    ├── tray.py          # System Tray mit Mikrofon-Icon
    ├── overlay.py       # Status-Overlay (tkinter)
    └── settings.py      # Einstellungsdialog (Basics / Erweitert / Expert / KI-Provider)
```

## Lizenz

[MIT License](LICENSE) — frei nutzbar, auch kommerziell. Keine Gewährleistung.

VOCIX bündelt in der portablen Distribution Python-Bibliotheken von Drittanbietern.
Die erforderlichen Copyright- und Lizenzhinweise (MIT / BSD / HPND / LGPL-3.0) stehen
in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
