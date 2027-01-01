"""vocix.de: Der Download führt direkt zum Installer und erklärt, wie es weitergeht."""
import html
import json
import re
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parent.parent / "docs"
DIRECT_LINK = "https://github.com/RTF22/VOCIX/releases/latest/download/VOCIX-Setup.exe"


@pytest.fixture(params=["index.html", "de/index.html"], ids=["en", "de"])
def page(request):
    return (DOCS / request.param).read_text(encoding="utf-8")


@pytest.fixture(params=["", "de/"], ids=["en", "de"])
def language(request):
    return request.param


def section(page, element_id):
    return re.search(rf'<section[^>]* id="{element_id}".*?</section>', page, re.S).group(0)


def text_of(page, key):
    inner = re.search(rf'data-i18n="{key}"[^>]*>(.*?)</(?:p|span|div|a|li)>', page, re.S).group(1)
    return html.unescape(re.sub(r"<[^>]+>", "", inner))


def test_button_downloads_the_installer_directly(page):
    links = [a for a in re.findall(r"<a\b[^>]*>", section(page, "download")) if DIRECT_LINK in a]
    assert len(links) == 1
    assert "btn-primary" in links[0]
    assert "_blank" not in links[0], "ein Download braucht keinen neuen Tab"


def test_hero_only_leads_to_the_download_section(page):
    """Die Startansicht bleibt schlicht: Hinweise zu Installer und Warnung stehen erst dort."""
    hero = section(page, "home")
    assert 'class="btn-primary" href="#download"' in hero
    assert DIRECT_LINK not in hero and "install-steps" not in hero and "nstaller" not in hero


def test_download_section_explains_the_three_steps(page):
    assert "admin" in section(page, "download").lower()
    steps = re.search(r'<ol[^>]* id="install-steps".*?</ol>', section(page, "download"), re.S).group(0)
    assert steps.count("<li") == 3


def test_existing_users_are_sent_to_the_update_in_the_tray(language):
    """Das Setup erkennt eine Kopie an einem anderen Ort nicht, sie läge danach doppelt vor."""
    page = (DOCS / language / "index.html").read_text(encoding="utf-8")
    locale = DOCS.parent / "vocix" / "locales" / ("de.json" if language else "en.json")
    menu_entry = json.loads(locale.read_text(encoding="utf-8"))["tray.check_updates"]
    assert menu_entry in text_of(page, "have_desc")
    assert page.index('data-i18n="have_desc"') < page.index('id="install-steps"'), "vor der Anleitung"


def test_scrolling_after_the_click_cannot_cancel_the_download(page):
    """Ein Seitensprung über location kann den startenden Download abbrechen."""
    script = page[page.rindex("<script>"):]
    assert "scrollIntoView" in script
    assert "location" not in script


def test_registry_claim_applies_only_to_the_zip(page):
    sentences = re.split(r"(?<=[.!?])\s", text_of(page, "feat7_desc"))
    assert all("ZIP" in s for s in sentences if "egistr" in s)


def test_other_ways_are_listed(page):
    download = section(page, "download")
    assert 'href="https://github.com/RTF22/VOCIX/releases/latest"' in download
    assert "#option-b-winget" in download and "#option-c-scoop" in download


def test_policy_page_is_complete_and_linked(language):
    url = f"https://vocix.de/{language}code-signing-policy/"
    policy = (DOCS / language / "code-signing-policy" / "index.html").read_text(encoding="utf-8")
    assert "Code signing policy" in policy and "RTF22" in policy
    assert all(name in policy for name in ("GitHub", "Hugging Face"))
    assert "SignPath" not in policy, "kein Antrag geplant, also nichts ankündigen"
    assert f'<link rel="canonical" href="{url}">' in policy
    for lang, target in (("en", ""), ("de", "de/")):
        assert f'hreflang="{lang}" href="https://vocix.de/{target}code-signing-policy/"' in policy
    assert f"<loc>{url}</loc>" in (DOCS / "sitemap.xml").read_text(encoding="utf-8")
    home = (DOCS / language / "index.html").read_text(encoding="utf-8")
    assert home.count('href="code-signing-policy/"') >= 2, "im Download-Abschnitt und im Footer"


def test_policy_page_loads_only_own_files(language):
    folder = DOCS / language / "code-signing-policy"
    policy = (folder / "index.html").read_text(encoding="utf-8")
    loaded = re.findall(r'<link rel="(?:stylesheet|icon)"[^>]* href="([^"]+)"', policy)
    assert loaded
    assert all((folder / path).resolve().is_file() for path in loaded)
    assert "<script" not in policy and "src=" not in policy


@pytest.mark.parametrize("name", ["README.md", "README.de.md"])
def test_readme_offers_the_installer_first(name):
    readme = (DOCS.parent / name).read_text(encoding="utf-8")
    options = re.findall(r"^### Option \w: (.+)$", readme, re.M)
    assert "nstaller" in options[0]
    assert [o.split()[0] for o in options[1:3]] == ["winget", "Scoop"]
    assert DIRECT_LINK in readme
    warning = next(line for line in readme.splitlines() if line.startswith("| SmartScreen"))
    assert "VOCIX-Setup.exe" in warning
