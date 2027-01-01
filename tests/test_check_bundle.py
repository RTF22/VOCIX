"""Ins Windows-Paket gehören nur Dateien aus Projekt, Build-Umgebung und Windows."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_bundle", ROOT / "scripts" / "check_bundle.py")
check_bundle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_bundle)

# Ausschnitt im Format von PyInstaller: Python-Literal mit verdoppelten Backslashes
TOC = r"""([('VOCIX.exe', 'D:\\a\\VOCIX\\build\\vocix\\VOCIX.exe', 'EXECUTABLE'),
  ('python312.dll', 'C:\\Python312\\python312.dll', 'BINARY'),
  ('ucrtbase.dll', 'C:\\WINDOWS\\system32\\ucrtbase.dll', 'BINARY'),
  ("o'brien.dll", "C:\\Users\\O'Brien\\o'brien.dll", 'BINARY'),
  ('zlib.dll', 'C:\\Program Files\\Android\\jdk\\bin\\zlib.dll', 'BINARY'),
  ('x.dll', 'C:\\Python312-alt\\x.dll', 'BINARY')],)"""


def test_foreign_files_are_named():
    allowed = [r"D:\a\VOCIX", r"c:\python312", "C:/Windows/System32"]
    assert check_bundle.foreign_sources(TOC, allowed) == [
        r"C:\Users\O'Brien\o'brien.dll",
        r"C:\Program Files\Android\jdk\bin\zlib.dll",
        r"C:\Python312-alt\x.dll",
    ]


def test_exit_code(tmp_path, capsys):
    toc = tmp_path / "COLLECT-00.toc"
    toc.write_text(TOC, encoding="utf-8")
    assert check_bundle.main([str(toc)]) == 1
    assert "zlib.dll" in capsys.readouterr().out
    toc.write_text(repr([("a.py", str(ROOT / "vocix" / "main.py"), "DATA")]), encoding="utf-8")
    assert check_bundle.main([str(toc)]) == 0


def test_empty_list_is_an_error(tmp_path):
    """Sonst bestünde die Prüfung, wenn PyInstaller sein Format ändert."""
    toc = tmp_path / "COLLECT-00.toc"
    toc.write_text("[]", encoding="utf-8")
    assert check_bundle.main([str(toc)]) == 1
