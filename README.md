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

Local voice dictation app for Windows 11 with a global hotkey. Capture speech, transcribe it, transform it intelligently, and insert it system-wide at the cursor position — in any application (browser, Word, Outlook, IDEs, etc.).

<p align="center">
  <img src="docs/assets/demo/vocix-demo-en.gif" alt="Animated illustration: hold Pause, speak, and VOCIX inserts the rewritten text at the cursor" width="800">
</p>

## Features

- **Push-to-Talk** via global hotkey (default: `Pause`)
- **Four modes:**
  - **A — Clean:** Clean transcription; strips filler words (um, uh, erm, ...) with light corrections
  - **B — Business:** Rewrites speech into professional business language (LLM-powered)
  - **C — Rage:** De-escalates aggressive language into polite phrasing (LLM-powered)
  - **L — LaTeX:** Writes spoken maths as LaTeX (`$...$` / `$$...$$`) and leaves the rest of the text alone (LLM-powered)
- **Multi-provider LLM for Business, Rage and LaTeX** — pick your backend in the settings dialog: Anthropic Claude, any OpenAI-compatible API (OpenAI, Groq, OpenRouter, LM Studio, llama.cpp-server, vLLM via `base_url`) or local Ollama models. Per-mode override (e.g. Business on cloud Claude, Rage on local Llama). If a provider fails, VOCIX inserts the Clean result instead (LaTeX: the plain transcription) and says so in an orange message.
- **Settings dialog** in the tray menu — four tabs (Basics / Advanced / Expert / AI Provider) with Test buttons, hotkey capture and per-mode validation. Changes follow a strict draft model: nothing takes effect until you press **Save**, **Cancel** discards everything. Almost every setting applies live; only log level / log file require a restart (you're prompted, and VOCIX restarts itself on confirmation)
- **System tray** with a colour-coded microphone icon and mode switching
- **Status overlay** with a live VU meter while recording — instant visual feedback that the mic is picking up signal
- **History of the last 20 dictations** — the tray menu opens them as a text file, so you can copy a text that ended up in the wrong window. You can clear the history there and turn it off in the settings
- **Usage statistics** — words per day/week/total, estimated typing time saved (200 keystrokes/min), distribution across modes
- **Snippet expansion** — your own shortcuts (`/sig`, `/adr`, …) inside the dictation are replaced with full text before insertion; Whisper transcripts like "slash sig" are normalised automatically
- **Auto-update from the tray** — new releases are detected in the background; one click downloads the Win-x64 ZIP, verifies the SHA256 and swaps the files automatically. If that fails or the new version does not start, the previous one keeps running
- **Local processing** — speech-to-text runs fully offline (faster-whisper)
- **Configurable Whisper model** — switch between `tiny` / `base` / `small` (default) / `medium` / `large-v3` / `large-v3-turbo` at runtime via the tray menu (larger = more accurate, slower)
- **Optional NVIDIA GPU acceleration** — auto-detects CUDA when available, falls back to CPU; switchable in the tray menu (`Auto` / `GPU` / `CPU`). Needs cuBLAS from the CUDA Toolkit 12 or, for source installs, from `requirements-gpu.txt`
- **Multilingual UI** (German / English) — switchable at runtime via the tray menu, also drives the LLM prompts. Speech recognition follows it unless you pick a separate input language in the settings (12 to choose from)
- **Optional offline translation to English** — toggle in the tray menu: speak German, or one of the other Whisper languages you can pick in the settings, and VOCIX inserts English text at the cursor. Runs offline, no API key needed. The `large-v3-turbo` model cannot translate
- **Configurable hotkeys** in the settings dialog or via `.env`
- **Microphone selection** — follow the Windows default or pick a device in the settings. Headsets plugged in later work without a restart
- **RDP mode** for Remote Desktop sessions
- **Log file** with configurable log level
- **Installer or portable ZIP** — no admin rights, no Python installation required

## Requirements

- Windows 10/11
- Microphone
- Optional for Business, Rage and LaTeX: any one of
  - [Anthropic API key](https://console.anthropic.com/), or
  - an OpenAI-compatible endpoint (OpenAI, Groq, OpenRouter, LM Studio, llama.cpp-server, vLLM …), or
  - a local [Ollama](https://ollama.com/) install — no API key needed

## Installation

### Option A: Installer (recommended)

1. **[Download VOCIX-Setup.exe](https://github.com/RTF22/VOCIX/releases/latest/download/VOCIX-Setup.exe)** (Windows 10/11, 64-bit, no admin rights needed)
2. Open the file. If Windows shows "Windows protected your PC", click **More info → Run anyway**. The warning appears because VOCIX isn't digitally signed yet
3. Follow the installer and start VOCIX

On first start, VOCIX downloads the speech model once (about 500 MB).

### Option B: winget

```powershell
winget install RTF22.VOCIX
```

### Option C: Scoop

```powershell
scoop bucket add vocix https://github.com/RTF22/scoop-vocix
scoop install vocix
```

### Option D: Portable ZIP

1. Download `VOCIX-v…-win-x64.zip` from the [latest release](https://github.com/RTF22/VOCIX/releases/latest)
2. Extract the folder anywhere
3. Optional: rename `.env.example` to `.env` and fill in your API key
4. Launch `VOCIX.exe`

The Whisper model (~500 MB) is downloaded automatically into the `models/` subfolder on first start.

### Option E: From source

```bash
git clone https://github.com/RTF22/VOCIX.git
cd VOCIX
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python -m vocix.main
```

### GPU acceleration (optional, NVIDIA only)

```bash
pip install -r requirements-gpu.txt
```

Installs cuBLAS (about 740 MB). With the `Auto` setting, VOCIX then uses the GPU
by itself. If the CUDA Toolkit 12 is already installed, you don't need the package.
The packaged Win-x64 ZIP does **not** include cuBLAS and only uses the GPU if the
CUDA Toolkit 12 is installed.

### Build the .exe yourself

Use the virtual environment from option E, otherwise PyInstaller bundles unrelated packages from your system. `requirements-lock.txt` pins the versions the releases are tested and built with (Python 3.12).

```bash
pip install -r requirements.txt pyinstaller -c requirements-lock.txt
build_exe.bat
```

The result lives in `dist\VOCIX\` — the whole folder is portable.

### Run the tests

```bash
pip install -r requirements.txt -r requirements-dev.txt -c requirements-lock.txt
python -m pytest tests -q
```

## Configuration

The recommended way to configure VOCIX is the **Settings dialog** (tray icon → Settings). The `AI Provider` tab carries three slots — Anthropic, OpenAI-compatible and Ollama — each with its own Test button. Pick a default and optionally override per mode (Business / Rage / LaTeX). Nothing is written until you press **Save** — **Cancel** discards every change, including provider Test results.

For headless setups everything is also available via `.env`:

```ini
# --- LLM providers (Business, Rage, LaTeX) ---------------------------------
# Default provider: anthropic | openai | ollama
VOCIX_LLM_DEFAULT=anthropic
# Optional override per mode
# VOCIX_LLM_BUSINESS=ollama
# VOCIX_LLM_RAGE=ollama
# VOCIX_LLM_LATEX=ollama

# Anthropic Claude
VOCIX_LLM_ANTHROPIC_API_KEY=sk-ant-your-key-here
VOCIX_LLM_ANTHROPIC_MODEL=claude-sonnet-5-6
VOCIX_LLM_ANTHROPIC_TIMEOUT=15

# OpenAI-compatible (OpenAI, Groq, OpenRouter, LM Studio, llama.cpp, vLLM …)
VOCIX_LLM_OPENAI_API_KEY=
VOCIX_LLM_OPENAI_BASE_URL=https://api.openai.com/v1
VOCIX_LLM_OPENAI_MODEL=gpt-4o-mini
VOCIX_LLM_OPENAI_TIMEOUT=15

# Ollama (local, no API key)
VOCIX_LLM_OLLAMA_BASE_URL=http://localhost:11434
VOCIX_LLM_OLLAMA_MODEL=llama3.1
VOCIX_LLM_OLLAMA_TIMEOUT=30

# --- App ------------------------------------------------------------------
# Language — controls UI, LLM prompts and, unless set separately, Whisper STT (de, en)
# The tray selection (stored in state.json) overrides this value.
VOCIX_LANGUAGE=en

# Whisper model — tiny | base | small (default) | medium | large-v3 | large-v3-turbo
# Tray selection (state.json) overrides this value.
VOCIX_WHISPER_MODEL=small

# Acceleration — auto (GPU if available) | gpu (force CUDA) | cpu (force CPU)
# The GPU needs cuBLAS: CUDA Toolkit 12 or (source install) requirements-gpu.txt.
VOCIX_WHISPER_ACCELERATION=auto

# Hotkeys — push-to-talk requires a single key, mode switchers may be combos
VOCIX_HOTKEY_RECORD=pause
VOCIX_HOTKEY_MODE_A=ctrl+shift+1
VOCIX_HOTKEY_MODE_B=ctrl+shift+2
VOCIX_HOTKEY_MODE_C=ctrl+shift+3
VOCIX_HOTKEY_MODE_D=ctrl+shift+l

# Logging (DEBUG, INFO, WARNING, ERROR)
VOCIX_LOG_LEVEL=INFO
VOCIX_LOG_FILE=vocix.log

# RDP mode (longer clipboard delays) — only for Remote Desktop sessions
# VOCIX_RDP_MODE=true
```

**`VOCIX_LLM_*` variables take precedence over the settings dialog.** Only set the ones you want to pin — a key or model entered in the dialog has no effect while the matching variable is set.

Without any configured provider, Business and Rage fall back to Clean, LaTeX inserts the plain transcription. An existing `ANTHROPIC_API_KEY` in `.env` and Anthropic settings saved by VOCIX 1.3.x keep working — saving once in the settings dialog migrates them.

**Env precedence:** variables already present in the process environment are not overridden by the `.env` file (default behaviour of `python-dotenv`). To temporarily override a value, export it before launching the app.

## Usage

| Shortcut | Action |
|---|---|
| `Pause` (hold) | Push-to-talk — speak, release to process |
| `Ctrl+Shift+1` | Mode A: Clean transcription |
| `Ctrl+Shift+2` | Mode B: Business mode |
| `Ctrl+Shift+3` | Mode C: Rage mode |
| `Ctrl+Shift+L` | Mode L: LaTeX mode |

**Workflow:**
1. Place the cursor in the target field (e-mail, chat, text editor, …)
2. Hold `Pause` and speak
3. Release — the text is transcribed, transformed and automatically inserted

**Tray menu:** right-click the tray icon → mode switch, **Language / Sprache** (English / Deutsch — switches UI and LLM prompts, and speech recognition as long as no separate input language is set), **Translate to English**, **Whisper model** (`tiny` … `large-v3-turbo` at runtime), **Acceleration** (Auto / GPU / CPU — GPU greyed out when no CUDA detected), **History**, **Statistics…**, **Edit snippets…**, **Check for updates…**, **Settings…**, **About** (version + repo link), **Quit**

> Note: language, translation, Whisper model and acceleration chosen in the tray menu are stored in `state.json` and override the corresponding `.env` values on next launch. A mode switch only lasts until you quit — set the start mode in the settings dialog.

## Troubleshooting

| Problem | Solution |
|---|---|
| SmartScreen: "Windows protected your PC" when opening `VOCIX-Setup.exe` or `VOCIX.exe` | Click **More info → Run anyway**. VOCIX is not digitally signed yet. VOCIX is open source, so you can also build the .exe yourself (see above). |
| Tray icon not visible | Check hidden icons in the taskbar (arrow pointing up) |
| "VOCIX cannot start" | The message names the cause: no internet connection for the first model download, a model folder that cannot be used, or a CPU without AVX (older than ~2012), on which VOCIX cannot run. |
| "Model … unavailable — using …" on startup | The chosen Whisper model could not be loaded, so VOCIX uses another one that is already on your computer. Your choice is kept and tried again on the next start. |
| Hotkey doesn't respond | Run the app as administrator |
| Laptop without a `Pause` key | Pick another key in the settings dialog, or set `VOCIX_HOTKEY_RECORD=scroll lock` (or `f7`) in `.env` |
| "Microphone unavailable" | Check microphone permissions in Windows settings, or pick another microphone in Settings → Advanced |
| Recording stops by itself | A recording ends after 10 minutes at the latest. What you said up to then is inserted. |
| Business / Rage only return Clean results | Open Settings → AI Provider, configure at least one slot and hit Test |
| Whisper download fails | Check your internet connection; configure proxy/firewall if needed |
| Text contains wrong characters | Make sure the target app supports Ctrl+V / paste |
| RDP: text is not inserted | Set `VOCIX_RDP_MODE=true` in `.env` |

## Project structure

```
vocix/
├── main.py              # Entry point, orchestration
├── config.py            # Settings (.env, paths, hotkeys)
├── dpapi.py             # Encrypts the API keys with Windows DPAPI
├── safe_json.py         # Atomic writes and backups for settings, history, statistics
├── hotkeys.py           # Hotkey validation and defaults
├── i18n.py              # Translation lookup
├── locales/             # JSON translation files (de.json, en.json)
├── history.py           # Last 20 dictations
├── stats.py             # Usage statistics
├── snippets.py          # Snippet expansion
├── updater.py           # Update check and in-app update
├── wakeword.py          # Optional wake word (needs openwakeword)
├── single_instance.py   # Prevents a second running instance
├── audio/
│   ├── devices.py       # Microphone list, selection and hot-plugging
│   └── recorder.py      # Microphone capture (sounddevice)
├── stt/
│   ├── base.py          # Abstract STT interface
│   └── whisper_stt.py   # faster-whisper implementation
├── processing/
│   ├── base.py          # Abstract processor interface
│   ├── clean.py         # Mode A: filler-word cleanup (local)
│   ├── llm_backed.py    # Shared LLM-backed processor (Business, Rage, LaTeX)
│   ├── business.py      # Mode B: business language
│   ├── rage.py          # Mode C: de-escalation
│   ├── latex.py         # Mode L: spoken maths to LaTeX
│   ├── passthrough.py   # Plain transcription (LaTeX fallback)
│   └── providers/       # Anthropic / OpenAI-compatible / Ollama backends
├── output/injector.py   # Clipboard-based text insertion
├── output/clipboard.py  # Saves and restores the clipboard with all formats
├── output/window.py     # Checks the target window
└── ui/
    ├── tray.py          # System tray with microphone icon
    ├── overlay.py       # Status overlay (tkinter)
    └── settings.py      # Settings dialog (Basics / Advanced / Expert / AI Provider)
```

## License

[MIT License](LICENSE) — free to use, including commercially. No warranty.

VOCIX bundles third-party Python libraries in the portable distribution. See
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for the required copyright
and permission notices (MIT / BSD / HPND / LGPL-3.0).
