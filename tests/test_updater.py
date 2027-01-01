"""Tests für vocix.updater."""

import ctypes
import hashlib
import io
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

import pytest

from vocix import updater


class TestParseVersion:
    def test_with_v_prefix(self):
        assert updater._parse_version("v0.9.0") == (0, 9, 0, 1)

    def test_without_prefix(self):
        assert updater._parse_version("0.9.0") == (0, 9, 0, 1)

    def test_uppercase_v(self):
        assert updater._parse_version("V1.2.3") == (1, 2, 3, 1)

    def test_double_digit(self):
        assert updater._parse_version("v10.20.30") == (10, 20, 30, 1)

    def test_invalid_parts(self):
        with pytest.raises(ValueError):
            updater._parse_version("v1.2")

    def test_non_numeric(self):
        with pytest.raises(ValueError):
            updater._parse_version("va.b.c")

    def test_prerelease_parsed(self):
        v = updater._parse_version("1.4.0-beta.3")
        assert v == (1, 4, 0, 0, ((1, "beta"), (0, 3)))

    def test_prerelease_below_stable(self):
        """SemVer §11.3: 1.4.0-beta.3 < 1.4.0."""
        assert updater._parse_version("1.4.0-beta.3") < updater._parse_version("1.4.0")

    def test_prerelease_ordering(self):
        """SemVer §11.4: alpha < beta < rc; höhere Nummer > niedrigere."""
        assert updater._parse_version("1.0.0-alpha") < updater._parse_version("1.0.0-beta")
        assert updater._parse_version("1.0.0-beta.1") < updater._parse_version("1.0.0-beta.2")
        assert updater._parse_version("1.0.0-beta") < updater._parse_version("1.0.0-rc")

    def test_build_metadata_ignored(self):
        assert updater._parse_version("1.4.0+build.42") == (1, 4, 0, 1)

    def test_empty_prerelease_identifier(self):
        with pytest.raises(ValueError):
            updater._parse_version("1.0.0-beta.")


def _make_response(payload: dict):
    body = json.dumps(payload).encode("utf-8")

    class _Resp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return body

    return _Resp()


class TestCheckLatest:
    def test_update_available(self):
        payload = {
            "tag_name": "v0.9.0",
            "html_url": "https://github.com/RTF22/VOCIX/releases/tag/v0.9.0",
            "body": "Notes",
        }
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            info = updater.check_latest("0.8.2", skip_version=None)
        assert info is not None
        assert info.version == "0.9.0"
        assert "v0.9.0" in info.url
        assert info.notes == "Notes"

    def test_same_version_returns_none(self):
        payload = {"tag_name": "v0.8.2", "html_url": "x", "body": ""}
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            assert updater.check_latest("0.8.2", skip_version=None) is None

    def test_older_release_returns_none(self):
        payload = {"tag_name": "v0.7.0", "html_url": "x", "body": ""}
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            assert updater.check_latest("0.8.2", skip_version=None) is None

    def test_skip_version_matches(self):
        payload = {"tag_name": "v0.9.0", "html_url": "x", "body": ""}
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            assert updater.check_latest("0.8.2", skip_version="0.9.0") is None

    def test_skip_version_with_v_prefix(self):
        payload = {"tag_name": "v0.9.0", "html_url": "x", "body": ""}
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            assert updater.check_latest("0.8.2", skip_version="v0.9.0") is None

    def test_skip_version_older_than_latest(self):
        """Skip gilt nur für exakte Match — neuere Releases zeigen trotzdem."""
        payload = {"tag_name": "v1.0.0", "html_url": "x", "body": ""}
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            info = updater.check_latest("0.8.2", skip_version="0.9.0")
        assert info is not None
        assert info.version == "1.0.0"

    @pytest.mark.parametrize("error", [URLError("no net"), TimeoutError("timeout"), ConnectionResetError()])
    def test_network_error_is_not_up_to_date(self, error):
        with patch("vocix.updater.request.urlopen", side_effect=error):
            with pytest.raises(updater.UpdateCheckError):
                updater.check_latest("0.8.2", skip_version=None)

    def test_malformed_json_is_an_error(self):
        class _BadResp:
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def read(self):
                return b"{not json"
        with patch("vocix.updater.request.urlopen", return_value=_BadResp()):
            with pytest.raises(updater.UpdateCheckError):
                updater.check_latest("0.8.2", skip_version=None)

    def test_missing_tag_name_is_an_error(self):
        with patch("vocix.updater.request.urlopen", return_value=_make_response({"body": "x"})):
            with pytest.raises(updater.UpdateCheckError):
                updater.check_latest("0.8.2", skip_version=None)

    def test_background_check_stays_silent_on_error(self):
        found = []
        with patch("vocix.updater.request.urlopen", side_effect=URLError("no net")):
            updater.check_async("0.8.2", None, found.append).join(5)
        assert found == []

    def test_picks_asset_url_and_sha(self):
        payload = {
            "tag_name": "v0.9.0",
            "html_url": "x",
            "body": "",
            "assets": [
                {"name": "checksums.txt", "browser_download_url": "x", "digest": ""},
                # Installer für neue Nutzer, zum Aktualisieren bleibt es beim ZIP
                {"name": "VOCIX-Setup.exe", "browser_download_url": "x", "digest": "sha256:" + ("b" * 64)},
                {
                    "name": "VOCIX-v0.9.0-win-x64.zip",
                    "browser_download_url": "https://example/zip",
                    "digest": "sha256:" + ("a" * 64),
                },
            ],
        }
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            info = updater.check_latest("0.8.2", skip_version=None)
        assert info is not None
        assert info.asset_url == "https://example/zip"
        assert info.asset_name == "VOCIX-v0.9.0-win-x64.zip"
        assert info.sha256 == "a" * 64

    def test_beta_detects_stable_release(self):
        """Regression: 1.4.0-beta.3 muss v1.4.0 als Update sehen.

        Vorher schlug _parse_version('1.4.0-beta.3') mit ValueError fehl, der
        Update-Check schluckte den Fehler stillschweigend und meldete „aktuell".
        """
        payload = {"tag_name": "v1.4.0", "html_url": "x", "body": ""}
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            info = updater.check_latest("1.4.0-beta.3", skip_version=None)
        assert info is not None
        assert info.version == "1.4.0"

    def test_stable_does_not_offer_older_prerelease(self):
        payload = {"tag_name": "v1.4.0-beta.3", "html_url": "x", "body": ""}
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            assert updater.check_latest("1.4.0", skip_version=None) is None

    def test_no_matching_asset_keeps_url_empty(self):
        payload = {
            "tag_name": "v0.9.0",
            "html_url": "x",
            "body": "",
            "assets": [{"name": "other.zip", "browser_download_url": "x"}],
        }
        with patch("vocix.updater.request.urlopen", return_value=_make_response(payload)):
            info = updater.check_latest("0.8.2", skip_version=None)
        assert info is not None
        assert info.asset_url == ""


class TestVerifySha256:
    def test_match(self, tmp_path):
        f = tmp_path / "x.bin"
        f.write_bytes(b"hello")
        digest = hashlib.sha256(b"hello").hexdigest()
        assert updater.verify_sha256(f, digest) is True

    def test_mismatch(self, tmp_path):
        f = tmp_path / "x.bin"
        f.write_bytes(b"hello")
        assert updater.verify_sha256(f, "0" * 64) is False

    def test_missing_checksum_is_no_match(self, tmp_path):
        f = tmp_path / "x.bin"
        f.write_bytes(b"hello")
        assert updater.verify_sha256(f, None) is False
        assert updater.verify_sha256(f, "") is False


class TestExtractPayload:
    def test_extracts_inner_vocix_dir(self, tmp_path):
        zip_path = tmp_path / "test.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("VOCIX/foo.txt", "bar")
            zf.writestr("VOCIX/sub/baz.txt", "qux")
        out = tmp_path / "extracted"
        result = updater._extract_payload(zip_path, out)
        assert result == out / "VOCIX"
        assert (result / "foo.txt").read_text() == "bar"
        assert (result / "sub" / "baz.txt").read_text() == "qux"

    def test_extracts_flat_zip(self, tmp_path):
        zip_path = tmp_path / "flat.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("foo.txt", "bar")
        out = tmp_path / "extracted"
        result = updater._extract_payload(zip_path, out)
        assert result == out
        assert (out / "foo.txt").read_text() == "bar"


class TestInstallUpdateGuards:
    def test_refuses_when_not_frozen(self, monkeypatch):
        monkeypatch.setattr(updater, "is_frozen_bundle", lambda: False)
        info = updater.UpdateInfo(version="9.9.9", url="", notes="", asset_url="x")
        with pytest.raises(RuntimeError, match="PyInstaller"):
            updater.install_update(info)

    def test_nothing_is_downloaded_without_checksum(self, monkeypatch, tmp_path):
        monkeypatch.setattr(updater, "is_frozen_bundle", lambda: True)
        monkeypatch.setattr(updater, "download_asset", lambda *a, **k: pytest.fail("Download trotz fehlender Prüfsumme"))
        info = updater.UpdateInfo(version="9.9.9", url="", notes="", asset_url="x", sha256=None)
        with pytest.raises(RuntimeError, match="SHA256"):
            updater.install_update(info, target_dir=tmp_path)
        assert list(tmp_path.iterdir()) == []

    def test_writes_helper_batch(self, monkeypatch, tmp_path):
        """End-to-end ohne tatsächliches Spawn — verifiziert Batch und Umgebung."""
        zip_path = tmp_path / "VOCIX-v0.9.0-win-x64.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("VOCIX/marker.txt", "ok")
            zf.writestr("VOCIX/VOCIX.exe", "")

        info = updater.UpdateInfo(
            version="0.9.0",
            url="x",
            notes="",
            asset_url="https://example/zip",
            asset_name="VOCIX-v0.9.0-win-x64.zip",
            sha256=hashlib.sha256(zip_path.read_bytes()).hexdigest(),
        )

        monkeypatch.setattr(updater, "is_frozen_bundle", lambda: True)
        target = tmp_path / "Jürgen Groß"
        target.mkdir()

        def fake_download(info_, dest, progress_cb=None):
            dest.mkdir(parents=True, exist_ok=True)
            copy = dest / info_.asset_name
            copy.write_bytes(zip_path.read_bytes())
            return copy

        monkeypatch.setattr(updater, "download_asset", fake_download)
        monkeypatch.setattr(updater.tempfile, "tempdir", str(tmp_path))
        spawned = {}
        monkeypatch.setattr(updater, "_spawn_detached", lambda batch, env: spawned.update(env))

        batch = updater.install_update(info, target_dir=target, exe_name="VOCIX.exe")
        assert batch.exists()
        content = batch.read_text(encoding="ascii")
        # Pfade gehören in die Umgebung, nie in den Batch
        assert str(target) not in content
        assert spawned["VOCIX_UPDATE_TARGET"] == str(target)
        assert spawned["VOCIX_UPDATE_EXE"] == "VOCIX.exe"
        assert spawned["VOCIX_UPDATE_PID"] == str(os.getpid())
        assert (Path(spawned["VOCIX_UPDATE_STAGING"]) / "marker.txt").read_text() == "ok"
        # Neben den Programmdateien, damit der Helfer nur umbenennen muss
        assert Path(spawned["VOCIX_UPDATE_STAGING"]).is_relative_to(target)

    def test_failed_extraction_leaves_nothing_behind(self, monkeypatch, tmp_path):
        broken = tmp_path / "kaputt.zip"
        broken.write_bytes(b"kein ZIP")
        target = tmp_path / "VOCIX"
        target.mkdir()
        monkeypatch.setattr(updater, "is_frozen_bundle", lambda: True)
        monkeypatch.setattr(updater, "download_asset", lambda *a, **k: broken)
        monkeypatch.setattr(updater, "_spawn_detached", lambda *a: pytest.fail("Helfer gestartet"))
        info = updater.UpdateInfo(version="9.9.9", url="", notes="", asset_url="x",
                                  sha256=hashlib.sha256(b"kein ZIP").hexdigest())
        with pytest.raises(zipfile.BadZipFile):
            updater.install_update(info, target_dir=target)
        assert list(target.iterdir()) == []


class TestFinishUpdate:
    """Aufräumen beim Start der App."""

    @pytest.fixture
    def folder(self, monkeypatch, tmp_path):
        monkeypatch.setattr(updater, "is_frozen_bundle", lambda: True)
        monkeypatch.setattr(updater, "install_dir", lambda: tmp_path)
        (tmp_path / "VOCIX.exe").touch()
        return tmp_path

    def _names(self, folder):
        return [p.name for p in folder.iterdir()]

    def test_removes_the_previous_version(self, folder):
        (folder / "update-old" / "_internal").mkdir(parents=True)
        (folder / "update-old" / "_internal" / "lib.txt").touch()
        assert updater.finish_update() is True
        assert self._names(folder) == ["VOCIX.exe"]

    def test_reports_a_failed_update(self, folder):
        (folder / "update-new").mkdir()
        assert updater.finish_update() is False
        assert self._names(folder) == ["VOCIX.exe"]

    def test_normal_start(self, folder):
        assert updater.finish_update() is None
        assert self._names(folder) == ["VOCIX.exe"]

    def test_source_run_deletes_nothing(self, folder, monkeypatch):
        monkeypatch.setattr(updater, "is_frozen_bundle", lambda: False)
        (folder / "update-old").mkdir()
        assert updater.finish_update() is None
        assert (folder / "update-old").exists()


# ---------------------------------------------------------------------------
# Helper-Batch: läuft hier wirklich, aber nur in temporären Ordnern
# ---------------------------------------------------------------------------

# Die Kopie mit dem Anhang „kaputt" stürzt ab, „laeuft" bleibt bis zum Löschen
# von update-old stehen, wie es die echte App beim Start auslöst.
_DUMMY_SOURCE = """
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
class Dummy {
    static int Main() {
        string exe = Process.GetCurrentProcess().MainModule.FileName;
        string dir = Path.GetDirectoryName(exe);
        string content = Encoding.ASCII.GetString(File.ReadAllBytes(exe));
        if (content.EndsWith("kaputt")) return 1;
        File.WriteAllText(Path.Combine(dir, "gestartet.txt"), "ok");
        for (int i = 0; i < 100 && content.EndsWith("laeuft"); i++) {
            if (!Directory.Exists(Path.Combine(dir, "update-old"))) break;
            Thread.Sleep(100);
        }
        return 0;
    }
}
"""


@pytest.fixture(scope="session")
def dummy_exe(tmp_path_factory) -> bytes:
    """Harmloser VOCIX.exe-Ersatz: schreibt gestartet.txt neben sich und endet."""
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not csc.exists():
        pytest.skip("C#-Compiler des .NET Framework fehlt")
    build = tmp_path_factory.mktemp("dummy")
    (build / "dummy.cs").write_text(_DUMMY_SOURCE, encoding="utf-8")
    subprocess.run(
        [str(csc), "/nologo", "/target:winexe", "/out:dummy.exe", "dummy.cs"],
        cwd=build, check=True, capture_output=True,
    )
    return (build / "dummy.exe").read_bytes()


def _wait_until(condition, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return bool(condition())


class _ExclusiveLock:
    """Öffnet eine Datei ohne jede Freigabe, wie ein Virenscanner es tun kann."""

    def __init__(self, path: Path):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._k32 = k32
        # GENERIC_READ, keine Freigabe, OPEN_EXISTING
        self._handle = k32.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
        if self._handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())

    def release(self) -> None:
        if self._handle is not None:
            self._k32.CloseHandle(self._handle)
            self._handle = None


class _Install:
    """Alte Installation, Release-ZIP und eigenes TEMP unterhalb eines Testordners."""

    def __init__(self, base: Path, dummy: bytes, monkeypatch, new_version: bytes = b"neu"):
        self.target = base / "Programme" / "VOCIX"
        self.temp = base / "Temp"
        self.log = self.temp / "vocix-update.log"
        self.started = self.target / "gestartet.txt"
        # Bytes hinter dem PE-Image stören den Start nicht, trennen aber alt und neu
        self.old_exe = dummy + b"alt"
        self.new_exe = dummy + new_version
        self.helpers: list[subprocess.Popen] = []

        (self.target / "_internal").mkdir(parents=True)
        (self.target / "models").mkdir()
        self.temp.mkdir()
        (self.target / "VOCIX.exe").write_bytes(self.old_exe)
        (self.target / ".env.example").write_text("alt")
        (self.target / "_internal" / "lib.txt").write_text("alt")
        (self.target / "_internal" / "verwaist.txt").write_text("gibt es in der neuen Version nicht mehr")
        (self.target / "vocix.log").write_text("log")
        (self.target / ".env").write_text("NUTZER=1")
        (self.target / "models" / "modell.bin").write_text("nutzer")

        self._zip = base / "release.zip"
        with zipfile.ZipFile(self._zip, "w") as zf:
            zf.writestr("VOCIX/VOCIX.exe", self.new_exe)
            zf.writestr("VOCIX/.env.example", "neu")
            zf.writestr("VOCIX/_internal/lib.txt", "neu")
            zf.writestr("VOCIX/_internal/sub/neu.txt", "neu")

        # Der Batch beendet diese PID hart: daher ein eigener, schon beendeter
        # Prozess. Solange das Popen-Objekt lebt, vergibt Windows die PID nicht neu.
        self._ended = subprocess.Popen([sys.executable, "-c", ""])
        self._ended.wait(30)

        real_popen = subprocess.Popen

        def recording_popen(*args, **kwargs):
            proc = real_popen(*args, **kwargs)
            self.helpers.append(proc)
            return proc

        def fake_download(info, dest, progress_cb=None):
            copy = dest / "release.zip"
            copy.write_bytes(self._zip.read_bytes())
            return copy

        monkeypatch.setenv("TEMP", str(self.temp))
        monkeypatch.setenv("TMP", str(self.temp))
        monkeypatch.setattr(updater.tempfile, "tempdir", str(self.temp))
        monkeypatch.setattr(updater, "is_frozen_bundle", lambda: True)
        monkeypatch.setattr(updater, "download_asset", fake_download)
        monkeypatch.setattr(updater.os, "getpid", lambda: self._ended.pid)
        monkeypatch.setattr(updater.subprocess, "Popen", recording_popen)

    def start_update(self) -> Path:
        info = updater.UpdateInfo(version="9.9.9", url="", notes="", asset_url="x",
                                  sha256=hashlib.sha256(self._zip.read_bytes()).hexdigest())
        return updater.install_update(info, target_dir=self.target)

    def wait(self) -> None:
        self.helpers[-1].wait(60)

    def log_text(self) -> str:
        return self.log.read_text(encoding="cp850", errors="replace") if self.log.exists() else ""

    def files(self) -> set[str]:
        return {p.relative_to(self.target).as_posix() for p in self.target.rglob("*") if p.is_file()}

    def assert_user_files_kept(self) -> None:
        assert (self.target / ".env").read_text() == "NUTZER=1"
        assert (self.target / "models" / "modell.bin").read_text() == "nutzer"
        assert (self.target / "vocix.log").read_text() == "log"

    def assert_old_version_restored(self) -> None:
        assert (self.target / "VOCIX.exe").read_bytes() == self.old_exe
        assert (self.target / ".env.example").read_text() == "alt"
        assert (self.target / "_internal" / "lib.txt").read_text() == "alt"
        assert self.files() == {
            "VOCIX.exe", ".env.example", "_internal/lib.txt", "_internal/verwaist.txt",
            ".env", "models/modell.bin", "vocix.log", "gestartet.txt"}
        # Der leere Ordner sagt der App beim Start, dass das Update gescheitert ist
        assert list((self.target / "update-new").iterdir()) == []
        assert not (self.target / "update-old").exists()
        self.assert_user_files_kept()


@pytest.mark.skipif(os.name != "nt", reason="Helper-Batch gibt es nur unter Windows")
class TestHelperBatchRun:
    @pytest.fixture
    def make_install(self, tmp_path, dummy_exe, monkeypatch):
        created: list[_Install] = []

        def make(folder: str, **kwargs) -> _Install:
            created.append(_Install(tmp_path / folder, dummy_exe, monkeypatch, **kwargs))
            return created[-1]

        yield make
        for inst in created:
            for helper in inst.helpers:
                if helper.poll() is None:
                    helper.kill()
                    helper.wait(10)

    @pytest.mark.parametrize("folder", [
        "Jens",
        "Jürgen Groß",
        "Łukasz Кириллица 山田",
        "R&D",
        "Tom & Jerry (x86)",
        "100% %PATH% wow! !PATH! it's ^ a^b",
    ])
    def test_update_succeeds(self, make_install, folder):
        inst = make_install(folder)
        batch = inst.start_update()
        inst.wait()

        assert _wait_until(inst.started.exists, 10), inst.log_text()
        assert (inst.target / "VOCIX.exe").read_bytes() == inst.new_exe
        assert (inst.target / ".env.example").read_text() == "neu"
        assert (inst.target / "_internal" / "lib.txt").read_text() == "neu"
        inst.assert_user_files_kept()
        # Nichts von der alten Version und keine Arbeitsordner, das Log bleibt
        assert inst.files() == {
            "VOCIX.exe", ".env.example", "_internal/lib.txt", "_internal/sub/neu.txt",
            ".env", "models/modell.bin", "vocix.log", "gestartet.txt"}
        assert not (inst.target / "update-new").exists()
        assert not (inst.target / "update-old").exists()
        assert list(inst.temp.glob("vocix-update-9.9.9-*")) == []
        assert not batch.exists()
        assert inst.log.exists()

    def test_retries_while_file_is_locked(self, make_install):
        """Hält noch jemand eine Datei offen, wird der Austausch wiederholt."""
        inst = make_install("Jürgen Groß")
        lock = _ExclusiveLock(inst.target / ".env.example")
        try:
            inst.start_update()
            assert _wait_until(lambda: "Versuch 1" in inst.log_text(), 20), inst.log_text()
            assert (inst.target / "VOCIX.exe").exists()
        finally:
            lock.release()
        inst.wait()

        assert _wait_until(inst.started.exists, 10), inst.log_text()
        assert (inst.target / "VOCIX.exe").read_bytes() == inst.new_exe
        assert (inst.target / ".env.example").read_text() == "neu"
        assert not (inst.target / "update-old").exists()

    @pytest.mark.parametrize("locked", ["_internal/lib.txt", ".env.example"])
    def test_locked_file_restarts_old_version(self, make_install, locked):
        """Egal, an welcher Stelle der Austausch hängen bleibt: Es gibt keinen Mischstand."""
        inst = make_install("Jürgen Groß")
        lock = _ExclusiveLock(inst.target / locked)
        try:
            batch = inst.start_update()
            inst.wait()
        finally:
            lock.release()

        assert "Update abgebrochen" in inst.log_text()
        assert _wait_until(inst.started.exists, 10), inst.log_text()
        inst.assert_old_version_restored()
        assert not batch.exists()

    def test_crash_on_first_start_brings_back_old_version(self, make_install):
        inst = make_install("Tom & Jerry (x86)", new_version=b"kaputt")
        inst.start_update()
        inst.wait()

        assert _wait_until(inst.started.exists, 10), inst.log_text()
        assert "startet nicht" in inst.log_text()
        inst.assert_old_version_restored()

    def test_old_version_is_kept_until_the_new_one_is_up(self, make_install):
        inst = make_install("Jens", new_version=b"laeuft")
        inst.start_update()
        assert _wait_until(inst.started.exists, 30), inst.log_text()
        assert (inst.target / "update-old" / "VOCIX.exe").read_bytes() == inst.old_exe

        with patch.object(updater, "install_dir", lambda: inst.target):
            assert updater.finish_update() is True
        inst.wait()
        assert (inst.target / "VOCIX.exe").read_bytes() == inst.new_exe
        assert not (inst.target / "update-old").exists()

    def test_missing_source_restarts_old_version(self, make_install, monkeypatch):
        inst = make_install("Tom & Jerry (x86)")
        real_spawn = updater._spawn_detached

        def spawn_without_source(batch, env):
            Path(env["VOCIX_UPDATE_STAGING"]).rename(inst.target.parent / "weg")
            real_spawn(batch, env)

        monkeypatch.setattr(updater, "_spawn_detached", spawn_without_source)
        inst.start_update()
        inst.wait()

        assert _wait_until(inst.started.exists, 10), inst.log_text()
        assert "Update abgebrochen" in inst.log_text()
        inst.assert_old_version_restored()
