# Changelog

All notable changes to RipNamer. The version number is stored as `VERSION` in `series_renamer.py` and `app.html`.

🇩🇪 Deutsche Version: [CHANGELOG.de.md](CHANGELOG.de.md)

## 1.9 – 2026-12-02

### New
- **Double episodes**: a double-length file containing two episodes is recognised and named `S07E23-E24 - Title A & Title B.mkv` – Jellyfin then counts both episodes and they disappear from the missing list. Files between 1.7× and 2.6× the runtime are read completely; if their episodes already exist as separate files they are treated as "play all" titles as before. The drop-down offers double episodes for long files. The *Check* tab suggests the same name for already sorted double-length files (pre-ticked).
- **Specials**: extras are compared with the specials (season 0) on TMDB. Matches are named `Series - S00E05 - Title.mkv` and stay in their season folder (`specials_ordner = season00` puts them into a `Season 00` folder instead). Can be switched off (`specials_suchen`).
- **Queue**: "+ Queue" adds the selected season; "▶ Start queue" detects all of them one after another. Option "Rename safe matches right away" renames reliable episodes, double episodes, specials and clear extras automatically – uncertain files stay for you. "View" opens a result in the normal table. The queue survives a restart (results are recalculated quickly from the cache).
- **Faster scans**: several files are read at the same time (`parallel`, default 3). Also applies to the *Check* tab.
- **Extras overview**: after a scan, a line under the figures shows how many extras have subtitles (in your language, another language, none) and what the comparison with the specials found – or why nothing could be compared.
- **Clear cache**: Settings tab → *Cache* shows the size of downloaded subtitles and recognised text, with one delete button each.
- **Keep logs**: older logs are kept in `data/logs/`, at most 500 MB in total (`log_max_mb`); the oldest are deleted first.
- **Windows EXE**: GitHub builds `RipNamer.exe` for every release – no Python installation needed.

## 1.8 – 2026-11-29

Versions 1.1 to 1.7 were not released separately – all their changes are included in this version.

### New: "Check" tab – verify series you have already sorted
- Checks renamed seasons by their subtitles and shows a status per file: ok, wrong, uncertain, duplicate, unknown, not checkable or "TMDB counts differently".
- Reports missing episodes (only ones that have already aired).
- Fetches subtitles even for episode numbers TMDB doesn't know (e.g. when the DVD splits a double episode into two).
- "✓ It's fine": remember exceptions so a deliberately different file isn't reported again every time.
- A double-length file followed by a missing episode is shown as "probably contained in …" instead of missing.
- Pick actions with checkboxes, then one click on **"✓ Done"** – everything happens in one pass that can be undone with one click. Suggested fixes and clear duplicates are pre-selected.
- **Delete** duplicates: tick "🗑 Delete" → Done → a second confirmation asks whether to delete them permanently. Files are first moved to `_aussortiert`, then exactly those files are deleted. Cancelling the dialog changes nothing.

### New: "Library" tab
- Add one or more root folders; every subfolder counts as a series.
- Overview of seasons, episodes, still unsorted files and the last check per series.
- Buttons: open folder in Explorer, check series (reuses the TMDB series from the last check), rename a season.
- **Missing list**: missing episodes of all series in one place, with a "done" tick and a note. Updated per season after every check; ticks and notes are kept.

### New logo and look
- New logo (neon disc with circular arrow), favicon and icons in `assets/`, banner in the README.
- Interface in the logo colours: neon green and teal on charcoal, with a subtle neon glow on the title, buttons and progress bar.

### Other
- The interface warns when the program in the black window is still an older version (restart `start.bat`).
- Undo also works when file names were swapped (via temporary names).
- Neutral placeholder in the library field (`\\SERVER\Media\Shows`).
- License: MIT, copyright Totermann2.

## 1.0 – 2026-11-28

First release.

- Identifies TV episodes in MKV files by their subtitles – regardless of their order on the disc.
- OCR (Tesseract) for DVD (VobSub) and Blu-ray (PGS) subtitles, text subtitles read directly.
- Quick mode: reads only the first minutes of each file first, the whole file only if the result is unclear.
- Episode list, titles and runtimes from TMDB; search by name, IMDb link or IMDb ID.
- Four subtitle sources: SubDL, Gestdown/Addic7ed, SubSource, OpenSubtitles.
- Disc subfolders (`CD1`, `CD2` …) are scanned too; extras are moved to `extras/`.
- Review and correct before renaming, play in the video player, undo.
- Browser interface in German and English with settings and setup pages.
- Portable: everything lives in the program folder; API keys optionally encrypted with Windows data protection.
