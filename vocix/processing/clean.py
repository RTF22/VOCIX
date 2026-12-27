import re
from dataclasses import dataclass

from vocix import i18n
from vocix.config import Config
from vocix.processing.base import TextProcessor

# Grundsatz: Im Zweifel bleibt ein Wort stehen. Ein übrig gebliebenes Füllwort
# ist harmlos, ein gelöschtes Inhaltswort verfälscht den Text unbemerkt.
#
# Groß geschrieben sein darf nur der erste Buchstabe — Abkürzungen wie „HM“,
# „UM“ oder „ER“ sind keine Hesitationslaute.

# Hesitationslaute, die in jeder Sprache wegfallen. „hm“ nach einer Zahl
# bleibt stehen („1200 hm“ = Höhenmeter).
_LAUTE = (
    r"[Ää]+h+m*", r"[Öö]+h+m*", r"(?<!\d )[Hh]+m+", r"[Uu]m{2,}", r"[Uu]h+m+",
)
# Nur im Englischen eindeutig: „um“ ist im Deutschen Präposition. „uh huh“ (ja)
# und „uh oh“ sind Aussagen, „5 um“ kann eine Maßangabe sein.
_LAUTE_EN = (r"(?<!\d )[Uu]m", r"[Uu]h+(?! (?:huh|oh)\b)", r"[Ee]rm+")

# Ein Laut steht frei. Ausgenommen sind Teile von Wörtern und Adressen
# („uh-huh“, „hm.com“) sowie der Beginn eines Zitats.
_LAUT_VOR = r"(?<![\w'’\"“”„»«‚‘(/@-])(?<!\w\.)"
_LAUT_NACH = r"(?![\w/@]|['’.-]\w)"

# Textanfang, neue Zeile oder nach einem Satzende
_SATZANFANG = r"(^[ \t]*|[.!?…][\"“”»«'’)]*\s+)"


@dataclass(frozen=True)
class _Muster:
    """Kompilierte Muster einer Sprache, in der Reihenfolge ihrer Anwendung."""

    wort_zwischen: re.Pattern | None
    satzanfang: re.Pattern
    laut_zwischen: re.Pattern
    laut_satzende: re.Pattern
    laut: re.Pattern


def _muster(
    laute: tuple[str, ...] = (),
    *,
    satzanfang: tuple[str, ...] = (),
    zwischen_kommas: tuple[str, ...] = (),
) -> _Muster:
    """Baut die Muster einer Sprache.

    `laute` fallen überall weg. Mehrdeutige Wörter fallen nur weg, wenn Kommas
    sie vom Satz absetzen: am Satzanfang („Also, …“) oder als Einschub
    („…, halt, …“).
    """
    einzeln = f"{_LAUT_VOR}(?:{'|'.join(_LAUTE + laute)}){_LAUT_NACH}"
    folge = rf"{einzeln}(?:,?[ \t]+{einzeln})*"
    strich = r"[ \t]*[–—-](?=[ \t])"
    # „Ähm, wir …“, „Hm. Wir …“, „Äh – wir …“ — samt Satzzeichen des Lauts
    anfang = [rf"{folge}(?:[ \t]*,|[.!?…]+|{strich})?"]
    if satzanfang:
        anfang.append(rf"(?:{'|'.join(satzanfang)}),")
    return _Muster(
        wort_zwischen=(
            re.compile(rf",(?:[ \t]*(?:{'|'.join(zwischen_kommas)}),)+")
            if zwischen_kommas else None
        ),
        satzanfang=re.compile(
            rf"{_SATZANFANG}((?:(?:{'|'.join(anfang)})[ \t]*)+)(\w?)", re.MULTILINE
        ),
        # „…, äh, …“ — nur das erste Trennzeichen bleibt
        laut_zwischen=re.compile(
            rf"([,;:]|[ \t][–—-])[ \t]*{folge}(?:[ \t]*,|{strich})"
        ),
        # „…, äh.“ — nach dem Komma folgt kein Satzteil mehr
        laut_satzende=re.compile(
            rf"[ \t]*,[ \t]*{folge}(?=[ \t]*(?:[.!?…;:]|$))", re.MULTILINE
        ),
        laut=re.compile(rf"[ \t]*{folge}"),
    )


# Mehrdeutige Wörter, die hier fehlen, bleiben bewusst immer stehen:
# „genau“ und „eben“ bestätigen („Genau, das meinte ich.“), „Halt, …“ am
# Satzanfang ist ein Zuruf, und „eigentlich“, „grundsätzlich“, „quasi“,
# „sozusagen“, „irgendwie“, „im Prinzip“, „im Grunde genommen“ sowie „sagen wir
# mal“ schränken die Aussage ein („Das kostet, sagen wir mal, 500 Euro.“).
_MUSTER = {
    "de": _muster(
        # Kleines „also“ nach „…“ führt den Satz fort, es beginnt keinen neuen
        satzanfang=(r"Also", r"(?<![.!?…] )also", r"[Nn]a ?ja", r"[Tt]ja"),
        zwischen_kommas=(r"halt", r"na ?ja", r"tja"),
    ),
    # „er“ nur abgesetzt: „To er is human“, „the ER“
    "en": _muster(_LAUTE_EN, satzanfang=(r"[Ee]r",), zwischen_kommas=(r"er",)),
}
_MUSTER_SONST = _muster()


def _neuer_satzanfang(m: re.Match) -> str:
    """Vererbt die Großschreibung des entfernten Worts an das nächste."""
    vor, entfernt, buchstabe = m.groups()
    return vor + (buchstabe.upper() if entfernt[0].isupper() else buchstabe)


class CleanProcessor(TextProcessor):
    """Modus A: Saubere Transkription mit Füllwort-Entfernung."""

    def __init__(self, config: Config | None = None):
        self._config = config

    @property
    def name(self) -> str:
        return "Clean"

    def _sprache(self) -> str:
        """Sprache des Whisper-Texts — nicht die der Oberfläche.

        Wird bei jedem process() gelesen, damit ein Wechsel im Tray sofort wirkt.
        """
        if self._config is None:
            return i18n.whisper_code()
        # Die Turbo-Modelle können nicht übersetzen und liefern trotz
        # task="translate" die Eingabesprache.
        if self._config.translate_to_english and "turbo" not in self._config.whisper_model:
            return "en"
        return self._config.whisper_language

    def process(self, text: str) -> str:
        if not text.strip():
            return text

        muster = _MUSTER.get(self._sprache(), _MUSTER_SONST)

        # Mehrfache Leerzeichen normalisieren
        result = re.sub(r" {2,}", " ", text)

        # Eingeschobene Füllwörter zuerst: Ob Kommas ein Wort absetzen, zeigt nur
        # der Originaltext. In „Also ähm, …“ gehört das Komma zum Laut.
        if muster.wort_zwischen is not None:
            result = muster.wort_zwischen.sub(",", result)
        result = muster.satzanfang.sub(_neuer_satzanfang, result)
        result = muster.laut_zwischen.sub(r"\1", result)
        result = muster.laut_satzende.sub("", result)
        result = muster.laut.sub("", result)

        # Leerzeichen vor Satzzeichen entfernen (Zeilenumbrüche bleiben)
        result = re.sub(r"[ \t]+([.,;:!?])", r"\1", result)

        # Führende Kommas/Semikola am Text- und Zeilenanfang bereinigen
        result = re.sub(r"(^|\n)[ \t]*[,;:][ \t]*", r"\1", result)

        # Doppelte Kommas entfernen
        result = re.sub(r",[ \t]*,+", ",", result)

        # Satzanfänge großschreiben
        result = re.sub(r"(^|[.!?]\s+)(\w)", lambda m: m.group(1) + m.group(2).upper(), result)

        # Führende/trailing Leerzeichen pro Zeile
        result = "\n".join(line.strip() for line in result.split("\n"))

        # Sicherstellen, dass der erste Buchstabe groß ist
        if result and result[0].isalpha():
            result = result[0].upper() + result[1:]

        return result.strip()
