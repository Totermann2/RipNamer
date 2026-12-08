# Änderungen

Alle wichtigen Änderungen an RipNamer. Die Versionsnummer steht im Programm als `VERSION` in `ripnamer.py` und `app.html`.

🇬🇧 English version: [CHANGELOG.md](CHANGELOG.md)

## 1.13 – noch nicht veröffentlicht

### Neu
- **Eigenständiges Windows-Paket**: `RipNamer.exe` öffnet sich jetzt in einem eigenen Programmfenster (Microsoft Edge WebView2, in Windows 10/11 eingebaut) – kein schwarzes Konsolenfenster und kein Browser-Tab mehr. Fenster schließen beendet RipNamer.
- **Nichts mehr extra herunterladen**: FFmpeg, MKVToolNix (mkvmerge, mkvextract) und Tesseract-OCR mit Englisch und Deutsch liegen im Ordner `tools` des Pakets. Python braucht man auch nicht. In den Einstellungen eingetragene Programme haben weiter Vorrang. Lizenzen: siehe `THIRD_PARTY_NOTICES.md`; der Quelltext der mitgelieferten GPL/LGPL-Programme wird mit jedem Release veröffentlicht.

### Geändert
- Externe Programme (ffmpeg, Tesseract, mkvextract) lassen kein Konsolenfenster mehr aufblitzen.
- Ein zweiter Start von RipNamer öffnet einfach ein weiteres Fenster, statt fehlzuschlagen.
- Der Reiter **Setup** ist im Windows-Paket ausgeblendet, solange alle mitgelieferten Programme gefunden werden (fehlt eins, taucht er wieder auf).

## 1.12 – noch nicht veröffentlicht

### Neu
- **🎬 Filme (BETA – Work in Progress, ungetestet, auf eigene Gefahr)**: neuer Reiter zum Einsortieren von Film-Discs. Findet den Hauptfilm über die Länge im Vergleich zur TMDB-Laufzeit; passen mehrere Titel (Blu-ray-Playlist-Tricks), wird der Anfang ihrer Untertitel mit einem Film-Untertitel von SubDL/OpenSubtitles verglichen. Alles andere kommt nach `extras/`. Benennung nach Jellyfin: `Titel (Jahr) [tmdbid-X]/Titel (Jahr) [tmdbid-X].mkv`, eine Fassung (Extended, Director's Cut …) kann als ` - Extended` dazu. Vorschau vor dem Umbenennen, Rückgängig geht. Noch mit keiner echten Disc getestet.
- **Knopf 📝 .srt erstellen**: Der Scan liest nicht mehr jede erkannte Folge komplett, nur um eine .srt zu speichern. Eine .srt wird nur noch automatisch übernommen, wenn der Scan die Datei ohnehin ganz gelesen hat. Für alle Folgen gibt es den neuen Knopf **📝 .srt erstellen** (Umbenennen und Prüfen): Er liest die Spur einmal ganz, legt `Name.en.srt` neben die Folge und überspringt Folgen, die schon eine haben. Beim Umbenennen wandert die .srt mit.
- **Fortschrittsbalken beim Umbenennen**: Umbenennen, Rückgängig und „Fertig“ beim Prüfen zeigen ein Fortschrittsfenster, damit man sieht, dass etwas passiert. Ein zweiter Klick startet keinen zweiten Durchgang mehr.

### Behoben
- **Doppelfolgen in den Vergleichs-Untertiteln**: Manche Quellen liefern einen Untertitel über zwei zusammen ausgestrahlte Folgen (z. B. The Big Bang Theory S12E23 + E24). Dann passten beide Dateien zu E23, und E24 galt als falsch. So ein Untertitel (so lang wie beide Folgen zusammen laut TMDB) wird jetzt an der Pause zwischen den Teilen geteilt.
- **Eine lange TMDB-Folge auf zwei Disc-Titeln**: TMDB zählt ein Doppel-Finale manchmal als eine Folge (z. B. The Big Bang Theory S12E23), auf der Disc sind es zwei Titel. Prüfen meldete den zweiten Teil als falsche Folge und bot an, ihn als Duplikat zu löschen. Jetzt werden beide Teile erkannt (zusammen so lang wie die Folge, beide passen dazu), nach Inhalt sortiert und `… - S12E23 - Titel - part1/part2` benannt – Jellyfin zeigt die Folge einmal und spielt die Teile nacheinander.

### Geändert
- **Schneller bei gleicher Genauigkeit**:
  - Der Zwischenspeicher der erkannten Untertitel übersteht jetzt Umbenennen und Verschieben: Er richtet sich nach dem Dateiinhalt (Größe, Datum, erste 64 KB) statt nach dem Pfad. Eine Serie direkt nach dem Umbenennen zu prüfen, liest also nicht mehr alles neu. Vorhandene Einträge werden automatisch übernommen.
  - Der Schnell-Modus liest nach den ersten 3 Minuten weiter, statt wieder von vorn anzufangen (Blu-ray-Untertitel).
  - `mkvmerge` wird pro Datei und Durchgang nur einmal gefragt.
  - Umbenennen übers Netz legt viel schneller los: Jeder Ordner wird einmal gelesen, statt das NAS zu jeder einzelnen Datei zu fragen.
- **Startdatei umbenannt**: `start.bat` heißt jetzt `RipNamer.bat`, der Programmkern `series_renamer.py` heißt jetzt `ripnamer.py` (Kommandozeile: `python ripnamer.py …`). Der alte Projektname taucht nirgends mehr auf. Beim Aktualisieren eines bestehenden Ordners kannst du die alte `start.bat` und `series_renamer.py` löschen.

## 1.11 – noch nicht veröffentlicht

### Neu
- **Untertitel als .srt neben der Folge**: Die Untertitel, die RipNamer von der Disc liest (DVD- und Blu-ray-Bilduntertitel per Texterkennung, Text-Untertitel direkt), werden beim Umbenennen als `Serie - S01E01 - Titel.en.srt` neben die Folge gelegt. Jellyfin kann dann Text-Untertitel zeigen, statt die Bild-Untertitel ins Bild einzubrennen. Dafür wird jede erkannte Folge beim Scan einmal ganz gelesen (wird zwischengespeichert). Abschaltbar (`srt_speichern`). „Rückgängig“ löscht die .srt wieder.
- **Untertitel-Dateien wandern mit**: Wird eine Datei umbenannt (auch im Reiter *Prüfen*), werden Untertitel-Dateien daneben (`Name.en.srt`, `Name.srt` …) mit umbenannt.
- **TheDiscDB als zusätzliche Kontrolle**: Nach dem Scan werden die Dateien mit [TheDiscDB](https://thediscdb.com) verglichen, einer freien Datenbank, die für viele Discs weiß, welcher Titel welche Folge ist. RipNamer findet die passende Ausgabe über die genaue Länge der Titel. Nennt TheDiscDB eine andere Folge, wird die Datei als „unsicher“ markiert und bleibt liegen, bis du auswählst; nicht erkannte Dateien bekommen einen Vorschlag. Eine Zeile über der Tabelle zeigt das Ergebnis. Kein Konto nötig, die Daten kommen aus dem öffentlichen GitHub-Repository (14 Tage zwischengespeichert). Bisher stehen vor allem US-Blu-rays drin. Abschaltbar (`discdb`).
- **Zweiter Versuch in anderer Sprache, wenn kaum etwas erkannt wird**: Manche Discs haben in deiner Sprache nur eine Spur mit Einblendungen (Ort, Uhrzeit – z. B. die englische Spur auf der deutschen *Chernobyl*-Blu-ray). Wird weniger als die Hälfte der Folgen erkannt und hat eine andere Sprache viel mehr Untertitel (mindestens 3×), versucht RipNamer es noch einmal mit dieser Sprache (zuerst Deutsch, dann Englisch) – Disc-Spur und Vergleichs-Untertitel – und nimmt das bessere Ergebnis. Eine deutliche Warnung steht im Protokoll und über den Ergebnissen (Reiter *Umbenennen*, *Warteschlange* und *Prüfen*). Gespeicherte .srt bekommen dann diese Sprache (`.de.srt`). Fehlt das Tesseract-Sprachpaket, lädt RipNamer es einmalig in den eigenen Ordner (`data/tessdata`).
- **Eigenes Browserfenster**: Beim Start öffnet sich RipNamer jetzt in einem neuen Fenster von Chrome, Edge oder Firefox statt nur in einem neuen Tab.
- **Protokoll auf Englisch**: Alle Meldungen im Protokoll und im schwarzen Fenster sind jetzt auf Englisch, damit das Protokoll überall verständlich ist (die Oberfläche bleibt Deutsch/Englisch).
- **Blu-ray-Untertitel viel schneller lesen**: PGS-Untertitel werden jetzt direkt über den Index der Datei (Cues) gelesen, also nur die Untertitel selbst statt Minuten an Video. Über das Netzwerk dauert das Sekunden statt etwa einer Minute pro Datei. Dateien ohne brauchbaren Index werden wie bisher gelesen.
- **Knopf „📄 Text“ pro Datei** (Reiter *Umbenennen* und *Prüfen*): zeigt den erkannten Untertitel von der Disc (links) neben dem heruntergeladenen Vergleichs-Untertitel (rechts); die Folge rechts lässt sich umschalten.
- **Fortschritt pro Datei beim Lesen**: Unter dem Fortschrittsbalken (*Umbenennen* und *Prüfen*) steht für jede Datei, die gerade gelesen wird, wie weit sie ist, z. B. `S01E03 3 min: 45 %` oder `OCR`.
- **Schnell-Modus liest in Schritten**: erst 3 Minuten; nur wenn das nicht eindeutig ist, bis zur eingestellten Länge (`schnell_minuten`). Spart meist den Großteil des Lesens über das Netzwerk.

### Behoben
- *Prüfen*/Bibliothek: Ausgeschriebene Dateinamen wie `Game Of Thrones Season 1 E01.mkv` oder `Staffel 2 Folge 3.mkv` werden jetzt erkannt (bisher nur `S01E01` und `1x01`).

## 1.10 – 08.12.2026

### Neu
- **Falsche Vergleichs-Untertitel werden erkannt**: Nach dem Download werden die Vergleichs-Untertitel einer Staffel untereinander verglichen. Sind zwei Folgen fast gleich (z. B. enthält der Download für E10 in Wirklichkeit E08), wird der verworfen, dessen Länge nicht zur Laufzeit bei TMDB passt, und bei der nächsten Quelle neu geholt. Dieselbe falsche Datei wird für diese Folge nie wieder übernommen. Ein Hinweis über der Tabelle sagt, was passiert ist; lässt sich nicht entscheiden, welcher falsch ist, gibt es eine Warnung.
- **Lange Dateien ohne passende Folge werden Extras**: Wurde eine Datei ganz gelesen und passt zu gar keiner Folge (z. B. eine Doku oder ein Making-of), wird sie jetzt für den Extras-Ordner vorgeschlagen, statt „unsicher“ liegen zu bleiben. Das passiert nur, wenn es für jede Folge einen Vergleichs-Untertitel gibt.
- **Namensschema wählbar**: Zwei Schalter in den Reitern *Umbenennen* und *Prüfen* – „Folgentitel im Namen“ (`Scrubs - S01E01 - My First Day.mkv` oder `Scrubs - S01E01.mkv`) und „Jahr im Namen“ (`Scrubs (2001) - S01E01 …`, das Jahr der Erstausstrahlung von TMDB, so wie Jellyfin es empfiehlt). Die Wahl wird gemerkt.
- **Alle Dateinamen vereinheitlichen** (Reiter *Prüfen*, auch aus der Bibliothek): schlägt für jede passende Datei, deren Name abweicht, den einheitlichen Namen vor (z. B. `Scrubs S01E01.mkv` → `Scrubs - S01E01 - My First Day.mkv`), alle angehakt; „✓ Fertig“ benennt alle auf einmal um, „Rückgängig“ geht.
- **Serienordner für Jellyfin benennen** (*Bibliothek* → „📁 Serienordner benennen“): benennt Serienordner in `Name (Jahr) [tmdbid-123]` um, wie Jellyfin es empfiehlt – so findet Jellyfin jede Serie sicher wieder, auch nach einem Neuaufsetzen. Jahr und ID sind abschaltbar. Vorgeschlagen werden nur Serien, die bei TMDB bekannt sind; nur nach dem Ordnernamen erkannte Serien sind markiert und nicht vorab angehakt. Bibliothek-Cache, Prüf-Verlauf, Ausnahmen und Fehlliste ziehen mit um. „Rückgängig“ macht den letzten Durchgang rückgängig.
- Eine ID im Ordnernamen (`[tmdbid-123]`, auch `[tmdb-123]`) wird bei der TMDB-Suche direkt verwendet.

### Behoben
- **SubDL-Download-Limit**: Nach dem ersten „Too Many Requests“ (429) wird SubDL übersprungen und die nächste Quelle versucht, statt dutzende Downloads zu probieren. Untertitel einzelner Folgen, die gar nicht fehlen, werden nicht mehr heruntergeladen (spart das Limit).
- **API-Schlüssel stehen nicht mehr im Protokoll** und in Fehlermeldungen.
- SubSource: Das Warten nach dem Limit schlägt nicht mehr fehl, wenn der Server eine Uhrzeit statt Sekunden schickt.
- Drei oder mehr identische Vergleichs-Untertitel (kam bei Specials vor) werden alle verworfen.
- **Umbenennen bei belegtem Namen**: Heißt eine vorhandene Datei schon so und wird nicht selbst umbenannt (z. B. eine ältere Sicherung derselben Folge), kommt sie im selben Schritt nach `_aussortiert`, statt dass das Umbenennen abbricht. „Rückgängig“ holt sie zurück.

## 1.9 – 02.12.2026

### Neu
- **Doppelfolgen**: Eine doppelt lange Datei mit zwei Folgen wird erkannt und `S07E23-E24 - Titel A & Titel B.mkv` genannt – Jellyfin zählt dann beide Folgen und sie verschwinden aus der Fehlliste. Dateien zwischen dem 1,7- und 2,6-fachen der Laufzeit werden ganz gelesen; sind ihre Folgen schon einzeln da, gelten sie wie bisher als „Alle abspielen“-Titel. Die Auswahlliste bietet bei langen Dateien Doppelfolgen an. Im Reiter *Prüfen* gibt es denselben Namensvorschlag für schon sortierte, doppelt lange Dateien (vorab angehakt).
- **Specials**: Extras werden mit den Specials (Staffel 0) bei TMDB verglichen. Treffer heißen `Serie - S00E05 - Titel.mkv` und bleiben in ihrem Staffelordner (`specials_ordner = season00` legt sie stattdessen in einen Ordner `Season 00`). Abschaltbar (`specials_suchen`).
- **Warteschlange**: „+ Warteschlange“ merkt die gewählte Staffel vor, „▶ Warteschlange starten“ erkennt alle nacheinander. Mit „Sichere Treffer gleich umbenennen“ werden sichere Folgen, Doppelfolgen, Specials und eindeutige Extras automatisch umbenannt – Unsicheres bleibt für dich liegen. „Ansehen“ öffnet ein Ergebnis in der gewohnten Tabelle. Die Warteschlange übersteht einen Neustart (Ergebnisse werden dann dank Zwischenspeicher schnell neu berechnet).
- **Schnellere Scans**: Mehrere Dateien werden gleichzeitig gelesen (`parallel`, Standard 3). Gilt auch im Reiter *Prüfen*.
- **Extras-Übersicht**: Nach dem Scan zeigt eine Zeile unter den Kennzahlen, wie viele Extras Untertitel haben (in deiner Sprache, anderer Sprache, keine) und was der Vergleich mit den Specials ergeben hat – oder warum nichts verglichen werden konnte.
- **Zwischenspeicher leeren**: Reiter Einstellungen → *Zwischenspeicher* zeigt die Größe der heruntergeladenen Untertitel und erkannten Texte, mit je einem Lösch-Knopf.
- **Protokolle aufheben**: Ältere Protokolle bleiben in `data/logs/`, zusammen höchstens 500 MB (`log_max_mb`); die ältesten werden zuerst gelöscht.
- **Windows-EXE**: GitHub baut zu jedem Release eine `RipNamer.exe` – keine Python-Installation nötig.

## 1.8 – 29.11.2026

Die Zwischenstände 1.1 bis 1.7 wurden nicht einzeln veröffentlicht – ihre Neuerungen stecken alle in dieser Version.

### Neu: Reiter „Prüfen“ – bereits sortierte Serien kontrollieren
- Prüft fertig umbenannte Staffeln anhand der Untertitel und zeigt pro Datei: ok, falsch, unsicher, doppelt, unbekannt, nicht prüfbar oder „TMDB zählt anders“.
- Meldet fehlende Folgen (nur bereits ausgestrahlte).
- Holt Untertitel auch für Folgennummern, die TMDB nicht kennt (z. B. wenn die DVD eine Doppelfolge als zwei Folgen zählt).
- „✓ Passt so“: Ausnahmen merken, damit eine bewusst abweichende Datei nicht jedes Mal wieder gemeldet wird.
- Eine doppelt lange Datei mit einer fehlenden Folge direkt danach wird als „steckt vermutlich in …“ angezeigt statt als fehlend.
- Aktionen per Häkchen, dann ein Klick auf **„✓ Fertig“** – alles in einem Durchgang, der sich mit einem Klick rückgängig machen lässt. Korrekturvorschläge und eindeutige Duplikate sind schon angehakt.
- Duplikate **löschen**: „🗑 Löschen“ anhaken → Fertig → eine zweite Sicherheitsabfrage fragt, ob die Dateien endgültig gelöscht werden sollen. Die Dateien werden erst nach `_aussortiert` verschoben und dann genau diese gelöscht. Wird die Abfrage abgebrochen, passiert nichts.

### Neu: Reiter „Bibliothek“
- Einen oder mehrere Stammordner eintragen; jeder Unterordner gilt als Serie.
- Übersicht über Staffeln, Folgen, noch unsortierte Dateien und die letzte Prüfung je Serie.
- Knöpfe: Ordner im Explorer öffnen, Serie prüfen (übernimmt die TMDB-Serie der letzten Prüfung), Staffel umbenennen.
- **Fehlliste**: fehlende Folgen aller Serien an einem Ort, mit „erledigt“-Haken und Notiz. Wird nach jeder Prüfung pro Staffel aktualisiert, Haken und Notizen bleiben erhalten.

### Neues Logo und Aussehen
- Neues Logo (Neon-Disc mit Kreispfeil), Favicon und Icons in `assets/`, Banner in der README.
- Oberfläche in den Logo-Farben: Neon-Grün und Türkis auf Anthrazit, leichter Neon-Schein bei Titel, Knöpfen und Fortschrittsbalken.

### Sonstiges
- Die Oberfläche warnt, wenn das Programm im schwarzen Fenster noch eine ältere Version ist (dann `start.bat` neu starten).
- Rückgängig klappt auch bei getauschten Dateinamen (über Zwischennamen).
- Neutraler Platzhalter im Bibliothek-Feld (`\\SERVER\Media\Shows`).
- Lizenz: MIT, Copyright Totermann2.

## 1.0 – 28.11.2026

Erste Veröffentlichung.

- Erkennt Serienfolgen in MKV-Dateien anhand der Untertitel – egal, in welcher Reihenfolge sie auf der Disc liegen.
- Texterkennung (Tesseract) für DVD- (VobSub) und Blu-ray-Untertitel (PGS), Text-Untertitel direkt.
- Schnell-Modus: liest zuerst nur die ersten Minuten jeder Datei, die ganze Datei nur bei unklarem Ergebnis.
- Folgenliste, Titel und Laufzeiten von TMDB; Suche per Name, IMDb-Link oder IMDb-ID.
- Vier Untertitel-Quellen: SubDL, Gestdown/Addic7ed, SubSource, OpenSubtitles.
- Disc-Unterordner (`CD1`, `CD2` …) werden mitgescannt; Extras wandern nach `extras/`.
- Prüfen und korrigieren vor dem Umbenennen, Abspielen im Video-Player, Rückgängig.
- Browser-Oberfläche auf Deutsch und Englisch mit Einstellungs- und Setup-Seite.
- Portabel: alles liegt im Programmordner; API-Schlüssel auf Wunsch per Windows-Datenschutz verschlüsselt.
