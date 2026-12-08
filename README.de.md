<p align="center"><img src="assets/banner.png" alt="RipNamer – Blu-ray- und DVD-Rips automatisch umbenennen" width="800"></p>

# RipNamer

**Erkennt Serienfolgen in MKV-Dateien anhand ihrer Untertitel und benennt sie automatisch um.**

MKV-Dateien von Discs (z. B. aus MakeMKV) heißen oft `title_t00.mkv`, `title_t01.mkv` … – meist in falscher Reihenfolge,
gemischt mit „Alle abspielen“-Titeln, Trailern und Dutzenden Schnipseln. RipNamer liest die Untertitelspur jeder
Datei, vergleicht sie mit heruntergeladenen Untertiteln der Staffel und benennt jede Folge so, wie Jellyfin, Plex und Kodi
es erwarten:

```
CD1/title_t03.mkv   →   The Big Bang Theory - S07E05 - The Workplace Proximity.mkv
CD1/title_t11.mkv   →   extras/CD1/Staffel 7 - Extras 01.mkv
```

🇬🇧 English version: [README.md](README.md) · 📝 Änderungen: [CHANGELOG.de.md](CHANGELOG.de.md)

---

## Funktionen

- **Erkennung über die Untertitel** – egal, in welcher Reihenfolge die Folgen auf der Disc liegen
- **DVD- (VobSub) und Blu-ray-Untertitel (PGS)** per Texterkennung (Tesseract), Text-Untertitel direkt
- **Schnell-Modus** – liest nur die ersten 3 Minuten jeder Datei (ffmpeg); die ganze Datei nur, wenn das Ergebnis unklar ist
- **Folgenliste, Titel und Laufzeiten von TMDB**; Suche per Name, IMDb-Link oder IMDb-ID
- **Vier Untertitel-Quellen** nacheinander: SubDL (ganze Staffeln), Gestdown/Addic7ed (ohne Konto), SubSource, OpenSubtitles. Geladene Untertitel werden gespeichert – jede Staffel wird nur einmal heruntergeladen
- **Unterordner pro Disc** (`Staffel 8/CD1`, `Staffel 8/CD2` …) werden mitgescannt, Folgen landen im Staffelordner
- **Extras** („Alle abspielen“, kurze Clips, Dateien ohne Untertitel) wandern nach `extras/CD1`, `extras/CD2` … und heißen `Staffel 8 - Extras 01.mkv`, `… 02` … (Muster einstellbar, die Nummerierung zählt hinter vorhandenen Extras weiter) – nichts geht verloren
- **Prüfen vor dem Umbenennen**: Genauigkeit pro Datei, Datei im Video-Player abspielen, Folge auf IMDb öffnen, Zuordnung korrigieren, Liste sortieren
- **Rückgängig** – jede Umbenennung wird protokolliert und lässt sich umkehren (auch getauschte Namen)
- **Sortierte Serien prüfen** (Reiter *Prüfen*) – liest alle Staffeln einer schon sortierten Serie und meldet nur, was nicht passt: „S03E04 ist eigentlich Folge 6“, vertauschte oder doppelte Folgen, fehlende Folgen, Folgennummern, die es laut TMDB nicht gibt. Falsche Namen lassen sich mit einem Klick korrigieren
- **Zeituhr** – Laufzeit des Scans live, dazu die Dauer jedes Schritts (Folgenliste, Vergleichs-Untertitel, Dateien untersuchen, Lesen & Texterkennung, Zuordnen, Umbenennen) und die Lesezeit pro Datei
- **Oberfläche im Browser, auf Deutsch** (oben rechts auf Englisch umschaltbar), Einstellungsseite mit Verbindungstests, Setup-Seite, die alle nötigen Programme prüft
- **Doppelfolgen** – eine doppelt lange Datei mit zwei Folgen heißt `S07E23-E24 - Titel A & Titel B.mkv`, so zählt Jellyfin beide Folgen. „Alle abspielen“-Titel, deren Folgen schon einzeln da sind, landen weiter bei den Extras. Im Reiter *Prüfen* gibt es denselben Vorschlag für schon sortierte Doppelfolgen
- **Specials** – Extras werden mit den Specials (Staffel 0) bei TMDB verglichen; Treffer heißen `S00E05 - Titel.mkv` und bleiben im Staffelordner, zu dem sie gehören (Jellyfin zeigt sie trotzdem unter „Specials“); mit `specials_ordner = season00` kommen sie stattdessen in einen Ordner `Season 00`
- **Namensschema** – mit oder ohne Folgentitel, auf Wunsch mit dem Jahr der Serie (`Scrubs (2001) - S01E01 - My First Day.mkv`). Im Reiter *Prüfen* lassen sich alle Dateinamen einer Serie auf einmal vereinheitlichen
- **Serienordner für Jellyfin** – *Bibliothek* → „Serienordner benennen“ benennt Ordner in `Name (Jahr) [tmdbid-123]` um, damit Jellyfin jede Serie sicher findet, auch nach einem Neuaufsetzen (Rückgängig möglich)
- **Falsche Vergleichs-Untertitel werden erkannt** – gehört ein heruntergeladener Untertitel in Wirklichkeit zu einer anderen Folge, wird er verworfen und bei einer anderen Quelle neu geholt
- **Warteschlange** – mehrere Staffeln hinzufügen und nacheinander erkennen lassen (z. B. über Nacht). Auf Wunsch werden sichere Treffer gleich umbenannt, sodass für dich nur die unsicheren übrig bleiben
- **Schneller** – mehrere Dateien werden gleichzeitig gelesen (Einstellung `parallel`, Standard 3)
- **Zwischenspeicher leeren** – je ein Knopf für heruntergeladene Untertitel und erkannte Texte (Reiter Einstellungen), praktisch zur Fehlersuche
- **🎬 Filme (BETA, ungetestet)** – eigener Reiter: findet den Hauptfilm einer Disc über die TMDB-Laufzeit (und Untertitel, wenn mehrere Titel passen), benennt ihn `Titel (Jahr) [tmdbid-X]` für Jellyfin und schiebt den Rest nach `extras/`. Work in Progress, auf eigene Gefahr
- **Untertitel als .srt** – die von der Disc gelesenen Untertitel werden als `… - S01E01 - Titel.en.srt` per Knopf **📝 .srt erstellen** neben die Folge gelegt, so zeigt Jellyfin Text-Untertitel, statt Bild-Untertitel ins Bild einzubrennen. Dateien, die der Scan ohnehin ganz gelesen hat, bekommen ihre .srt automatisch (Einstellung `srt_speichern`). Untertitel neben einer umbenannten Datei wandern mit
- **Kontrolle mit TheDiscDB** – das Ergebnis wird mit [TheDiscDB](https://thediscdb.com) verglichen (welcher Disc-Titel welche Folge ist); Abweichungen werden „unsicher“ markiert (Einstellung `discdb`, kein Konto nötig)
- **Windows-Paket** – jedes Release enthält ein fertiges Paket: `RipNamer.exe` öffnet sich im eigenen Fenster (keine Konsole), FFmpeg, MKVToolNix und Tesseract sind dabei – nichts weiter zu installieren
- **Portabel** – alles (Einstellungen, Zwischenspeicher, Protokolle) liegt im Programmordner. Ordner löschen, und alles ist weg
- API-Schlüssel und Passwort werden **mit dem Windows-Datenschutz (DPAPI) verschlüsselt** (abschaltbar)

## Was ist anders als bei anderen Programmen?

Das bekannteste ähnliche Projekt ist [MKV Episode Matcher](https://github.com/Jsakkos/mkv-episode-matcher), das vor allem mit Spracherkennung (Whisper) arbeitet. RipNamer geht einen schlankeren Weg:

- **Kein KI-Modell, keine Grafikkarte nötig** – liest die Untertitel, die schon auf der Disc sind (Texterkennung für DVD- und Blu-ray-Bilduntertitel)
- **Vier Untertitel-Quellen** (SubDL, Gestdown/Addic7ed, SubSource, OpenSubtitles) statt einer – weniger Ärger mit Tageslimits
- **Gemacht für die rohe MakeMKV-Ausgabe**: Disc-Unterordner (`CD1`, `CD2` …), „Alle abspielen“-Titel und kurze Clips werden erkannt und nach `extras/` verschoben
- **Prüfen, korrigieren und rückgängig machen** – jede Umbenennung in einer Browser-Oberfläche (Deutsch und Englisch)
- **Portabel** – ein Ordner, nichts wird ins Benutzerprofil installiert

## So funktioniert es

1. Folgenliste (Nummern, Titel, Laufzeiten) von TMDB holen.
2. Vergleichs-Untertitel der Staffel laden (SubDL → Gestdown → SubSource → OpenSubtitles; jede Quelle lädt nur, was noch fehlt).
3. Für jede MKV: Untertitelspur in der gewählten Sprache wählen, herausholen (ffmpeg für die ersten Minuten, MKVToolNix für die ganze Datei), Untertitelbilder dekodieren und per Texterkennung lesen.
4. Erkannten Text mit jedem Vergleichs-Untertitel abgleichen (gewichtete Wortpaare – Sätze, die in jeder Folge vorkommen, zählen kaum) und jede Datei genau einer Folge zuordnen.
5. Dateien, die viel kürzer oder länger als eine Folge sind (Laufzeit von TMDB), oder gar keine Untertitel haben, werden Extras. Bleiben genau eine Datei und eine Folge ohne Vergleichs-Untertitel übrig, gehören sie *per Ausschluss* zusammen.
6. Du prüfst das Ergebnis und klickst **Alle umbenennen**.

Eine echte Staffel (24 DVD-Folgen über das Netzwerk) dauert im Schnell-Modus etwa 80 Sekunden.

## Voraussetzungen

| Programm | Wofür | Download |
|---|---|---|
| Python 3.9+ | führt das Programm aus | [python.org](https://www.python.org/downloads/) – **„Add python.exe to PATH“** anhaken |
| Python-Pakete | Internetzugriff, Bildbearbeitung | `pip install -r requirements.txt` |
| MKVToolNix | liest Spuren und Untertitel | [mkvtoolnix.download](https://mkvtoolnix.download/downloads.html) oder `winget install MoritzBunkus.MKVToolNix` |
| Tesseract-OCR | Texterkennung | [Windows-Installer (UB Mannheim)](https://github.com/UB-Mannheim/tesseract/wiki) – Englisch ist dabei |
| ffmpeg *(optional)* | Schnell-Modus | `winget install Gyan.FFmpeg` |
| VLC *(optional)* | Knopf „▶ Abspielen“ | `winget install VideoLAN.VLC` |

Der Reiter **Setup** in der Oberfläche prüft das alles und zeigt Download-Links und Befehle (im Windows-Paket erscheint er nur, wenn eines der mitgelieferten Programme fehlt).

Entwickelt und getestet unter Windows. Der Programmkern läuft auch unter Linux/macOS (Pfade in den Einstellungen anpassen; die Verschlüsselung gibt es nur unter Windows).

## API-Schlüssel (kostenlos)

| Dienst | Pflicht | Wo |
|---|---|---|
| TMDB | **ja** | [themoviedb.org → Einstellungen → API](https://www.themoviedb.org/settings/api) – API-Schlüssel oder Lese-Token |
| SubDL | empfohlen | [subdl.com/panel/api](https://subdl.com/panel/api) |
| SubSource | optional | [subsource.net/api](https://subsource.net/api) |
| OpenSubtitles | empfohlen | [opensubtitles.com/consumers](https://www.opensubtitles.com/consumers) – dazu Benutzername/Passwort (20 statt 5 Downloads am Tag) |
| Gestdown | – | braucht kein Konto |

Im Reiter **Einstellungen** eintragen und **Verbindung testen** drücken – die Tests laden nie Untertitel herunter und verbrauchen kein Kontingent.

## Installation

**Am einfachsten: das Windows-Paket.** `RipNamer-…-windows.zip` vom [neuesten Release](../../releases/latest) herunterladen, in einen beliebigen Ordner entpacken und `RipNamer.exe` doppelklicken. Ab 1.13 muss nichts weiter installiert werden: Python, FFmpeg, MKVToolNix und Tesseract (Englisch + Deutsch) sind dabei, das Fenster nutzt WebView2 aus Windows 10/11. Einstellungen und Daten liegen neben der EXE. Lizenzen der mitgelieferten Programme: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

**Oder direkt aus dem Quellcode:**

1. Dieses Projekt in einen beliebigen Ordner herunterladen, z. B. `C:\Tools\RipNamer`.
2. Python installieren, dann in diesem Ordner `pip install -r requirements.txt` ausführen.
3. MKVToolNix, Tesseract und (empfohlen) ffmpeg installieren.
4. **`RipNamer.bat`** doppelklicken (oder `python app.py`). Die Oberfläche öffnet sich im Browser unter `http://127.0.0.1:8765`.
5. Im Reiter **Einstellungen** die API-Schlüssel eintragen. Der Reiter **Setup** zeigt, ob alles installiert ist.

## Benutzung

1. **Serie** – per Name, IMDb-Link oder IMDb-ID suchen und anklicken.
2. **Staffel** – bei jeder Staffel steht die Anzahl der Folgen. Die Staffel wird nie automatisch übernommen: Passt der Ordnername zu einer Staffel, ist sie nur gestrichelt markiert und muss angeklickt werden.
3. **Ordner** – Pfad des Staffelordners eintippen (Netzwerkpfade wie `\\SERVER\Medien\Serie\Season 8` gehen) oder *Durchsuchen …*. Unterordner wie `CD1`, `CD2` werden mitgefunden, ein vorhandener `extras`-Ordner wird übersprungen. Serie und Staffel werden aus dem Ordnernamen vorgeschlagen. Bei einem anderen Ordner muss die Staffel neu gewählt werden.
4. **Scan starten** – der Fortschritt läuft live mit. Danach siehst du pro Datei: erkannte Folge, Genauigkeit, Status, neuen Namen, **▶ Abspielen** und **IMDb ↗**. Liste sortieren, Extras ausblenden oder jede Zuordnung über die Auswahlliste ändern.
5. **Alle umbenennen** – Folgen kommen in den Staffelordner, Extras als `Staffel 8 - Extras 01.mkv` … nach `extras/<CD-Ordner>/`, leere CD-Ordner werden entfernt. **Rückgängig** stellt alles wieder her.

### Sortierte Serie prüfen (Reiter *Prüfen*)

1. **Serienordner** wählen – den Ordner der Serie mit `Season 1`, `Season 2` … darin (Netzwerkpfade gehen). Staffel und Folge kommen aus den Dateinamen (`S03E04`, auch Doppelfolgen wie `S01E01-E02`). Staffeln, die nicht geprüft werden sollen, einfach anklicken. Extras-Ordner werden übersprungen.
2. **Serie** – wird aus dem Ordnernamen gesucht, einmal anklicken.
3. **Prüfung starten** – liest pro Datei die ersten Minuten der Untertitel (wie beim Umbenennen) und vergleicht mit allen Folgen der Staffel. Läuft im Hintergrund, kann abgebrochen werden.

Angezeigt werden nur Dateien, die **nicht** passen: **falsch** (der Inhalt ist eindeutig eine andere Folge – mit Vorschlag für den richtigen Namen), **unsicher**, **doppelt**, **gibt es nicht** (Folgennummer laut TMDB nicht vorhanden), **nicht prüfbar** (keine Untertitel in der Datei oder kein Vergleichs-Untertitel). Dazu pro Staffel die fehlenden Folgen. **TMDB zählt anders**: Zählt TMDB eine Doppelfolge als eine Folge (z. B. Scrubs „My Finale“ = nur E18, bei IMDb E18 + E19), sucht das Programm trotzdem Vergleichs-Untertitel für E19 und meldet die Datei nicht als Fehler, sondern nur als Hinweis. **✓ Passt so** merkt sich eine Datei als korrekt (`data/check_exceptions.json`, gilt solange die Datei unverändert bleibt) – sie wird dann nicht mehr gemeldet. **Aktion per Häkchen**: Korrekturvorschläge und eindeutige Duplikate sind vorab angehakt, **✓ Fertig** erledigt alles in einem Durchgang (ein Rückgängig für alles). **🗑 Aussortieren** (bei doppelten Dateien) verschiebt die Datei nach `_aussortiert/` im Serienordner – mit einer `.ignore`-Datei, damit Jellyfin sie nicht zeigt; Rückgängig geht auch. **Endgültig löschen …** löscht danach alle Dateien in `_aussortiert` (mit Liste und Sicherheitsabfrage). Einfacher: beim Duplikat „🗑 Löschen“ anhaken und „Fertig“ – vor dem Löschen kommt ein eigenes Bestätigungsfenster. Ist eine Datei doppelt so lang und fehlt die Folge danach (Finale als ein Titel auf der DVD), wird das als Hinweis statt als fehlende Folge angezeigt. Mit den Schaltern lassen sich auch passende Dateien und abweichende Folgentitel einblenden. **Ausgewählte korrigieren** benennt die angehakten Dateien im selben Ordner um, **Rückgängig** macht es wieder rückgängig.

### Bibliothek (Reiter *Bibliothek*)

Einmal den **Stammordner** eintragen, in dem deine Serien liegen (z. B. `\\SERVER\Media\Shows`, auch mehrere). Dann siehst du alle Serien mit Staffeln, Folgenzahl und dem Ergebnis der letzten Prüfung. **📂 Öffnen** öffnet den Ordner im Explorer, **🔍 Prüfen** springt in den Reiter *Prüfen* (die Serie von TMDB wird übernommen), **✎ Umbenennen** pro Staffel in den Reiter *Umbenennen*.

Darunter die **Liste der fehlenden Folgen**: Sie wird bei jeder Prüfung automatisch aktualisiert (gespeichert in `data/missing.json`). Abhaken, was nachgerippt ist, eine Notiz dazuschreiben (z. B. „DVD 3“) oder den Staffelordner öffnen.

Status: **sicher** · **per Ausschluss** (für diese Folge gab es keine Vergleichs-Untertitel, alle anderen passen – kurz prüfen) · **unsicher** (wird nur umbenannt, wenn du eine Folge auswählst) · **→ Extras**.

### Kommandozeile

```
python ripnamer.py "\\SERVER\Medien\The Big Bang Theory\Season 7"              # nur Vorschau
python ripnamer.py "…\Season 7" --serie "The Big Bang Theory" --ausfuehren     # umbenennen
python ripnamer.py "…\Season 7" --rueckgaengig                                  # rückgängig
python ripnamer.py "\\SERVER\Medien\The Big Bang Theory" --pruefen               # sortierte Serie prüfen
```

Optionen: `--serie NAME`, `--staffel N`, `--tmdb-id ID`, `--ausfuehren`, `--auch-unsichere`, `--rueckgaengig`, `--pruefen` (Ordner = Serienordner; mit `--staffel` nur diese Staffel, mit `--ausfuehren` werden die Vorschläge umbenannt). Die Staffel wird aus Ordnernamen wie `Season 7`, `Staffel 7` oder `S07` erkannt.

## Einstellungen

Alles lässt sich im Reiter Einstellungen ändern; gespeichert wird in der `config.ini` (wird beim ersten Start mit Erklärungen angelegt).

| Option | Standard | Bedeutung |
|---|---|---|
| `sprache` | `en` | Sprache der Untertitelspur und der Vergleichs-Untertitel |
| `titel_sprache` | `en-US` | Sprache der Folgentitel im Dateinamen |
| `schnell_minuten` | `3` | Schnell-Modus: so viele Minuten zuerst lesen |
| `schnell_min_score` / `schnell_min_abstand` | `0.50` / `0.25` | ab wann das Schnell-Ergebnis als eindeutig gilt (Übereinstimmung und Abstand zur zweitbesten Folge) |
| `gruendlich` | `nein` | immer die ganze Datei lesen |
| `folgen_in_staffelordner` | `ja` | Folgen aus CD-Ordnern in den Staffelordner verschieben |
| `extras_verschieben` | `ja` | Extras nach `extras/` verschieben |
| `extras_name` | `Staffel {staffel} - Extras {nr}` | Name für Extras (`{nr}` = zweistellige laufende Nummer) |
| `min_score` / `min_abstand` | `0.15` / `0.05` | ab wann eine Zuordnung als sicher gilt |
| `verschluesseln` | `ja` | API-Schlüssel und Passwort verschlüsseln (Windows-DPAPI) |
| `parallel` | `3` | wie viele Dateien gleichzeitig gelesen werden (1–8) |
| `specials_suchen` | `ja` | Extras mit den Specials (Staffel 0) bei TMDB vergleichen |
| `specials_ordner` | `staffel` | wohin Specials kommen: `staffel` = Staffelordner, `season00` = eigener Ordner `Season 00` |
| `srt_speichern` | `ja` | `.en.srt` automatisch neben Folgen legen, die der Scan ohnehin ganz gelesen hat (alle Folgen: Knopf 📝 .srt erstellen) |
| `discdb` | `ja` | Ergebnis mit TheDiscDB vergleichen |
| `log_max_mb` | `500` | ältere Protokolle in `data/logs/` bis zu dieser Gesamtgröße aufheben (0 = nur das letzte) |
| `player`, `tesseract`, `mkvtoolnix_ordner`, `ffmpeg` | | Programmpfade (leer = automatisch suchen) |

## Dateien und Datenschutz

```
RipNamer/
├── RipNamer.bat              Oberfläche starten (Windows)
├── app.py                 kleiner Webserver für die Oberfläche (nur von diesem PC erreichbar)
├── app.html               die Oberfläche
├── ripnamer.py      Programmkern und Kommandozeile
├── requirements.txt       Python-Pakete
├── LICENSE                MIT-Lizenz
├── config.ini             deine Einstellungen und API-Schlüssel – nie weitergeben oder veröffentlichen
└── data/                  legt das Programm selbst an
    ├── cache/subs/        heruntergeladene Untertitel (<TMDB-ID>/S07_en/E01.srt …)
    ├── cache/ocr/         erkannter Text pro MKV (macht erneute Scans schnell)
    ├── log.txt            ausführliches Protokoll des aktuellen/letzten Laufs
    ├── logs/              ältere Protokolle (zusammen höchstens log_max_mb, die ältesten werden zuerst gelöscht)
    ├── queue.json         die Warteschlange
    ├── api_counter.json   Zähler der API-Anfragen für die Fußleiste
    └── ui_state.json      letzter Ordner und letzte Serie
```

In jedem umbenannten Ordner liegt eine `rename_log.csv`, die **Rückgängig** möglich macht.

- **Verschlüsselung:** Mit `verschluesseln = ja` werden API-Schlüssel und Passwort mit dem Windows-Datenschutz (DPAPI) gespeichert – nur dein Windows-Konto auf diesem PC kann sie lesen. Das schützt die Datei, wenn sie in einem Backup, in der Cloud oder auf einer Netzwerkfreigabe landet; es schützt nicht vor Schadsoftware unter deinem Konto. Auf einem anderen PC meldet das Programm, dass die Schlüssel neu eingegeben werden müssen.
- **Netzwerk:** Der Server der Oberfläche lauscht nur auf `127.0.0.1`. Das Programm verbindet sich nur mit TMDB und den eingerichteten Untertitel-Diensten.

## Fehlersuche

- **In `data/log.txt` schauen** (frühere Läufe: `data/logs/`) – dort steht jede Datei mit Länge, gewählter Untertitelspur, Zeiten, Anfang des erkannten Texts und der Entscheidung.
- *„keine lesbare Untertitelspur“* – die Datei hat keine Untertitel in der eingestellten Sprache. Dateien **ganz ohne** Untertitel gelten als Extras.
- *Alles „unsicher“* – passt die Untertitelsprache (`sprache`)? Hat Tesseract diese Sprache installiert (Reiter Setup)?
- *Folgen landen bei den Extras* – Laufzeit neben der Staffel prüfen. Dateien zwischen dem 1,7- und 2,6-fachen werden als mögliche Doppelfolge geprüft, längere gelten als „Alle abspielen“-Titel. Folge (oder Doppelfolge) dann per Auswahlliste zuordnen.
- *Falsche Vergleichs-Untertitel* – Reiter Einstellungen → **Zwischenspeicher** → *Untertitel löschen*; beim nächsten Scan werden sie neu geladen.
- *Tageslimit bei OpenSubtitles* – schon geladene Untertitel bleiben gespeichert; am nächsten Tag erneut scannen oder Schlüssel für SubDL/SubSource eintragen.

## Grenzen

- Die MKV braucht eine Untertitelspur (Bild-Untertitel von DVD/Blu-ray oder Text). Folgen ganz ohne Untertitel lassen sich nicht erkennen.
- Die Texterkennung ist auf übliche weiße/graue Untertitel abgestimmt; ungewöhnlich farbige oder kursive Untertitel werden schlechter gelesen (die Erkennung klappt trotzdem meist).
- Doppelfolgen in einer Datei werden nicht getrennt (sie heißen `S01E01-E02`, das versteht Jellyfin).
- Die EXE ist nicht signiert – Windows SmartScreen kann beim ersten Start warnen („Weitere Informationen“ → „Trotzdem ausführen“).

## Danksagung

Dieses Produkt nutzt die [TMDB](https://www.themoviedb.org/)-API, ist aber nicht von TMDB unterstützt oder zertifiziert.
Disc-Daten von [TheDiscDB](https://thediscdb.com) ([Daten-Repository](https://github.com/TheDiscDb/data), MIT-Lizenz).
Untertitel von [SubDL](https://subdl.com), [Gestdown](https://www.gestdown.info) / Addic7ed, [SubSource](https://subsource.net)
und [OpenSubtitles](https://www.opensubtitles.com). Verwendet [MKVToolNix](https://mkvtoolnix.download),
[Tesseract OCR](https://github.com/tesseract-ocr/tesseract) und [FFmpeg](https://ffmpeg.org).
Bitte die Nutzungsbedingungen dieser Dienste beachten.

## Lizenz

MIT-Lizenz – siehe [LICENSE](LICENSE). Nutzung auf eigene Verantwortung, ohne Gewähr.

Das Programm benennt nur vorhandene MKV-Dateien um. Es umgeht keinen Kopierschutz und enthält keine Funktion dafür.
