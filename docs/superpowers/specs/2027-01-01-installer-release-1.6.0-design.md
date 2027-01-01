# VOCIX 1.6.0: Installer und prominenter Download — Design

**Datum:** 2027-01-01
**Status:** freigegeben am 2027-01-01

Kennzeichnung: **[Jens]** = von Jens entschieden, **[Vorschlag]** = Festlegung des Entwurfs, bei der Durchsicht zu prüfen.

**Nachtrag vom 2027-01-01:** 1.6.0 baut auf 1.5.4 auf (PR #64, beim Entwurf noch nicht berücksichtigt). Dort lädt das Modell
schon im Hintergrund, mit Anzeige und Wiederaufnahme, und es gibt `requirements-lock.txt` und einen Test-Workflow. Ein eigener
Modell-Download entfällt deshalb. Neu in 1.6.0 sind das Fenster mit „Abbrechen“ und die Kurzanleitung. 1.6.0 kann erst nach
oder zusammen mit 1.5.4 erscheinen.

## Anlass und Ziel

Der erste Download und die erste Installation sind für Laien zu schwer **[Jens]**. Der Hero-Button auf vocix.de springt nur
zum Download-Abschnitt, der Button dort öffnet die Release-Liste von GitHub. Dort muss man die ZIP-Datei finden,
herunterladen, entpacken und darin die richtige Datei starten. Beim ersten Start lädt VOCIX rund 500 MB Sprachmodell und
zeigt dabei nur „Lade Whisper-Modell…“.

**Ziel:** Ein Klick auf vocix.de lädt `VOCIX-Setup.exe`. Nach Doppelklick, Installation und sichtbarem Modell-Download kann
der Nutzer diktieren, ohne GitHub oder ein ZIP gesehen zu haben.

### Ziele

1. Prominenter Direkt-Download eines Installers auf der Homepage, Datei liegt auf GitHub **[Jens]**.
2. Installation ohne Adminrechte, auf Deutsch und Englisch, mit sauberer Deinstallation.
3. Fortschrittsfenster mit „Abbrechen“ für den ersten Modell-Download **[Jens]**.
4. Build auf GitHub Actions, damit SignPath später signieren kann **[Jens]**.
5. Alles vorbereiten, was der Antrag bei der SignPath Foundation verlangt **[Jens]**.

### Nicht-Ziele

- Signatur in 1.6.0. SignPath verlangt, dass das Projekt schon in der zu signierenden Form veröffentlicht ist. Die Signatur
  kommt frühestens mit 1.6.1 **[Jens]**.
- Microsoft Store. Er bleibt der Ausweichweg, falls SignPath ablehnt.
- Modell im Installer mitliefern.
- Fortschrittsfenster beim späteren Modellwechsel im Tray oder in den Einstellungen.
- Tray vor dem Modell starten (Rest von #55), Umbau des Updaters (#56), CI für Pull Requests und weitere Punkte aus #59.
- Interaktives Tutorial (eigene Spec vom 2026-07-20).

### Was das Vorhaben scheitern ließe

- Der Button auf vocix.de führt zu einem 404, auch nur für Minuten.
- Bestehende ZIP-, winget- oder Scoop-Nutzer können nicht mehr aktualisieren.
- Die Deinstallation löscht Verlauf, Einstellungen oder API-Keys ohne Rückfrage.
- Die Seite verschweigt die Windows-Warnung, und Laien brechen dort ab.

## Ansätze

| Ansatz | Vorteil | Nachteil | Ergebnis |
|---|---|---|---|
| **Inno Setup**, App vollständig enthalten | Passt zum bestehenden Programmordner, kaum Änderungen an der App, GitHub-Runner bringen das Werkzeug mit | SmartScreen warnt bis zur Signatur und anfangs auch danach | **gewählt [Jens]** |
| Microsoft Store (MSIX) | Microsoft signiert, keine SmartScreen-Warnung | Schreibgeschützter Programmordner, Modelle, `.env`, Log und Updater müssten umgebaut werden, Prüfung offen, Datei nicht auf GitHub | später, falls SignPath ablehnt |
| Web-Installer, der das ZIP nachlädt | Kleine Datei | Weiterer Download, vermutlich mehr Fehlalarme bei Virenscannern | verworfen |

Für den ersten Start standen zur Wahl: Fortschritt in der App (**gewählt [Jens]**), Modell im Installer (rund 600 MB je
Release) und keine Änderung.

## Teil 1: Installer

Datei `packaging/installer/vocix.iss`, Inno Setup 6, Ausgabe `VOCIX-Setup.exe`. Der Name enthält keine Version, damit
dieser Link immer auf das neueste stabile Release zeigt:

`https://github.com/RTF22/VOCIX/releases/latest/download/VOCIX-Setup.exe`

**Installation [Vorschlag]**

- Ohne Adminrechte nach `%LOCALAPPDATA%\Programs\VOCIX`. VOCIX schreibt `models/`, `.env` und `vocix.log` in den
  Programmordner, und der In-App-Updater überschreibt ihn. Beides braucht Schreibrechte, unter „Programme“ schlüge es fehl.
- Keine Ordnerauswahl im Assistenten. Erfahrene können `/DIR=` benutzen.
- Nur 64-Bit-Windows ab Version 10.
- Deutsch bei deutschem Windows, sonst Englisch, ohne Sprachabfrage.
- Startmenü-Eintrag immer. Desktop-Symbol und „Mit Windows starten“ als Kästchen, beide nicht vorbelegt. Autostart ist eine
  Verknüpfung im Autostart-Ordner des Nutzers.
- Letzte Seite: „VOCIX jetzt starten“, vorbelegt.
- Läuft VOCIX, bitten Setup und Deinstallation darum, es zu beenden. Erkennung über den vorhandenen Mutex
  `VOCIX-SingleInstance-Mutex-v1`.
- Eine Installation über eine ältere löscht vorher `_internal`, damit keine Altdateien bleiben. `models/`, `.env`,
  `vocix.log` und die Daten in `%APPDATA%\VOCIX` bleiben erhalten.
- Feste `AppId`, die sich nie ändert. Herausgeber `RTF22`.

**Deinstallation [Vorschlag]**

- Entfernt Programm, Verknüpfungen, Sprachmodelle im Programmordner und Log. Die Modelle sind groß und jederzeit neu ladbar.
- Fragt danach: „Auch Einstellungen, Verlauf und API-Keys löschen?“ Vorbelegt ist „Nein“. Bei „Ja“ verschwinden
  `%APPDATA%\VOCIX` und `.env`. Ohne Oberfläche (`/SILENT`) bleiben sie erhalten.
- Löscht nur bekannte Namen, nie den ganzen Ordner. Ein Modellordner außerhalb des Programmordners bleibt unangetastet.

**Zusammenspiel mit dem Updater**

- Der Updater lädt weiterhin `VOCIX-v<Version>-win-x64.zip`. Sein Namensmuster ignoriert `VOCIX-Setup.exe`, auch in alten
  Versionen. Ein Test hält das fest.
- Nach einem In-App-Update stünde in „Installierte Apps“ die alte Version. VOCIX gleicht deshalb beim Start `DisplayVersion`
  im Deinstallationseintrag an, aber nur, wenn der Eintrag zum eigenen Programmordner gehört. Fehler werden geloggt und
  stören den Start nicht.

**winget und Scoop** bleiben beim ZIP. Ein Wechsel des Installertyps bräuchte eine eigene Prüfung mit bestehenden
Installationen.

**Umstieg vom ZIP:** Einstellungen und Verlauf liegen in `%APPDATA%\VOCIX` und gelten sofort weiter. `.env` und `models/`
liegen im alten Ordner. Die Release Notes erklären, dass man beide kopieren kann und den alten Ordner danach löschen darf.

Der Einstellungsdialog speichert den Log-Pfad bei jedem Speichern absolut, also mit dem alten Ordner. Ohne Korrektur schriebe
VOCIX nach dessen Löschung kein Log mehr. Deshalb: Der Standardpfad wird künftig nicht mehr gespeichert, und ein
gespeicherter Log-Pfad, dessen Ordner fehlt, fällt auf den Standard zurück **[Vorschlag]**.

## Teil 2: Erster Start

### Fortschrittsfenster

Fehlt das eingestellte Modell, lädt VOCIX es vor dem Laden mit sichtbarem Fortschritt:

```
┌─ VOCIX ─────────────────────────────────────┐
│  VOCIX wird eingerichtet                    │
│  Das Sprachmodell wird einmalig geladen.    │
│  Danach funktioniert das Diktat offline.    │
│                                             │
│  ████████████░░░░░░░░░░░░  48 %             │
│  232 von 484 MB                             │
│                              [ Abbrechen ]  │
└─────────────────────────────────────────────┘
```

Danach wechselt dasselbe Fenster zu „Modell wird vorbereitet…“ und schließlich zu **[Vorschlag]**:

```
┌─ VOCIX ─────────────────────────────────────┐
│  VOCIX ist bereit                           │
│  Klicke in ein Textfeld, halte die Taste    │
│  „Pause“ gedrückt und sprich.               │
│  Andere Taste: Symbol unten rechts neben    │
│  der Uhr → Einstellungen                    │
│                              [ Los geht’s ] │
└─────────────────────────────────────────────┘
```

Die Taste kommt aus der Konfiguration. Viele Notebooks haben keine Pause-Taste, deshalb der Hinweis auf die Einstellungen.

- **Abbrechen** und das Schließkreuz beenden VOCIX während des Downloads. Der nächste Start setzt ihn fort. Ein Satz im
  Fenster sagt das, sobald jemand abbricht. Nach dem Download entfällt der Knopf.
- Schlägt der Download fehl, schließt sich das Fenster, und die vorhandene Behandlung greift: lokales Ersatzmodell, sonst
  Fehlerdialog mit Ursache.
- Ist das Modell schon da, erscheint kein Fenster. Der Start bleibt wie bisher.
- Das Fenster läuft im Tk-Thread des Overlays und nutzt dessen Dialogstil. Texte stehen in `locales/de.json` und `en.json`.
- Das gilt auch für ZIP, winget und Scoop.

**Technik, gemessen am 2027-01-01 mit huggingface_hub 1.10.2 und dem Modell `base` (145 MB):**

| Übertragung | Fortschritt | Nach Abbruch |
|---|---|---|
| Xet (Standard) | nach dem Fortsetzen 3 s lang 0 %, dann 100 % | Anzeige beginnt bei 0 |
| HTTP (`HF_HUB_DISABLE_XET=1`) | alle 10 MB | setzt bei 42 MB fort |

VOCIX nutzt deshalb den HTTP-Weg. `faster_whisper.utils.download_model` schaltet den Fortschritt fest ab. VOCIX ruft daher
`huggingface_hub.snapshot_download` selbst auf, mit denselben Dateimustern und demselben Zielordner (`cache_dir`), damit
vorhandene Modelle weiter gefunden werden. Die Downloads laufen in Threads, die das Prozessende aufhalten können. Beim
Abbrechen muss der Prozess trotzdem innerhalb von 3 Sekunden enden.

### Startsprache [Vorschlag]

VOCIX startet heute immer auf Deutsch, auch auf einem englischen Windows. Künftig gilt beim Start ohne gespeicherte Sprache
und ohne `VOCIX_LANGUAGE`:

| Lage | Sprache |
|---|---|
| Neuer Nutzer: `%APPDATA%\VOCIX` enthält noch keine Daten | Windows-Anzeigesprache: Deutsch bei deutschem Windows, sonst Englisch |
| Bestehender Nutzer: dort liegen schon Verlauf, Statistik oder Einstellungen | Deutsch wie bisher |
| „Auf Werkseinstellungen zurücksetzen“ | Windows-Anzeigesprache |

Das Ergebnis wird sofort gespeichert. `state.json` allein taugt nicht als Merkmal, denn sie entsteht erst, wenn jemand etwas
umstellt. Ohne diese Unterscheidung spränge die Sprache bei bestehenden Nutzern um und mit ihr die Eingabesprache.

### Dateieigenschaften

`VOCIX.exe` und `VOCIX-Setup.exe` tragen Produktname „VOCIX“, Version, Herausgeber und Copyright. SignPath prüft Name und
Version. Die Version kommt aus `vocix/__init__.py`.

## Teil 3: Build und Release auf GitHub Actions

Workflow `.github/workflows/release.yml`:

- **Auslöser:** Tag `v*` (legt einen Release-Entwurf an) und manueller Start (nur Build-Artefakte, kein Release).
- **Umgebung:** `windows-2025` von GitHub, Python 3.12, Inno Setup 6.7 ist dort vorhanden.
- **Schritte:** Tag mit `vocix.__version__` vergleichen → Tests → Build in frischer Umgebung → Herkunftskontrolle der
  eingepackten Dateien wie in der bisherigen Release-Anleitung → ZIP → Installer → Installationstest → Artefakte → Entwurf.
- **Feste Paketversionen:** Eine eingecheckte Lock-Datei für den Build, erzeugt aus den Versionen, mit denen getestet wird.
  `requirements.txt` bleibt für Entwickler.
- **Installationstest:** still installieren, prüfen ob `VOCIX.exe` und der Deinstallationseintrag da sind, darüber
  installieren, still deinstallieren, prüfen ob nur Nutzerdaten übrig sind.
- **Rechte:** Der Workflow bekommt nur `contents: write`. Fremde Actions werden per Commit-SHA festgelegt.
- **Veröffentlichen** bleibt ein Handgriff: Release Notes einsetzen, Entwurf prüfen, freigeben.

Der lokale Build bleibt für Tests möglich, Releases kommen ab 1.6.0 aus dem Workflow.

**Für die spätere Signatur** gilt schon jetzt: Alle Jobs laufen auf GitHub-Servern, und die unsignierten Dateien liegen als
Artefakte vor. Später braucht es zwei Signaturschritte, erst `VOCIX.exe`, dann den daraus gebauten Installer. Diese
Schritte kommen erst mit der Zusage in den Workflow.

## Teil 4: vocix.de

Texte sind Arbeitsfassungen. Jens nimmt die Seite lokal im Browser ab, bevor sie online geht.

**Hero**

```
   [ ⬇  Für Windows herunterladen ]   [ Auf GitHub ansehen ]
   Installer · Windows 10/11 (64 Bit) · keine Adminrechte nötig
   Windows warnt beim Öffnen? So geht es weiter ↓
```

Der Hauptbutton ist der Direktlink. Die zweite Zeile darunter springt zur Anleitung. Der Button „Download“ in der Navigation
führt weiterhin zum Download-Abschnitt.

**Download-Abschnitt**

```
   VOCIX für Windows
   [ ⬇  VOCIX-Setup.exe herunterladen ]

   1  Datei öffnen
      Meldet der Browser, die Datei werde selten heruntergeladen: „Beibehalten“.
   2  Windows-Warnung bestätigen
      „Weitere Informationen“ → „Trotzdem ausführen“. Die Warnung erscheint,
      weil VOCIX noch keine digitale Signatur hat.
   3  Installieren und starten
      Beim ersten Start lädt VOCIX einmalig rund 500 MB Sprachmodell.

   Andere Wege: Portable ZIP · winget · Scoop · Quellcode
```

- Der Download funktioniert ohne JavaScript. Mit JavaScript springt die Seite nach dem Klick zusätzlich zur Anleitung.
- Die Wortlaute von Edge, Chrome und SmartScreen werden mit der Vorabversion geprüft und dann übernommen.
- Ein Satz nennt die Intelligente App-Steuerung: Ist sie aktiv, kann Windows 11 VOCIX ganz blockieren, solange die Signatur
  fehlt. Die Seite rät nicht dazu, sie abzuschalten.
- Die Texte zu „Portabel, winget & Scoop“ behaupten „keine Registry“. Das gilt künftig nur für das ZIP und wird angepasst.
- „Portable ZIP“ verlinkt auf das neueste Release, weil der ZIP-Name die Version enthält.
- Deutsche Seite wie immer über `scripts/landing_de.json` und den Generator.

**Neue Seite „Code signing policy“** (englisch und deutsch, im Footer und im Download-Abschnitt verlinkt, in der Sitemap):

- Stand der Signatur. In 1.6.0 steht dort ehrlich, dass die Dateien noch nicht signiert sind und ein Antrag geplant ist.
  Der von SignPath vorgegebene Satz erscheint erst als gültige Aussage, wenn die Zusage da ist.
- Rollen: Autor, Prüfer und Freigeber ist das GitHub-Konto `RTF22`.
- Datenübertragung der App: GitHub (Update-Prüfung bei jedem Start), Hugging Face (Modell-Download) und der vom Nutzer
  eingerichtete KI-Anbieter (Text in Business, Rage und LaTeX). Audio verlässt den Rechner nicht.

**README (DE/EN):** Der Installer wird Option A mit Direktlink, die übrigen Wege rücken nach hinten. Die Hinweise zu
SmartScreen gelten für beide Dateien.

**Auswirkung auf die Datenschutzerklärung von vocix.de:** keine. Der Browser verbindet sich weiterhin erst beim Klick mit
GitHub, es kommen keine fremden Inhalte, Cookies oder Formulare dazu.

## Reihenfolge der Veröffentlichung

Jeder Push auf `main` mit Änderungen in `docs/` geht sofort live. Der Direktlink funktioniert erst, wenn 1.6.0 mit
`VOCIX-Setup.exe` veröffentlicht ist. Daraus folgt:

1. App, Installer und Workflow auf `main`, noch ohne Änderungen an der Seite.
2. Vorabversion `v1.6.0-beta.1`. Sie ändert „latest“ nicht und erreicht keine bestehenden Nutzer. Damit prüfen wir Download,
   Warnungen, Installation, ersten Start und Deinstallation.
3. Defender und VirusTotal für EXE, Installer und ZIP.
4. Update-Tests (siehe unten).
5. `v1.6.0` veröffentlichen, Direktlink und echtes In-App-Update prüfen.
6. Seite und README nach Abnahme durch Jens veröffentlichen.
7. winget-PR und Scoop wie bisher.
8. Antrag bei SignPath stellen.

**Testumgebung [Vorschlag]:** ein neues lokales Standardkonto ohne Adminrechte auf Jens' Rechner (`VocixTest`, angelegt
am 2027-01-01). Installiert wird pro Nutzer, das Konto verhält sich also wie ein Rechner ohne VOCIX. Die englische
Oberfläche und die stille Installation prüft der Workflow auf dem englischen Windows von GitHub.

**Update-Tests vor dem Release:** Mit der Vorabversion geht das nicht, denn der Updater fragt nur stabile Releases ab.
Deshalb wird die GitHub-Antwort nachgestellt: Der Updater-Code aus v1.5.3 und aus 1.6.0 läuft mit dem echten ZIP aus dem
Workflow gegen je eine Kopie eines echten Programmordners (`install_update` nimmt Zielordner und Release-Daten entgegen).

**Wann 1.6.0 nicht erscheint [Vorschlag]:**

- Defender schlägt lokal oder bei VirusTotal an, oder insgesamt schlagen 5 oder mehr Scanner an. Dann Fehlalarm bei
  Microsoft melden und erneut prüfen.
- Ein Update-Test scheitert.
- Die SmartScreen-Warnung und eine Blockade durch die Intelligente App-Steuerung halten das Release nicht auf. Beide sind
  ohne Signatur zu erwarten und stehen auf der Seite.

**Rückzug:** Zeigt sich nach dem Release ein Fehler beim Update, wird 1.6.0 zur Vorabversion herabgestuft. Dann bietet GitHub
wieder 1.5.3 als neueste Version an. Geht die Seite schon auf 1.6.0, wird zuerst der Button auf die Release-Liste
zurückgestellt, sonst liefe er ins Leere.

Ab 1.6.0 muss jedes stabile Release `VOCIX-Setup.exe` enthalten, sonst bricht der Download auf der Seite. Der Workflow legt
ohne diese Datei keinen Entwurf an.

## Antrag bei SignPath

Die Antragstexte liefert Claude, das Formular und die Konten übernimmt Jens. Voraussetzungen und Risiken:

| Bedingung | Stand |
|---|---|
| Lizenz, öffentlicher Code, gepflegt | erfüllt |
| In der Form veröffentlicht | mit 1.6.0 |
| Deinstallation vorhanden | mit 1.6.0 |
| Build nachprüfbar auf GitHub | mit 1.6.0 |
| Code signing policy auf der Homepage | mit 1.6.0 |
| Zwei-Faktor-Anmeldung bei GitHub und SignPath | prüft Jens |
| Nachprüfbare Bekanntheit | unsicher: 3 Sterne, rund 2.200 Downloads, winget-Eintrag |
| Keine proprietären Bestandteile | unsicher: CTranslate2 enthält Intel MKL und Intel OpenMP. Wird im Antrag offen genannt |

Bei einer Ablehnung bleibt 1.6.0 voll nutzbar. Dann entscheiden wir zwischen dem Ersatz der Intel-Bibliotheken und dem Store.

## Tests und Abnahme

- [ ] Ein Klick auf den Hero-Button lädt `VOCIX-Setup.exe`, auch mit blockiertem JavaScript (Firefox mit NoScript).
- [ ] Installation im Testkonto ohne Adminrechte (deutsch) und im Workflow (englisch).
- [ ] Erster Start zeigt Fortschritt. Abbrechen beendet VOCIX in 3 Sekunden, der nächste Start setzt fort.
- [ ] Ohne Internet erscheint der bestehende Fehlerdialog mit der Ursache.
- [ ] Mit vorhandenem Modell erscheint kein Fenster.
- [ ] Englisches Windows: erster Start auf Englisch. Bestehende Nutzer, auch ohne `state.json`: Sprache unverändert.
- [ ] Log-Pfad in einem gelöschten Ordner: VOCIX schreibt das Log in den eigenen Programmordner.
- [ ] In-App-Update einer installierten Version: neue Version läuft und steht in „Installierte Apps“.
- [ ] Update von 1.5.3 (ZIP) auf 1.6.0 funktioniert, vorab nachgestellt und nach dem Release echt.
- [ ] Deinstallation mit „Nein“ erhält Einstellungen, Verlauf und `.env`, mit „Ja“ bleibt nichts übrig.
- [ ] Automatische Tests für Modell-Download, Abbruch, Startsprache, Versionsabgleich, Asset-Auswahl des Updaters und
      Links der Landingpage.

## Der Umsetzung überlassen

- Aufteilung der Module, Namen der Klassen und Übersetzungsschlüssel.
- Weg zum zuverlässigen Prozessende beim Abbrechen.
- Genaue Gestaltung im Rahmen der vorhandenen Stile von App und Seite.
- Format der Lock-Datei und Aufbau des Workflows.

## Nacharbeiten außerhalb dieses Repos

- Lokale Release-Anleitung auf den neuen Ablauf umstellen.
- Projektvorlage für neue Projekte nachziehen, nach Rückfrage bei Jens.
