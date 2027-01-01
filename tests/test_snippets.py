"""Tests für die Snippet-Expansion."""
from __future__ import annotations

import json
import os

import pytest

from vocix import i18n
from vocix.snippets import SnippetExpander, SnippetsFileError


@pytest.fixture
def snippets_path(tmp_path):
    return tmp_path / "snippets.json"


def write_snippets(path, mapping):
    path.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("language, signature", [
    ("de", "Mit freundlichen Grüßen\nIhr Name"), ("en", "Kind regards\nYour name")])
def test_default_file_has_neutral_text_in_ui_language(snippets_path, language, signature):
    previous = i18n.get_language()
    i18n.set_language(language)
    try:
        s = SnippetExpander(path=snippets_path)
    finally:
        i18n.set_language(previous)
    assert json.loads(snippets_path.read_text(encoding="utf-8"))["/sig"] == signature
    assert s.expand("/sig") == signature


def test_basic_expansion(snippets_path):
    write_snippets(snippets_path, {"/sig": "Signatur"})
    s = SnippetExpander(path=snippets_path)
    assert s.expand("Hallo /sig") == "Hallo Signatur"


def test_expansion_in_middle_of_text(snippets_path):
    write_snippets(snippets_path, {"/adr": "Adresse"})
    s = SnippetExpander(path=snippets_path)
    assert s.expand("siehe /adr unten") == "siehe Adresse unten"


def test_case_insensitive(snippets_path):
    write_snippets(snippets_path, {"/sig": "Sig"})
    s = SnippetExpander(path=snippets_path)
    assert s.expand("/SIG /Sig /sig") == "Sig Sig Sig"


def test_no_match_inside_word(snippets_path):
    write_snippets(snippets_path, {"/sig": "Sig"})
    s = SnippetExpander(path=snippets_path)
    # /sig ist Teil eines längeren Tokens — kein Match
    assert s.expand("test/sigplus") == "test/sigplus"


def test_longer_key_wins(snippets_path):
    write_snippets(snippets_path, {"/sig": "kurz", "/sigplus": "lang"})
    s = SnippetExpander(path=snippets_path)
    assert s.expand("/sigplus und /sig") == "lang und kurz"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_encodings_of_windows_editors_are_read(snippets_path, encoding):
    snippets_path.write_text(json.dumps({"/gruß": "Schöne Grüße"}, ensure_ascii=False), encoding=encoding)
    assert SnippetExpander(path=snippets_path).expand("/gruß") == "Schöne Grüße"


@pytest.mark.parametrize("text", [
    "Der Schrägstrich Name ist falsch.", "Use a slash command here.", "Schrägstrich sigma", "und/oder"])
def test_text_without_matching_snippet_is_unchanged(snippets_path, text):
    write_snippets(snippets_path, {"/sig": "Signatur"})
    assert SnippetExpander(path=snippets_path).expand(text) == text


def test_expand_with_dictated_slash(snippets_path):
    write_snippets(snippets_path, {"/sig": "Signatur"})
    s = SnippetExpander(path=snippets_path)
    assert s.expand("Hallo Schrägstrich sig") == "Hallo Signatur"
    assert s.expand("Hallo Slash Sig.") == "Hallo Signatur."


def test_hot_reload(snippets_path):
    write_snippets(snippets_path, {"/sig": "alt"})
    s = SnippetExpander(path=snippets_path)
    assert s.expand("/sig") == "alt"
    # Datei ändern — mtime muss sich unterscheiden, daher kleines Sleep oder explicit set
    import time
    time.sleep(0.05)
    write_snippets(snippets_path, {"/sig": "neu"})
    os.utime(snippets_path, None)
    assert s.expand("/sig") == "neu"


def _replace(path, content: str) -> None:
    """Neuer Inhalt mit sicher anderem Änderungsdatum."""
    stamp = path.stat().st_mtime + 10
    path.write_text(content, encoding="utf-8")
    os.utime(path, (stamp, stamp))


@pytest.mark.parametrize("content", ["kaputt", '{"/sig": "x",}', "[1, 2]", ""])
def test_broken_file_is_reported_once_per_change(snippets_path, content):
    """Der Start gelingt, gemeldet wird beim Diktat, und zwar nicht bei jedem."""
    snippets_path.write_text(content, encoding="utf-8")
    s = SnippetExpander(path=snippets_path)
    with pytest.raises(SnippetsFileError):
        s.reload()
    s.reload()
    assert s.expand("/sig") == "/sig"

    _replace(snippets_path, '{"/sig": "Signatur"}')
    assert s.expand("/sig") == "Signatur"


def test_last_good_snippets_stay_active_after_a_typo(snippets_path):
    write_snippets(snippets_path, {"/sig": "Signatur"})
    s = SnippetExpander(path=snippets_path)
    s.reload()
    _replace(snippets_path, '{"/sig": "Neu"')
    with pytest.raises(SnippetsFileError):
        s.reload()
    assert s.expand("/sig") == "Signatur"


def test_empty_text_passthrough(snippets_path):
    write_snippets(snippets_path, {"/sig": "Sig"})
    s = SnippetExpander(path=snippets_path)
    assert s.expand("") == ""
