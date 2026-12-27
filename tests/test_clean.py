"""Tests für CleanProcessor — Füllwort-Entfernung und Satzbereinigung."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from vocix import i18n
from vocix.config import Config
from vocix.processing.business import BusinessProcessor
from vocix.processing.clean import CleanProcessor
from vocix.processing.providers import ProviderError


def _config(language: str = "de", **felder) -> Config:
    # Override explizit setzen, damit VOCIX_WHISPER_LANGUAGE nicht hineinspielt
    felder.setdefault("whisper_language_override", "")
    return Config(language=language, **felder)


@pytest.fixture
def clean():
    return CleanProcessor(_config("de"))


@pytest.fixture
def clean_en():
    return CleanProcessor(_config("en"))


@pytest.fixture
def ui_sprache():
    """Stellt die UI-Sprache nach dem Test wieder her."""
    vorher = i18n.get_language()
    yield i18n.set_language
    i18n.set_language(vorher)


def test_name(clean):
    assert clean.name == "Clean"


def test_empty_string(clean):
    assert clean.process("") == ""


def test_whitespace_only(clean):
    # Input nur aus Whitespace → TextProcessor.process gibt Text unverändert zurück
    # (early-return, bevor Normalisierung greift)
    assert clean.process("   ") == "   "


def test_removes_single_filler(clean):
    assert clean.process("Ich ähm denke das ist gut.") == "Ich denke das ist gut."


def test_removes_multiple_fillers(clean):
    # Laute und abgesetzte Füllwörter raus, Satzanfang groß, keine Doppel-Leerzeichen
    result = clean.process("Also, äh, ich denke, halt, das ist ähm gut.")
    assert result == "Ich denke, das ist gut."


def test_keeps_ambiguous_words_without_commas(clean):
    # Ohne Kommas ist nicht erkennbar, ob „also“ und „halt“ Füllwörter sind
    result = clean.process("Also äh ich denke halt sozusagen das ist gut.")
    assert result == "Also ich denke halt sozusagen das ist gut."


def test_keeps_hedging_phrase(clean):
    # „im Grunde genommen“ schränkt die Aussage ein, „korrekt“ allein sagt mehr
    text = "Das ist im Grunde genommen korrekt."
    assert clean.process(text) == text


def test_removes_two_word_filler(clean):
    assert clean.process("Na ja, das ist korrekt.") == "Das ist korrekt."


def test_capitalises_first_letter(clean):
    assert clean.process("äh das ist gut.") == "Das ist gut."


def test_capitalises_after_punctuation(clean):
    assert clean.process("das ist gut. das auch.") == "Das ist gut. Das auch."


def test_strips_leading_comma(clean):
    # Füllwort vor dem eigentlichen Satz hinterlässt führendes Komma
    assert clean.process("Also, das ist gut.") == "Das ist gut."


def test_collapses_double_commas(clean):
    assert clean.process("Das ist, halt, gut.") == "Das ist, gut."


def test_no_space_before_punctuation(clean):
    assert clean.process("Das ist gut , oder ?") == "Das ist gut, oder?"


def test_preserves_newlines(clean):
    result = clean.process("Erste Zeile.\nZweite Zeile.")
    assert "\n" in result
    assert result.count("\n") == 1


@pytest.mark.parametrize("text", ["Äh, hm, öhm.", "Ähm.", "Hm... äh.", "Hmm?"])
def test_only_sounds_leaves_nothing(clean, text):
    # Kein Satzzeichen-Gerüst übrig lassen: Die Pipeline meldet dann „kein
    # Ergebnis“, statt einen einzelnen Punkt einzufügen.
    assert clean.process(text) == ""


def test_preserves_content_words(clean):
    text = "Der Vertrag wird morgen unterzeichnet."
    # Keine Füller im Satz, soll unverändert durchgehen (modulo Satzanfang)
    assert clean.process(text) == text


# --- Issue #44: bedeutungstragende Wörter bleiben stehen --------------------

@pytest.mark.parametrize("text", [
    # Fälle aus dem Issue
    "Wir treffen uns um 10 Uhr.",
    "Es geht um das Projekt, um Zeit zu sparen.",
    "Halt den Termin genau ein.",
    "Das ist eben nicht so.",
    # um
    "Um ehrlich zu sein, kümmere ich mich darum.",
    "Er kam, um zu helfen, und bat um Ruhe.",
    # genau
    "Genau, das meinte ich.",
    "Ich weiß genau, was du meinst.",
    "Es sind genau drei Stück.",
    # eben
    "Eben, das sage ich doch.",
    "Er war eben noch hier.",
    "Die Fläche muss eben sein.",
    # halt
    "Halt, das ist die falsche Tür!",
    "Das ist halt so.",
    "Der Zug macht in Fulda halt.",
    # also
    "Ich denke, also bin ich.",
    "Es regnet, also bleiben wir hier.",
    "Er ist also doch gekommen.",
    # eigentlich, grundsätzlich
    "Eigentlich wollte ich kündigen.",
    "Eigentlich, äh, wollte ich absagen.",
    "Das ist eigentlich verboten, aber üblich.",
    "Was willst du eigentlich?",
    "Grundsätzlich ja, aber nicht heute.",
    "Das ist grundsätzlich möglich.",
    # sozusagen, quasi, irgendwie
    "Er ist sozusagen der Chef.",
    "Wir sind quasi fertig.",
    "Wir müssen das irgendwie lösen.",
    # naja, tja
    "Das Essen war naja.",
    # Phrasen
    "Im Grunde genommen haben wir verloren.",
    "Im Prinzip ja, nur nicht sofort.",
    "Das kostet, sagen wir mal, 500 Euro.",
    "Sagen wir mal, du hättest recht.",
    "Dann sag ich mal Danke.",
    "Ja also ich komme mit.",
    # Pronomen und Höhenmeter
    "Morgen kommt er, er bringt Kuchen mit.",
    "Die Tour hat 1200 hm.",
])
def test_german_content_words_survive(clean, text):
    erwartet = text.replace(", äh,", ",")
    assert clean.process(text) == erwartet


@pytest.mark.parametrize("text", [
    "I also want to thank you.",
    "Also, please send me the report.",
    "He is tall, also, he is strong.",
    "We had to halt production.",
    "The troops came to a halt.",
    "The quasi static case is simpler.",
    "She was taken to the ER last night.",
    "ER, ICU and surgery are full.",
    "The wards are ICU, ER, and surgery.",
    "To er is human.",
    "He studied at UM in Ann Arbor.",
    "HM Treasury published the report.",
    "Uh-huh, that works for me.",
    "Uh huh, that works for me.",
    "Uh-oh, the server is down.",
    "The album is great, hum along.",
    "Please open hm.com and www.um.edu.",
    'He said "um" three times.',
    "Tell me what you mean by that.",
    "Well, I like it, you know.",
    "The ERM software is new.",
])
def test_english_content_words_survive(clean_en, text):
    assert clean_en.process(text) == text


# --- Hesitationslaute -------------------------------------------------------

@pytest.mark.parametrize("laut", [
    "äh", "ähh", "ähhh", "ääh", "ähm", "ähhm", "ähmm", "öh", "öhm", "hm", "hmm",
    "hmmm", "umm", "ummm", "uhm",
])
@pytest.mark.parametrize("sprache", ["de", "en", "fr"])
def test_sounds_removed_in_every_language(laut, sprache):
    proc = CleanProcessor(_config(sprache))
    gross = laut[0].upper() + laut[1:]
    assert proc.process(f"Alpha {laut} beta.") == "Alpha beta."
    assert proc.process(f"Alpha, {laut}, beta.") == "Alpha, beta."
    assert proc.process(f"{gross}, alpha beta.") == "Alpha beta."


@pytest.mark.parametrize("text, erwartet", [
    ("I um think uh this works.", "I think this works."),
    ("Um, I think so.", "I think so."),
    ("We need, uh, more time.", "We need, more time."),
    ("I need, er, two of them.", "I need, two of them."),
    ("Er, can you repeat that?", "Can you repeat that?"),
    ("It is erm difficult.", "It is difficult."),
    ("I, um, er, also want that.", "I, also want that."),
])
def test_english_sounds(clean_en, text, erwartet):
    assert clean_en.process(text) == erwartet


# --- Mehrdeutige Wörter in eindeutiger Stellung ------------------------------

@pytest.mark.parametrize("text, erwartet", [
    ("Also, wir fangen an.", "Wir fangen an."),
    ("Das passt. Also, wir fangen an.", "Das passt. Wir fangen an."),
    ("Naja, das war nichts.", "Das war nichts."),
    ("Tja, das war es.", "Das war es."),
    ("Also, naja, ich weiß nicht.", "Ich weiß nicht."),
    ("Ähm, also, ich weiß nicht.", "Ich weiß nicht."),
    ("Das ist, halt, schwierig.", "Das ist, schwierig."),
    ("Es war, naja, nicht so gut.", "Es war, nicht so gut."),
    ("Und dann, tja, war es weg.", "Und dann, war es weg."),
])
def test_german_fillers_in_safe_position(clean, text, erwartet):
    assert clean.process(text) == erwartet


@pytest.mark.parametrize("text, erwartet", [
    ("Also ähm, bleiben wir dabei.", "Also, bleiben wir dabei."),
    ("Wir machen, halt äh, das Beste.", "Wir machen, halt, das Beste."),
])
def test_comma_of_a_sound_does_not_set_off_the_word(clean, text, erwartet):
    # Das Komma gehört zum Laut, nicht zu „also“ oder „halt“
    assert clean.process(text) == erwartet


def test_lowercase_also_after_ellipsis_stays(clean):
    # Kleingeschrieben führt „also“ den Satz fort und erläutert
    result = clean.process("Die Rechnung... also, die vom Mai, fehlt.")
    assert result == "Die Rechnung... Also, die vom Mai, fehlt."


# --- Folgen für Satzzeichen, Großschreibung und Zeilen -----------------------

@pytest.mark.parametrize("text, erwartet", [
    ("Das ist gut. Ähm, dann gehen wir.", "Das ist gut. Dann gehen wir."),
    ("Das ist gut. Hm. Dann gehen wir.", "Das ist gut. Dann gehen wir."),
    ("Ähm... ich denke schon.", "Ich denke schon."),
    ("Das war es, äh.", "Das war es."),
    ("Das war es, ähm", "Das war es"),
    ("Kommst du, hm?", "Kommst du?"),
    ("Erstens: äh, wir gehen.", "Erstens: wir gehen."),
    ("Ich, äh, ähm, gehe.", "Ich, gehe."),
    ("Ich – äh – gehe.", "Ich – gehe."),
    ("Wenn du kommst äh, gehen wir.", "Wenn du kommst, gehen wir."),
    ("Titel\n\nÄhm, zweiter Absatz.", "Titel\n\nZweiter Absatz."),
    ("Liste\näh milch\nAlso, brot", "Liste\nmilch\nBrot"),
    ("Erste Zeile, ähm\nZweite Zeile.", "Erste Zeile\nZweite Zeile."),
])
def test_cleanup_after_removal(clean, text, erwartet):
    assert clean.process(text) == erwartet


# --- Welche Sprache zählt ----------------------------------------------------

def test_filter_follows_live_language_change():
    cfg = _config("de")
    proc = CleanProcessor(cfg)
    assert proc.process("Bitte um Ruhe.") == "Bitte um Ruhe."
    cfg.language = "en"
    assert proc.process("Give um me a call.") == "Give me a call."


def test_whisper_language_override_beats_ui_language():
    proc = CleanProcessor(_config("en", whisper_language_override="de"))
    assert proc.process("Wir treffen uns um 10 Uhr.") == "Wir treffen uns um 10 Uhr."


def test_translation_uses_english_list():
    proc = CleanProcessor(_config("de", translate_to_english=True))
    assert proc.process("Also, I um need this.") == "Also, I need this."


def test_turbo_model_ignores_translation():
    # large-v3-turbo kann nicht übersetzen und liefert die Eingabesprache
    proc = CleanProcessor(_config("de", translate_to_english=True,
                                  whisper_model="large-v3-turbo"))
    assert proc.process("Wir treffen uns um 10 Uhr.") == "Wir treffen uns um 10 Uhr."


def test_language_without_list_removes_only_sounds():
    # „um“ ist portugiesisch „ein“
    proc = CleanProcessor(_config("pt"))
    assert proc.process("Quero um café, hmm, por favor.") == "Quero um café, por favor."


def test_without_config_follows_ui_language(ui_sprache):
    proc = CleanProcessor()
    ui_sprache("de")
    assert proc.process("Bitte um Ruhe.") == "Bitte um Ruhe."
    ui_sprache("en")
    assert proc.process("Give um me a call.") == "Give me a call."


@pytest.mark.parametrize("sprache, text, erwartet", [
    ("de", "Wir treffen uns äh um 10 Uhr.", "Wir treffen uns um 10 Uhr."),
    ("en", "I um also want this.", "I also want this."),
])
def test_llm_fallback_uses_configured_language(sprache, text, erwartet):
    proc = BusinessProcessor(_config(sprache))
    with patch("vocix.processing.llm_backed.build_provider",
               side_effect=ProviderError("offline")):
        assert proc.process(text) == erwartet
