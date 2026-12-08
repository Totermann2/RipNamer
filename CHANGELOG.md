# Changelog

All notable changes to RipNamer. The version number is stored as `VERSION` in `ripnamer.py` and `app.html`.

🇩🇪 Deutsche Version: [CHANGELOG.de.md](CHANGELOG.de.md)

## 1.13 – unreleased

### Added
- **Stand-alone Windows package**: `RipNamer.exe` now opens in its own program window (Microsoft Edge WebView2, built into Windows 10/11) – no black console window and no browser tab any more. Closing the window quits RipNamer.
- **No extra downloads**: FFmpeg, MKVToolNix (mkvmerge, mkvextract) and Tesseract OCR with English and German are included in the `tools` folder of the package. Python is not needed either. Tools you set in the settings still take priority. Licenses: see `THIRD_PARTY_NOTICES.md`; the source code of the bundled GPL/LGPL programs is published with every release.

### Changed
- External programs (ffmpeg, Tesseract, mkvextract) no longer flash a console window.
- Starting RipNamer a second time just opens another window instead of failing.
- The **Setup** tab is hidden in the Windows package as long as all bundled programs are found (it appears again if one is missing).

## 1.12 – unreleased

### Added
- **🎬 Movies (BETA – work in progress, untested, use at your own risk)**: new tab to sort movie discs. Finds the main movie by comparing the length with the TMDB runtime; if several titles fit (Blu-ray playlist tricks) the beginning of their subtitles is compared with a movie subtitle from SubDL/OpenSubtitles. Everything else goes to `extras/`. Naming follows Jellyfin: `Title (Year) [tmdbid-X]/Title (Year) [tmdbid-X].mkv`, an edition (Extended, Director's Cut …) can be added as ` - Extended`. Shows a preview before renaming, undo works. Not tested with a real disc yet.
- **📝 Create .srt button**: the scan no longer reads every recognised episode completely just to save a .srt. A .srt is only taken over automatically when the scan read the whole file anyway. For all episodes there is a new button **📝 Create .srt** (Rename and Check): it reads the whole track once, saves `Name.en.srt` next to the episode and skips episodes that already have one. Renaming takes the .srt along.
- **Progress bar while renaming**: renaming, undo and “Done” in Check show a progress window, so you can see that something is happening. Clicking twice no longer starts a second run.

### Fixed
- **Double episodes in the reference subtitles**: some sources deliver one subtitle covering two episodes that aired together (e.g. The Big Bang Theory S12E23 + E24). Both files then matched E23 and E24 was reported as wrong. Such a subtitle (as long as both episodes together according to TMDB) is now split at the pause between the two parts.
- **One long TMDB episode split over two disc titles**: TMDB sometimes counts a double finale as one episode (e.g. The Big Bang Theory S12E23), while the disc has two titles. Check reported the second part as a wrong episode and offered to delete it as a duplicate. Now both parts are recognised (together as long as the episode, both matching it), ordered by content and named `… - S12E23 - Title - part1/part2` – Jellyfin shows the episode once and plays the parts in a row.

### Changed
- **Faster, same accuracy**:
  - The cache of recognised subtitles now survives renaming and moving: it is keyed by the file content (size, date, first 64 KB) instead of the path. Checking a series right after renaming it no longer reads everything again. Existing cache entries are taken over automatically.
  - Quick mode continues reading after the first 3 minutes instead of starting from the beginning again (Blu-ray subtitles).
  - `mkvmerge` is asked only once per file and run.
  - Renaming over the network starts much sooner: each folder is listed once instead of asking the NAS about every single file.
- **Start file renamed**: `start.bat` is now `RipNamer.bat`, the program core `series_renamer.py` is now `ripnamer.py` (command line: `python ripnamer.py …`). The old project name no longer appears anywhere. When updating an existing folder you can delete the old `start.bat` and `series_renamer.py`.

## 1.11 – unreleased

### New
- **Subtitles saved as .srt next to the episode**: the subtitles RipNamer reads from the disc (DVD and Blu-ray image subtitles via OCR, text subtitles directly) are saved as `Series - S01E01 - Title.en.srt` next to the episode when renaming. Jellyfin can then show text subtitles instead of burning the image subtitles into the picture. For this, every recognised episode is read completely once during the scan (cached). Can be switched off (`srt_speichern`). "Undo" deletes the .srt files again.
- **Subtitle files move along**: when a file is renamed (also in the *Check* tab), subtitle files next to it (`Name.en.srt`, `Name.srt`, …) are renamed with it.
- **TheDiscDB as an extra check**: after the scan, the files are compared with [TheDiscDB](https://thediscdb.com), a free community database that knows for many discs which title is which episode. RipNamer finds the matching release by the exact length of the titles. If TheDiscDB names a different episode, the file is marked "uncertain" and left alone until you choose; files RipNamer could not detect get a suggestion. A line above the table shows the result. No account needed; data comes from the public GitHub repository (cached for 14 days). Mostly US Blu-rays are listed so far. Can be switched off (`discdb`).
- **Second try in another language when hardly anything is recognised**: some discs have a subtitle track in your language that only shows on-screen captions (place, time – e.g. the English track on the German *Chernobyl* Blu-ray). If fewer than half of the episodes are recognised and another language has far more subtitles (at least 3×), RipNamer tries again with that language (German preferred, then English) – disc track and reference subtitles – and keeps the better result. A clear warning appears in the log and above the results (*Rename*, *Queue* and *Check* tabs). Saved .srt files then get that language (`.de.srt`). If the Tesseract language pack is missing, RipNamer downloads it once into its own folder (`data/tessdata`).
- **Opens in its own browser window**: on start, RipNamer now opens in a new window of Chrome, Edge or Firefox instead of a new tab.
- **Log in English**: all messages in the log and in the console window are now in English, so the log is understandable everywhere (the interface stays German/English).
- **Much faster reading of Blu-ray subtitles**: PGS subtitles are now read directly via the file's index (cues), i.e. only the subtitles themselves instead of minutes of video. Over the network this takes seconds instead of about a minute per file. Files without a usable index are read as before.
- **"📄 Text" button per file** (*Rename* and *Check* tabs): shows the recognised subtitle from the disc (left) next to the downloaded reference subtitle (right); the episode on the right can be switched.
- **Progress per file while reading**: below the progress bar (*Rename* and *Check*) every file currently being read shows its progress, e.g. `S01E03 3 min: 45 %` or `OCR`.
- **Quick mode reads in steps**: first 3 minutes; only if that is not clear enough, up to the set length (`schnell_minuten`). Usually saves most of the reading over the network.

### Fixed
- *Check*/library: file names written out like `Game Of Thrones Season 1 E01.mkv` or `Staffel 2 Folge 3.mkv` are now recognised (previously only `S01E01` and `1x01`).

## 1.10 – 2026-12-08

### New
- **Wrong reference subtitles are detected**: after downloading, the reference subtitles of a season are compared with each other. If two episodes are almost identical (e.g. the download for E10 actually contains E08), the one whose length doesn't fit the TMDB runtime is discarded and fetched again from the next source. The same wrong file is never accepted again for that episode. A note above the results table tells you what happened; if it can't be decided which one is wrong, you get a warning instead.
- **Long files that match no episode become extras**: if a whole file was read and it matches no episode at all (e.g. a documentary or making-of), it is now suggested for the extras folder instead of staying "uncertain". This only happens when every episode has a reference subtitle.
- **Naming scheme you can choose**: two switches in the *Rename* and *Check* tabs – "Episode title in name" (`Scrubs - S01E01 - My First Day.mkv` or `Scrubs - S01E01.mkv`) and "Year in name" (`Scrubs (2001) - S01E01 …`, the year of the first broadcast from TMDB, as Jellyfin recommends it). The choice is remembered.
- **Make all file names consistent** (*Check* tab, also from the library): suggests the consistent name for every matching file whose name differs (e.g. `Scrubs S01E01.mkv` → `Scrubs - S01E01 - My First Day.mkv`), all ticked; "✓ Done" renames them in one go, "Undo" works.
- **Name series folders for Jellyfin** (*Library* → "📁 Name series folders"): renames series folders to `Name (Year) [tmdbid-123]`, as Jellyfin recommends, so every series is found reliably even after reinstalling Jellyfin. Year and ID can be switched off. Only series known on TMDB are suggested; series recognised only from the folder name are marked and not pre-ticked. Library cache, check history, exceptions and the missing list move along. "Undo" reverts the last run.
- An ID in the folder name (`[tmdbid-123]`, also `[tmdb-123]`) is used directly when looking the series up on TMDB.

### Fixed
- **SubDL download limit**: after the first "Too Many Requests" (429) SubDL is skipped and the next source is tried, instead of trying dozens of downloads. Single-episode subtitles for episodes that aren't missing are no longer downloaded (saves the limit).
- **API keys no longer appear in the log** or in error messages.
- SubSource: waiting after its rate limit no longer fails when the server sends a time instead of seconds.
- Three or more identical reference subtitles (seen with specials) are all discarded.
- **Rename when the name is taken**: if an existing file already has the target name and isn't renamed itself (e.g. an older backup of the same episode), it is moved to `_aussortiert` in the same step instead of the rename failing. "Undo" restores it.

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
