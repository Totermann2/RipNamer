# Änderungen

Alle wichtigen Änderungen an RipNamer. Die Versionsnummer steht im Programm als `VERSION` in `series_renamer.py` und `app.html`.

🇬🇧 English version: [CHANGELOG.md](CHANGELOG.md)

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
