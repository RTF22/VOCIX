# VOCIX 1.6.0: Installer und prominenter Download — Umsetzungsplan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ein Klick auf vocix.de lädt `VOCIX-Setup.exe`, und ein Laie kann danach ohne GitHub und ZIP diktieren.

**Architecture:** Ein Inno-Setup-Installer verpackt den vorhandenen PyInstaller-Ordner und installiert ihn pro Nutzer. Die App
lädt das Whisper-Modell beim ersten Start selbst und zeigt den Fortschritt in einem Fenster des Overlay-Threads. Ein
GitHub-Workflow baut ZIP und Installer und legt einen Release-Entwurf an.

**Tech Stack:** Python 3.12, tkinter, huggingface_hub 1.10, PyInstaller 6.19, Inno Setup 6.7, GitHub Actions (`windows-2025`).

**Spec:** `docs/superpowers/specs/2027-01-01-installer-release-1.6.0-design.md`

**Nachtrag:** Der Branch `release/1.6.0` baut auf `fix/1.5.4` (PR #64) auf. `vocix/model_download.py` und eine zweite
Lock-Datei entfallen, weil 1.5.4 beides mitbringt (`whisper_stt._download`, `requirements-lock.txt`).

## Global Constraints

- Dateiname des Installers immer `VOCIX-Setup.exe`, ZIP weiterhin `VOCIX-v<Version>-win-x64.zip`.
- Direktlink: `https://github.com/RTF22/VOCIX/releases/latest/download/VOCIX-Setup.exe`
- Installationsordner `%LOCALAPPDATA%\Programs\VOCIX`, keine Adminrechte, 64-Bit-Windows ab 10.
- `AppId` = `92500733-206C-4134-A803-CF95D60EB29B`, darf sich nie ändern. Mutex `VOCIX-SingleInstance-Mutex-v1`.
- Herausgeber `RTF22`, Produktname `VOCIX`, Copyright aus der Zeile in `LICENSE`.
- `upx=False` bleibt. winget und Scoop bleiben beim ZIP.
- Neue Texte der App immer in `vocix/locales/de.json` **und** `en.json`, deutsche Anrede „du“.
- vocix.de lädt nichts von fremden Servern und funktioniert ohne JavaScript.
- Commits ohne Claude-Trailer. Neue Dateien einzeln mit `git add` nennen, kein `git add -A`.
- **Kein Push, kein Tag und keine Veröffentlichung ohne Jens' Ja.** Änderungen an `docs/index.html`, `docs/de/`, den neuen
  Seiten und den READMEs liegen auf dem Branch `site/1.6.0` und kommen erst nach dem Release auf `main`.
- Testlauf: `python -m pytest tests/ -q`. Ausgangsstand sind 728 Tests, alle müssen grün bleiben.

## Review Focus

1. **Internetverbindung hängt mitten im Download** (keine Fehlermeldung, nur Stille): „Abbrechen“ beendet VOCIX trotzdem in
   3 Sekunden → Task 3.
2. **Ungeduldiger Doppelklick während des Downloads:** Die zweite Instanz meldet „VOCIX läuft bereits“ und stört den Download
   nicht → vorhandenes Verhalten, im Testkonto prüfen, Task 10.
3. **Platte voll oder Ordner gesperrt beim Download:** Der Dialog nennt Speicherplatz und Schreibrechte, nicht das
   Internet → Task 3.
4. **Fertig-Fenster mit X, Esc oder Enter geschlossen:** Nur das Fenster schließt sich, VOCIX läuft weiter → Task 2.
5. **Setup über eine bestehende Installation mit Modell und `.env`:** Beides bleibt, es wird nichts neu geladen → Task 7.

Vorab geprüft und unkritisch: Modelle laden auch aus Ordnern wie `Jürgen Groß` und `Łukasz`.

## Dateien

| Datei | Aufgabe |
|---|---|
| `vocix/stt/model_download.py` (neu) | Modell vorhanden? Modell mit Fortschritt laden |
| `vocix/ui/setup_window.py` (neu) | Fenster für den ersten Start |
| `vocix/install_info.py` (neu) | Version in „Installierte Apps“ angleichen |
| `scripts/version_info.py` (neu) | Dateieigenschaften für `VOCIX.exe` |
| `scripts/check_bundle.py` (neu) | Herkunft der eingepackten Dateien prüfen |
| `scripts/rehearse_update.py` (neu) | Update gegen eine Ordnerkopie nachstellen |
| `packaging/installer/vocix.iss`, `test-installer.ps1` (neu) | Installer und sein Test |
| `requirements.lock` (neu), `.github/workflows/release.yml` (neu) | Reproduzierbarer Build |
| `vocix/main.py`, `config.py`, `ui/overlay.py`, `ui/settings.py`, `__init__.py`, `vocix.spec` | Anbindung |
| `docs/…`, `scripts/landing_de.json`, `README*.md` | Seite und Anleitung, Branch `site/1.6.0` |

---

### Task 1: Modell-Download mit Fortschritt

**Files:** Create `vocix/stt/model_download.py`, `tests/test_model_download.py` · Modify `vocix/__init__.py`, `vocix/stt/whisper_stt.py`

**Interfaces — Produces:**
- `is_model_cached(model: str, model_dir: str) -> bool`
- `download_model(model: str, model_dir: str, on_progress: Callable[[int, int], None]) -> None`, Argumente (geladene, gesamte) Bytes, Aufruf aus Worker-Threads
- `whisper_stt.ensure_model_dir(path: str) -> Path`, wirft `ModelDirError` (aus `WhisperSTT.__init__` herausgezogen)

- [ ] **Step 1: Tests schreiben**

```python
def test_xet_is_disabled():
    code = "import vocix, huggingface_hub.constants as c; print(c.HF_HUB_DISABLE_XET)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.stdout.strip() == "True"

def test_model_without_model_bin_is_not_cached(tmp_path, monkeypatch):
    # So sieht der Ordner nach einem abgebrochenen Download aus.
    (tmp_path / "config.json").write_text("{}")
    monkeypatch.setattr(model_download, "_cached_path", lambda *_: tmp_path)
    assert not is_model_cached("small", str(tmp_path))
    (tmp_path / "model.bin").write_bytes(b"x")
    assert is_model_cached("small", str(tmp_path))

def test_local_folder_as_model_needs_no_download(tmp_path):
    assert is_model_cached(str(tmp_path), "unused")

def test_total_covers_only_missing_files(fake_hub, tmp_path):
    # dry_run meldet: config 2 Bytes (vorhanden), model.bin 100 Bytes (fehlt)
    seen = fake_hub.run(updates=[40, 60])
    assert seen == [(0, 100), (40, 100), (100, 100)]

def test_progress_never_exceeds_total(fake_hub, tmp_path):
    assert fake_hub.run(updates=[90, 30])[-1] == (100, 100)

def test_same_files_as_faster_whisper():
    source = inspect.getsource(faster_whisper.utils.download_model)
    block = re.search(r"allow_patterns = \[(.*?)\]", source, re.S).group(1)
    assert tuple(re.findall(r'"([^"]+)"', block)) == model_download.ALLOW_PATTERNS
```

`fake_hub` ersetzt `model_download.snapshot_download`: Bei `dry_run=True` liefert es `DryRunFileInfo`, sonst erzeugt es
`tqdm_class(unit="B", total=0)` und ruft `update` auf.

- [ ] **Step 2:** `python -m pytest tests/test_model_download.py -q` → FAIL (Modul fehlt)
- [ ] **Step 3: Umsetzen**
  - `vocix/__init__.py`: `os.environ.setdefault("HF_HUB_DISABLE_XET", "1")`, mit Kommentar: Xet meldet keinen brauchbaren Fortschritt und setzt nicht fort. Muss vor dem ersten Import von `huggingface_hub` stehen.
  - `ALLOW_PATTERNS = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*")`
  - `_cached_path` ruft `faster_whisper.utils.download_model(model, local_files_only=True, cache_dir=model_dir)` auf und gibt bei Ausnahme `None` zurück.
  - `download_model`: `ensure_model_dir`, Repo-ID über `faster_whisper.utils._MODELS` (Name mit `/` bleibt), erst `snapshot_download(dry_run=True)` für die Summe aller `file_size` mit `will_download`, dann der echte Aufruf mit eigener `tqdm_class`. Gezählt werden nur Balken mit `unit == "B"`. Die Summe aus dem Probelauf ist nötig, weil `huggingface_hub` die Gesamtgröße erst nach und nach kennt und sonst kurz 100 % zeigte.
- [ ] **Step 4:** Tests erneut → PASS, dann ganze Suite → PASS
- [ ] **Step 5: Echte Messung** mit `base` in einem Temp-Ordner: Fortschritt in mindestens 10 Stufen, Prozess bei etwa 30 % beenden, neuer Lauf beginnt über 20 %.
- [ ] **Step 6:** Commit `feat: Whisper-Modell mit messbarem Fortschritt laden`

### Task 2: Fenster für den ersten Start

**Files:** Create `vocix/ui/setup_window.py`, `tests/ui/test_setup_window.py` · Modify `vocix/ui/overlay.py`, `vocix/locales/{de,en}.json`

**Interfaces — Produces:**
- `SetupWindow(win: tk.Toplevel, *, on_cancel: Callable[[], None])` mit `set_progress(done: int, total: int)`, `show_preparing()`, `show_ready(hotkey: str)`, `close()`
- Auf `StatusOverlay`, aus jedem Thread aufrufbar: `open_setup(on_cancel)`, `setup_progress(done, total)`, `setup_preparing()`, `setup_ready(hotkey)`, `close_setup()`. Ohne offenes Fenster tun sie nichts.

- [ ] **Step 1: Texte anlegen**

| Key | de | en |
|---|---|---|
| `setup.title` | VOCIX wird eingerichtet | Setting up VOCIX |
| `setup.body` | Das Sprachmodell wird einmalig geladen. Danach funktioniert das Diktat offline. | The speech model is downloaded once. After that, dictation works offline. |
| `setup.progress` | {done} von {total} MB | {done} of {total} MB |
| `setup.cancel` | Abbrechen | Cancel |
| `setup.cancelled` | VOCIX wird beendet. Beim nächsten Start geht der Download weiter. | VOCIX is closing. The download continues the next time you start it. |
| `setup.preparing` | Modell wird vorbereitet… | Preparing the model… |
| `setup.ready_title` | VOCIX ist bereit | VOCIX is ready |
| `setup.ready_body` | Klicke in ein Textfeld, halte die Taste „{hotkey}“ gedrückt und sprich. | Click into a text field, hold down the “{hotkey}” key and speak. |
| `setup.ready_hint` | Andere Taste: Symbol unten rechts neben der Uhr → Einstellungen | Different key: icon at the bottom right next to the clock → Settings |
| `setup.start` | Los geht’s | Let’s go |

- [ ] **Step 2: Tests schreiben** (Fixture `root` aus `tests/ui/conftest.py`)

```python
def test_progress_shows_percent_and_megabytes(window):
    window.set_progress(232_000_000, 484_000_000)
    assert "48 %" in window.text() and "232 von 484 MB" in window.text()

def test_unknown_size_shows_no_percent(window):
    window.set_progress(0, 0)
    assert "%" not in window.text()

@pytest.mark.parametrize("how", ["button", "close", "escape"])
def test_cancel_reports_once_and_says_that_it_resumes(window, cancelled, how):
    window.trigger(how); window.trigger(how)
    assert cancelled == [True] and "Beim nächsten Start" in window.text()

def test_enter_does_not_cancel_a_running_download(window, cancelled):
    window.trigger("return")
    assert cancelled == []

def test_no_cancelling_while_preparing(window, cancelled):
    window.show_preparing(); window.trigger("close")
    assert cancelled == []

@pytest.mark.parametrize("how", ["button", "close", "escape", "return"])
def test_closing_the_ready_page_only_closes_the_window(window, cancelled, how):
    window.show_ready("pause"); assert "„Pause“" in window.text()
    window.trigger(how)
    assert cancelled == [] and not window.exists()
```

Dazu ein Test, dass `overlay.setup_progress(1, 2)` ohne offenes Fenster nichts tut.

- [ ] **Step 3:** Tests → FAIL
- [ ] **Step 4: Umsetzen.** Fenster über `StatusOverlay._make_dialog`, danach `-topmost` abschalten, damit es bei langen Downloads nicht stört. Balken `ttk.Progressbar`, bei unbekannter Größe im Modus `indeterminate`. Taste über `format_hotkey`. MB = Bytes / 1.000.000. `open_setup` blendet das Status-Overlay aus. `_run` und `destroy` räumen die Referenz mit auf, wie bei `_settings_dialog`.
- [ ] **Step 5:** Tests und ganze Suite → PASS
- [ ] **Step 6:** Commit `feat: Fenster für den ersten Start`

### Task 3: Ersten Start verkabeln

**Files:** Modify `vocix/main.py` (`_load_initial_stt`, `run`) · Test `tests/test_startup_model.py`

**Interfaces — Consumes:** Task 1 und 2. **Produces:** `VocixApp._cancel_setup() -> None`, `VocixApp._setup_open: bool`

- [ ] **Step 1:** Fixture `start` erweitern: `main_module.is_model_cached` prüft gegen `disk`, `main_module.download_model` wirft `error` oder legt das Modell in `disk` ab. Die vorhandenen Tests bleiben inhaltlich gleich.
- [ ] **Step 2: Tests schreiben**

```python
def test_first_start_shows_progress_then_ready_page(start):
    app = start(model="small", downloadable=True)
    assert method_names(app._overlay) == ["open_setup", "setup_progress", "setup_preparing"]
    assert app._setup_open

def test_no_window_when_the_model_is_there(start, tmp_path):
    app = start(model="small", disk={tmp_path / "models": ["small"]})
    app._overlay.open_setup.assert_not_called()

def test_failed_download_closes_the_window_and_names_the_cause(start):
    with pytest.raises(SystemExit):
        start(model="small")          # offline
    assert "Internetverbindung" in start.dialogs[0][1]
    assert start.overlay.close_setup.called

def test_full_disk_is_not_reported_as_a_network_problem(start):
    with pytest.raises(SystemExit):
        start(model="small", error=OSError(errno.ENOSPC, "No space left on device"))
    assert "genug Platz" in start.dialogs[0][1]

def test_cancel_ends_the_process_even_if_the_download_hangs():
    # Unterprozess: download_model blockiert in einem nicht-daemon Thread, dann _cancel_setup()
    started = time.monotonic()
    result = run_hanging_app_and_cancel()
    assert result.returncode == 0 and time.monotonic() - started < 3 + STARTUP_ALLOWANCE
```

- [ ] **Step 3:** Tests → FAIL
- [ ] **Step 4: Umsetzen.** Download und `load_stt` liegen im selben `try`, damit ein Fehler den vorhandenen Ersatzweg nimmt und nicht still ein zweites Mal geladen wird. `_cancel_setup` startet `threading.Timer(1.5, os._exit, (0,))`, damit der Hinweis lesbar ist. Das Fertig-Fenster erscheint in `run()` nach `_register_hotkeys()`, denn erst dann stimmt „bereit“. Es ersetzt dort die Meldung „VOCIX bereit“.
- [ ] **Step 5:** Ganze Suite → PASS
- [ ] **Step 6: Von Hand:** `VOCIX_MODEL_DIR` auf einen leeren Temp-Ordner, `APPDATA` auf einen zweiten, dann `python -m vocix.main`. Fortschritt ansehen, abbrechen, neu starten, diktieren. Screenshot für Jens. Vorher ein laufendes VOCIX von Jens beenden lassen.
- [ ] **Step 7:** Commit `feat: Download-Fortschritt beim ersten Start (#55)`

### Task 4: Startsprache

**Files:** Modify `vocix/config.py`, `vocix/ui/settings.py` (`_on_factory_reset`) · Create `tests/conftest.py` · Test `tests/test_config.py`, `tests/ui/test_settings.py`

**Interfaces — Produces:** `config.windows_ui_language() -> str` (`"de"` oder `"en"`)

- [ ] **Step 1:** `tests/conftest.py` mit Autouse-Fixture, die `vocix.config.windows_ui_language` auf `"de"` setzt. Sonst hingen Tests auf dem englischen GitHub-Runner von dessen Sprache ab.
- [ ] **Step 2: Tests schreiben** (`load(...)` = Hilfsfunktion mit leerer `.env`)

```python
@pytest.mark.parametrize("windows, expected", [("de", "de"), ("en", "en")])
def test_new_user_gets_the_windows_language(load, windows, expected):
    assert load(windows=windows).language == expected
    assert load.saved_state()["language"] == expected

@pytest.mark.parametrize("trace", ["history.json", "stats.json", "snippets.json", "state.json"])
def test_existing_user_keeps_german(load, trace):
    load.write(trace, "{}")
    assert load(windows="en").language == "de"
    assert load.saved_state()["language"] == "de"

def test_saved_language_and_env_win(load, monkeypatch):
    monkeypatch.setenv("VOCIX_LANGUAGE", "de")
    assert load(windows="en").language == "de"
    assert "language" not in load.saved_state()
```

`test_expert_factory_reset_clears_state` erwartet künftig `{"language": "de"}`, ein zweiter Fall mit Windows `"en"` erwartet `{"language": "en"}`.

- [ ] **Step 3:** Tests → FAIL
- [ ] **Step 4: Umsetzen.** `kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x07` ist Deutsch, alles andere und jeder Fehler ist Englisch. „Bestehender Nutzer“ heißt: Der Ordner von `STATE_FILE` enthält mindestens eine Datei. Geprüft wird vor dem ersten Schreiben.
- [ ] **Step 5:** Ganze Suite → PASS
- [ ] **Step 6:** Commit `feat: neue Nutzer starten in der Windows-Sprache`

### Task 5: Log-Pfad übersteht den Umzug

**Files:** Modify `vocix/config.py`, `vocix/main.py` (`apply_settings`) · Test `tests/test_settings_state.py`, `tests/test_apply_settings.py`

**Interfaces — Produces:** `config.DEFAULT_LOG_FILE: Path` (= `APP_DIR / "vocix.log"`)

- [ ] **Step 1: Tests schreiben**

```python
def test_default_log_path_is_not_saved(app, state_file):
    app.apply_settings(replace(app._config, log_file=str(DEFAULT_LOG_FILE)))
    assert "log_file" not in json.loads(state_file.read_text())

def test_own_log_path_is_saved(app, state_file, tmp_path):
    app.apply_settings(replace(app._config, log_file=str(tmp_path / "eigenes.log")))
    assert json.loads(state_file.read_text())["log_file"].endswith("eigenes.log")

def test_log_path_in_a_deleted_folder_falls_back(load_with_state, tmp_path):
    config = load_with_state({"log_file": str(tmp_path / "weg" / "vocix.log")})
    assert config.log_file == str(DEFAULT_LOG_FILE)
```

- [ ] **Step 2:** Tests → FAIL, umsetzen, ganze Suite → PASS
- [ ] **Step 3:** Commit `fix: Log-Pfad nach Umzug des Programmordners`

### Task 6: Version in Dateieigenschaften und „Installierte Apps“

**Files:** Create `vocix/install_info.py`, `scripts/version_info.py`, `tests/test_install_info.py`, `tests/test_version_info.py` · Modify `vocix.spec`, `vocix/main.py` (`run`), `tests/test_updater.py`

**Interfaces — Produces:**
- `install_info.APP_ID = "92500733-206C-4134-A803-CF95D60EB29B"`, `install_info.sync_display_version(version: str, app_dir: Path) -> bool`
- `version_info.numeric_version(version: str) -> tuple[int, int, int, int]`, `version_info.build(version: str, copyright_line: str) -> VSVersionInfo`

- [ ] **Step 1: Tests schreiben** (Registry über einen Testschlüssel unter `HKCU\Software\VOCIX-Test-<uuid>`, der danach entfernt wird)

```python
def test_version_is_updated_for_own_folder(reg, tmp_path):
    reg.entry(InstallLocation=str(tmp_path) + "\\", DisplayVersion="1.6.0")
    assert sync_display_version("1.6.1", tmp_path) is True
    assert reg.value("DisplayVersion") == "1.6.1"

def test_entry_of_another_folder_is_left_alone(reg, tmp_path):
    reg.entry(InstallLocation=r"C:\anderswo\\", DisplayVersion="1.6.0")
    assert sync_display_version("1.6.1", tmp_path) is False
    assert reg.value("DisplayVersion") == "1.6.0"

def test_portable_copy_without_entry(reg, tmp_path):
    assert sync_display_version("1.6.1", tmp_path) is False

@pytest.mark.parametrize("v, n", [("1.6.0", (1, 6, 0, 0)), ("1.6.0-beta.1", (1, 6, 0, 0))])
def test_numeric_version(v, n): assert numeric_version(v) == n
```

In `tests/test_updater.py`: Ein Release mit den Assets `VOCIX-Setup.exe` und `VOCIX-v1.6.0-win-x64.zip`, in dieser Reihenfolge, liefert das ZIP.

- [ ] **Step 2:** Tests → FAIL, umsetzen. Schlüssel `Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}_is1`, die geschweiften Klammern gehören zum Namen. Pfade mit `os.path.normcase` vergleichen. `run()` ruft die Funktion nur bei `updater.is_frozen_bundle()` auf, Ausnahmen werden geloggt. `vocix.spec` liest Version und Copyright aus `vocix/__init__.py` und `LICENSE` und übergibt `version=`.
- [ ] **Step 3:** Ganze Suite → PASS
- [ ] **Step 4:** Commit `feat: Versionsangaben in EXE und „Installierte Apps“`

### Task 7: Installer

**Files:** Create `packaging/installer/vocix.iss`, `packaging/installer/test-installer.ps1`, `tests/test_installer_script.py`

**Interfaces — Consumes:** `dist/VOCIX/`, `install_info.APP_ID`. **Produces:** `dist/VOCIX-Setup.exe` über
`ISCC /DAppVersion=<Version> /DNumericVersion=<a.b.c.d> packaging/installer/vocix.iss`

- [ ] **Step 1: Test schreiben:** `vocix.iss` enthält `APP_ID` aus `install_info`, den Mutex-Namen aus `single_instance._MUTEX_NAME`, `PrivilegesRequired=lowest` und `OutputBaseFilename=VOCIX-Setup`.
- [ ] **Step 2: `vocix.iss` anlegen**
  - `[Setup]`: `DefaultDirName={localappdata}\Programs\VOCIX`, `DisableDirPage=yes`, `DisableProgramGroupPage=yes`, `MinVersion=10.0`, `ArchitecturesAllowed=x64compatible`, `ArchitecturesInstallIn64BitMode=x64compatible`, `ShowLanguageDialog=no`, `LanguageDetectionMethod=uilanguage`, `AppMutex`, `Compression=lzma2/max`, `SolidCompression=yes`, `OutputDir=..\..\dist`, `UninstallDisplayName=VOCIX`, `UninstallDisplayIcon={app}\VOCIX.exe`, `AppPublisherURL=https://vocix.de`, alle `VersionInfo*`-Felder.
  - Sprachen: erst Englisch (Rückfall), dann Deutsch.
  - Aufgaben `desktopicon` und `autostart`, beide `unchecked`. Autostart als Verknüpfung in `{userstartup}`.
  - `[InstallDelete]`: nur `{app}\_internal`.
  - `[Run]`: VOCIX starten, `nowait postinstall skipifsilent`.
  - `[UninstallDelete]`: `_internal`, `models`, `vocix.log*`, `VOCIX.exe`, `.env.example`, danach `{app}` mit `dirifempty`. Nie der ganze Ordner.
  - `[Code]`: Nach der Deinstallation und nur mit Oberfläche die Frage „Auch Einstellungen, Verlauf und API-Keys löschen?“ / “Also delete settings, history and API keys?”, `MB_YESNO or MB_DEFBUTTON2`. Bei Ja `DelTree({userappdata}\VOCIX)`, `{app}\.env` löschen, leeren Ordner entfernen.
- [ ] **Step 3: `test-installer.ps1 -Setup <Pfad>`.** Bricht ab, wenn schon eine Installation oder `%APPDATA%\VOCIX` existiert. Ablauf und Prüfungen:
  1. `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART` → `VOCIX.exe` und Deinstallationseintrag mit richtiger `DisplayVersion` da, Startmenü-Eintrag da, kein Desktop-Symbol, kein Autostart
  2. Merkdateien anlegen: `models\merker`, `.env`, `vocix.log`, `_internal\alt.dll`, `%APPDATA%\VOCIX\state.json`
  3. Erneut installieren → `_internal\alt.dll` weg, alle anderen da
  4. Still deinstallieren → `VOCIX.exe`, `_internal`, `models`, `vocix.log`, Startmenü und Eintrag weg, `.env` und `state.json` da
- [ ] **Step 4:** Lokal nur bauen: PyInstaller-Build nach CLAUDE.md, dann `ISCC`. Erwartet: `dist/VOCIX-Setup.exe`. Größe notieren. Das Testskript läuft **nicht** in Jens' Konto, sondern im Workflow (Task 8).
- [ ] **Step 5:** Commit `feat: Installer mit Inno Setup`

### Task 8: Build und Release-Entwurf auf GitHub

**Files:** Create `.github/workflows/release.yml`, `requirements.lock`, `scripts/check_bundle.py`, `tests/test_check_bundle.py`

**Interfaces — Produces:** `check_bundle.foreign_sources(toc: str, allowed: list[str]) -> list[str]`. Artefakte `VOCIX-zip`, `VOCIX-setup`

- [ ] **Step 1:** Test und Skript: Aus `COLLECT-00.toc` kommen alle absoluten Quellpfade zurück, die unter keinem erlaubten Präfix liegen. Groß-/Kleinschreibung und `\\` egal. CLI: Exit 1 mit Liste der Fundstellen.
- [ ] **Step 2:** `requirements.lock` erzeugen: `uv pip compile requirements.txt - --python-version 3.12 --python-platform windows --generate-hashes -c <freeze>` mit `pyinstaller==6.19.0` als Zusatz. Enthält weder pytest noch mypy.
- [ ] **Step 3: Workflow.** Auslöser: Tag `v*`, Push auf `release/**` und `workflow_dispatch`. Der Branch-Auslöser kommt zur Spec hinzu: `workflow_dispatch` geht erst, wenn die Datei auf `main` liegt, so lässt sich der Build vorher testen. Nur Tags erzeugen ein Release.
  - Job `build` (`windows-2025`, `contents: read`): Checkout → Python 3.12 → bei Tags Vergleich mit `__version__` → Testumgebung aus `requirements.lock` plus pytest → Tests → **getrennte** Build-Umgebung nur aus `requirements.lock` → PyInstaller mit minimalem PATH wie in CLAUDE.md → `check_bundle` → ZIP → `ISCC` → `test-installer.ps1` → Artefakte hochladen.
  - Job `release` (nur Tags, `contents: write`): Artefakte laden, beide Dateien mit `test -s` prüfen, `gh release create --draft --verify-tag`, bei `-` in der Version zusätzlich `--prerelease`.
  - Actions per SHA: checkout `3d3c42e5aac5ba805825da76410c181273ba90b1` (v7), setup-python `ece7cb06caefa5fff74198d8649806c4678c61a1` (v6), upload-artifact `cf430e030ddbb5b0abf93d22962f4752f3646cd9` (v7), download-artifact `9000827ccba6bdab643e8b6fd33ac0654aef8333` (v8).
- [ ] **Step 4:** Commit `build: ZIP und Installer auf GitHub bauen`
- [ ] **Step 5 (Jens' Ja nötig):** Branch `release/1.6.0` pushen, Lauf abwarten. Erwartet: grün, beide Artefakte da. Scheitern Tests nur auf dem Runner, die Ursache beheben und nicht überspringen.

### Task 9: Landingpage und README (Branch `site/1.6.0`)

**Files:** Modify `docs/index.html`, `scripts/landing_de.json`, `docs/sitemap.xml`, `README.md`, `README.de.md` · Generate `docs/de/index.html` · Create `docs/code-signing-policy/index.html`, `docs/de/code-signing-policy/index.html`, `tests/test_landing_download.py`

- [ ] **Step 1:** `git switch -c site/1.6.0 release/1.6.0`
- [ ] **Step 2: Tests schreiben**, jeweils für beide Sprachen

```python
def test_hero_and_download_section_link_directly(page):
    assert section(page, "home").count(f'href="{DIRECT_LINK}"') == 1
    assert section(page, "download").count(f'href="{DIRECT_LINK}"') == 1

def test_hero_points_to_the_steps(page):
    assert 'href="#install-steps"' in section(page, "home")
    assert 'id="install-steps"' in section(page, "download")

def test_click_does_not_navigate_by_script(page):
    assert "location" not in onclick_of(page, DIRECT_LINK)

def test_registry_claim_applies_only_to_the_zip(page):
    sentence = next((s for s in sentences(text_of(page, "feat7_desc")) if "egistry" in s), "ZIP")
    assert "ZIP" in sentence

def test_policy_page(policy, sitemap):
    assert "Code signing policy" in policy and "RTF22" in policy
    assert all(name in policy for name in ("GitHub", "Hugging Face"))
    assert policy_url in sitemap
```

- [ ] **Step 3: Hero.** Hauptbutton auf den Direktlink, darunter zwei Zeilen: `hero_dl_note` „Installer · Windows 10/11 (64 Bit) · keine Adminrechte nötig“, `hero_dl_warn` „Windows warnt beim Öffnen? So geht es weiter ↓“ als Link auf `#install-steps`.
- [ ] **Step 4: Download-Abschnitt** nach der Skizze in der Spec: Button, drei nummerierte Schritte, Satz zur Intelligenten App-Steuerung, Zeile „Andere Wege“. Zusätzliches Scrollen nach dem Klick per `scrollIntoView` mit 300 ms Verzögerung, nicht über `location.hash`, weil ein Seitensprung den startenden Download abbrechen kann.
- [ ] **Step 5: Policy-Seiten** nach Spec, mit dem Stand „Die Dateien sind noch nicht signiert, ein Antrag bei der SignPath Foundation ist geplant“. Relative Pfade, Canonical und hreflang wie auf der Startseite. Link im Footer und im Download-Abschnitt.
- [ ] **Step 6: README:** Option A ist der Installer mit Direktlink, danach winget, Scoop, ZIP, Quellcode. SmartScreen-Zeile auf beide Dateien ausweiten.
- [ ] **Step 7:** `python scripts/build_landing_de.py`, ganze Suite → PASS
- [ ] **Step 8:** Seite lokal über `python -m http.server` bei Desktop- und Handybreite prüfen, mit und ohne JavaScript, Screenshots machen. Commit erst nach Step 9.
- [ ] **Step 9 (Abnahme durch Jens):** im Browser zeigen. Nach dem Ja Commit `docs: Direkt-Download und Anleitung auf vocix.de`. Kein Push.

### Task 10: Vorabversion und Prüfung

**Files:** Create `scripts/rehearse_update.py`, `.docs/release-v1.6.0.md` (lokal) · Modify `vocix/__init__.py`, `THIRD_PARTY_LICENSES.md`

- [ ] **Step 1:** `THIRD_PARTY_LICENSES.md` ergänzen. Es fehlen Intel MKL und Intel OpenMP (in CTranslate2) sowie FFmpeg mit x264 und x265 (in PyAV). Lizenztexte aus den jeweiligen Projekten, nicht aus dem Gedächtnis.
- [ ] **Step 2:** `rehearse_update.py --updater <updater.py> --zip <ZIP> --target <Ordner>` lädt das angegebene Modul, ersetzt `is_frozen_bundle` und `download_asset` (kopiert das ZIP), ruft `install_update` mit dem echten SHA256 auf und endet.
- [ ] **Step 3:** Code-Review des ganzen Branches. Befunde beheben oder als einzelne GitHub-Issues anlegen.
- [ ] **Step 4 (Jens' Ja):** Version `1.6.0-beta.1`, Tag `v1.6.0-beta.1` pushen, Entwurf prüfen, als Vorabversion veröffentlichen.
- [ ] **Step 5: Scan.** Defender mit aktuellen Signaturen und VirusTotal für EXE, Installer und ZIP. Stopp, wenn Microsoft anschlägt oder insgesamt 5 oder mehr Scanner.
- [ ] **Step 6: Update nachstellen** mit dem Updater aus `v1.5.3` und aus 1.6.0 gegen je eine Kopie eines echten 1.5.3-Ordners. VOCIX vorher schließen. Erwartet: neue `VOCIX.exe`, `models` und `.env` unverändert, App startet.
- [ ] **Step 7: Testkonto `VocixTest`** (Jens meldet sich an, Claude liefert die Checkliste): Download mit Edge, Chrome und Firefox samt Wortlaut der Warnungen → Installation → zweiter Doppelklick während des Downloads → Abbrechen und Fortsetzen → erstes Diktat → Deinstallation mit „Nein“, erneut installieren, Deinstallation mit „Ja“. Danach die Beta wieder installieren, sie dient als Ausgangspunkt für Task 11.
- [ ] **Step 8:** Wortlaute der Warnungen in Task 9 nachziehen. Fehler beheben und bei Bedarf `beta.2`.

### Task 11: Release 1.6.0

Jeder Punkt mit ▲ braucht Jens' Ja.

- [ ] **Step 1:** Version `1.6.0`, Release Notes zweisprachig nach Vorlage, mit dem Umstieg vom ZIP (`.env` und `models` kopieren) und dem Hinweis auf die fehlende Signatur.
- [ ] **Step 2 ▲:** `git merge --ff-only release/1.6.0` auf `main`, Tag, Push. Entwurf abwarten, Notes einsetzen, Dateien scannen.
- [ ] **Step 3 ▲:** Veröffentlichen. Sofort prüfen: Der Direktlink liefert eine Datei mit dem SHA256 des Entwurfs.
- [ ] **Step 4:** Im Testkonto die Beta über die App auf 1.6.0 aktualisieren. Erwartet: „Installierte Apps“ zeigt 1.6.0. Scheitert das Update, 1.6.0 zur Vorabversion herabstufen, dann ist 1.5.3 wieder die neueste.
- [ ] **Step 5 ▲:** `site/1.6.0` auf `main` bringen und pushen. Live prüfen: beide Sprachen, Klick lädt den Installer, Policy-Seiten erreichbar, keine fremden Hosts.
- [ ] **Step 6:** Manifeste für winget und Scoop, winget-PR, Excavator anstoßen, wie in CLAUDE.md.
- [ ] **Step 7:** CLAUDE.md lokal auf den neuen Ablauf umstellen: Release aus dem Workflow, `VOCIX-Setup.exe` ist Pflicht, Seite erst nach dem Release. `.docs/DECISIONS.md` um den Installer ergänzen.
- [ ] **Step 8:** Jens fragen, ob die Projektvorlage für neue Projekte nachgezogen werden soll.

### Task 12: Antrag bei SignPath

- [ ] **Step 1:** Antragstexte auf Englisch nach `.docs/signpath-antrag.md`: Beschreibung, Links, Build-Weg, Rollen, Datenübertragung, Download-Zahlen vom Tag des Antrags. Die Intel-Bibliotheken in CTranslate2 offen nennen und fragen, ob sie ein Hindernis sind.
- [ ] **Step 2 (Jens):** Zwei-Faktor-Anmeldung bei GitHub prüfen, Formular auf `https://signpath.org/apply` absenden.
- [ ] **Step 3:** Nach der Antwort eigener kurzer Plan für 1.6.1: zwei Signaturschritte im Workflow (erst `VOCIX.exe`, dann der Installer), Policy-Seite und Hinweise auf vocix.de anpassen. Bei einer Ablehnung: Intel-Bibliotheken ersetzen oder Microsoft Store.
