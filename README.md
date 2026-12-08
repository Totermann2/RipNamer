<p align="center"><img src="assets/banner.png" alt="RipNamer – auto-rename your Blu-ray & DVD rips" width="800"></p>

# RipNamer

**Automatically identify and rename TV episodes in MKV files, by reading their subtitles.**

MKV files from discs (e.g. from MakeMKV) are often named `title_t00.mkv`, `title_t01.mkv` … – usually in the wrong order, mixed with
"play all" titles, trailers and dozens of tiny clips. RipNamer reads the subtitle track of each file, compares it
with subtitles downloaded for the season and renames every episode the way Jellyfin, Plex and Kodi expect:

```
CD1/title_t03.mkv   →   The Big Bang Theory - S07E05 - The Workplace Proximity.mkv
CD1/title_t11.mkv   →   extras/CD1/Staffel 7 - Extras 01.mkv
```

🇩🇪 Deutsche Anleitung: [README.de.md](README.de.md) · 📝 Changes: [CHANGELOG.md](CHANGELOG.md)

---

## Features

- **Subtitle-based detection** – works no matter in which order the episodes are on the disc
- **DVD (VobSub) and Blu-ray (PGS) image subtitles** via OCR (Tesseract), text subtitles directly
- **Quick mode** – reads only the first 3 minutes of each file (ffmpeg); the whole file is only read when the result is unclear
- **Episode list, titles and runtimes from TMDB**; search by name, IMDb link or IMDb ID
- **Four subtitle sources** tried one after another: SubDL (whole seasons at once), Gestdown/Addic7ed (no account), SubSource, OpenSubtitles. Downloaded subtitles are cached, so a season is only downloaded once
- **Sub-folders per disc** (`Season 8/CD1`, `Season 8/CD2` …) are scanned; episodes are moved into the season folder
- **Extras** ("play all" titles, short clips, files without subtitles) are moved to `extras/CD1`, `extras/CD2` … and named `Staffel 8 - Extras 01.mkv`, `… 02` … (pattern adjustable, numbering continues after existing extras) – nothing gets lost
- **Review before renaming**: accuracy per file, play the file in your video player, open the episode on IMDb, correct any assignment, sort the list
- **Undo** – every rename is logged and can be reverted (swapped names included)
- **Check sorted series** (*Check* tab) – reads all seasons of an already sorted series and only reports what doesn't match: "S03E04 is actually episode 6", swapped or duplicate episodes, missing episodes, episode numbers that don't exist on TMDB. Wrong names can be fixed with one click
- **Stopwatch** – live scan time plus the duration of every step (episode list, reference subtitles, inspecting files, reading & OCR, matching, renaming) and the read time per file
- **Browser-based UI in German and English** (starts in German, switch top right), settings page with connection tests, setup page that checks all required programs
- **Double episodes** – a double-length file that contains two episodes is named `S07E23-E24 - Title A & Title B.mkv`, so Jellyfin counts both. "Play all" titles whose episodes already exist separately still go to the extras. The *Check* tab suggests the same name for already sorted double episodes
- **Specials** – extras are compared with the specials (season 0) on TMDB; matches are named `S00E05 - Title.mkv` and stay in the season folder they belong to (Jellyfin still lists them under "Specials"); with `specials_ordner = season00` they go into a `Season 00` folder instead
- **Naming scheme** – with or without episode title, optionally with the series year (`Scrubs (2001) - S01E01 - My First Day.mkv`). The *Check* tab can make all file names of a series consistent in one go
- **Series folders for Jellyfin** – *Library* → "Name series folders" renames folders to `Name (Year) [tmdbid-123]`, so Jellyfin finds every series reliably, even after a reinstall (undo possible)
- **Wrong reference subtitles are detected** – if a downloaded subtitle actually belongs to another episode, it is discarded and fetched again from another source
- **Queue** – add several seasons and let them run one after another (e.g. overnight). Optionally renames all safe matches right away, so only uncertain files are left for you
- **Faster** – several files are read at the same time (setting `parallel`, default 3)
- **Clear cache** – one button each for downloaded subtitles and recognised text (Settings tab), handy when something was detected wrongly
- **🎬 Movies (BETA, untested)** – separate tab: finds the main movie of a disc via TMDB runtime (and subtitles if several titles fit), names it `Title (Year) [tmdbid-X]` for Jellyfin and moves the rest to `extras/`. Work in progress, use at your own risk
- **Subtitles as .srt** – the subtitles read from the disc are saved as `… - S01E01 - Title.en.srt` next to the episode with the button **📝 Create .srt**, so Jellyfin can show text subtitles instead of burning image subtitles into the picture. Files the scan read completely anyway get their .srt automatically (setting `srt_speichern`). Subtitle files next to a renamed file move along
- **TheDiscDB check** – the result is compared with [TheDiscDB](https://thediscdb.com) (which disc title is which episode); differences are marked "uncertain" (setting `discdb`, no account needed)
- **Windows package** – each release has a ready-to-use package: `RipNamer.exe` opens in its own window (no console), FFmpeg, MKVToolNix and Tesseract are included – nothing else to install
- **Portable** – everything (settings, cache, logs) lives in the program folder. Delete the folder and it's gone completely
- API keys and password are **encrypted with Windows DPAPI** (optional)

## How is this different from other tools?

The best-known similar project is [MKV Episode Matcher](https://github.com/Jsakkos/mkv-episode-matcher), which mainly uses speech recognition (Whisper). RipNamer takes a lighter approach:

- **No AI model, no GPU** – reads the subtitles already on the disc (OCR for DVD/Blu-ray image subtitles)
- **Four subtitle sources** (SubDL, Gestdown/Addic7ed, SubSource, OpenSubtitles) instead of one – fewer daily-limit problems
- **Made for raw MakeMKV output**: disc sub-folders (`CD1`, `CD2` …), "play all" titles and short clips are recognized and moved to `extras/`
- **Review, correct and undo** every rename in a browser UI (English and German)
- **Portable** – one folder, nothing installed into your user profile

## How it works

1. Fetch the episode list (numbers, titles, runtimes) from TMDB.
2. Download reference subtitles for the season (SubDL → Gestdown → SubSource → OpenSubtitles; only missing episodes are requested from the next source).
3. For every MKV: pick the subtitle track in the chosen language, extract it (ffmpeg for the first minutes, MKVToolNix for the whole file), decode the subtitle images and run OCR.
4. Compare the recognized text with every reference subtitle (weighted word pairs – phrases that appear in every episode count for little) and assign each file to exactly one episode.
5. Files that are far shorter or longer than an episode (runtime from TMDB) or have no subtitles at all become extras. If exactly one file and one episode without reference subtitles are left, they are matched *by elimination*.
6. You review the result and click **Rename all**.

A real season (24 DVD episodes over the network) takes about 80 seconds in quick mode.

## Requirements

| Program | Purpose | Download |
|---|---|---|
| Python 3.9+ | runs the program | [python.org](https://www.python.org/downloads/) – tick **"Add python.exe to PATH"** |
| Python packages | web access, image handling | `pip install -r requirements.txt` |
| MKVToolNix | reads tracks and subtitles | [mkvtoolnix.download](https://mkvtoolnix.download/downloads.html) or `winget install MoritzBunkus.MKVToolNix` |
| Tesseract OCR | text recognition | [Windows installer (UB Mannheim)](https://github.com/UB-Mannheim/tesseract/wiki) – English is included |
| ffmpeg *(optional)* | quick mode | `winget install Gyan.FFmpeg` |
| VLC *(optional)* | "▶ Play" button | `winget install VideoLAN.VLC` |

With the Windows package (1.13+) you only need the table above when running from source. The **Setup** tab of the app checks all of these and shows download links and commands (in the Windows package it only appears if one of the bundled programs is missing).

Developed and tested on Windows. The core works on Linux/macOS as well (paths in the settings must be adjusted; encryption is Windows-only).

## API keys (free)

| Service | Required | Where |
|---|---|---|
| TMDB | **yes** | [themoviedb.org → Settings → API](https://www.themoviedb.org/settings/api) – API key or read access token |
| SubDL | recommended | [subdl.com/panel/api](https://subdl.com/panel/api) |
| SubSource | optional | [subsource.net/api](https://subsource.net/api) |
| OpenSubtitles | recommended | [opensubtitles.com/consumers](https://www.opensubtitles.com/consumers) – plus your username/password (20 instead of 5 downloads per day) |
| Gestdown | – | no account needed |

Enter them on the **Settings** tab and press **Test connection** – tests never download a subtitle, so they don't use up any quota.

## Installation

**Easiest: the Windows package.** Download `RipNamer-…-windows.zip` from the [latest release](../../releases/latest), unzip it into a folder of your choice and double-click `RipNamer.exe`. Nothing else to install (from 1.13): Python, FFmpeg, MKVToolNix and Tesseract (English + German) are included, the window uses WebView2 from Windows 10/11. Settings and data are stored next to the EXE. Licenses of the bundled programs: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

**Or run it from source:**

1. Download or clone this repository into a folder of your choice, e.g. `C:\Tools\RipNamer`.
2. Install Python, then in that folder run `pip install -r requirements.txt`.
3. Install MKVToolNix, Tesseract and (recommended) ffmpeg.
4. Double-click **`RipNamer.bat`** (or run `python app.py`). The app opens in your browser at `http://127.0.0.1:8765`.
5. Enter your API keys on the **Settings** tab. The **Setup** tab shows whether everything is installed.

## Usage

1. **Series** – search by name, IMDb link or IMDb ID and pick the series.
2. **Season** – every season shows its number of episodes. The season is never selected automatically: if the folder name matches a season, it is only outlined and has to be clicked.
3. **Folder** – type the path of the season folder (network paths like `\\SERVER\Media\Show\Season 8` work) or click *Browse …*. Sub-folders such as `CD1`, `CD2` are included; an existing `extras` folder is skipped. Series and season are suggested from the folder name. When you pick another folder, the season has to be chosen again.
4. **Start scan** – progress is shown live. Afterwards you see per file: detected episode, accuracy, status, new name, **▶ Play** and **IMDb ↗**. Sort the list, hide extras, or change any assignment with the drop-down.
5. **Rename all** – episodes go into the season folder, extras into `extras/<CD folder>/` as `Staffel 8 - Extras 01.mkv` …, empty CD folders are removed. **Undo** restores everything.

### Checking a sorted series (*Check* tab)

1. **Series folder** – the folder of the series containing `Season 1`, `Season 2` … (network paths work). Season and episode are taken from the file names (`S03E04`, double episodes like `S01E01-E02` too). Click a season to leave it out. Extras folders are skipped.
2. **Series** – searched from the folder name, click it once.
3. **Start check** – reads the first minutes of subtitles of every file (same as when renaming) and compares them with all episodes of the season. Runs in the background and can be cancelled.

Only files that do **not** match are listed: **wrong** (the content is clearly another episode – with a suggested correct name), **uncertain**, **duplicate**, **does not exist** (episode number not on TMDB), **not checkable** (no subtitles in the file or no reference subtitles), plus missing episodes per season. **TMDB numbers differently**: when TMDB counts a two-parter as one episode (e.g. Scrubs "My Finale" = only E18, IMDb has E18 + E19), the app still looks for reference subtitles for E19 and shows the file as a note instead of an error. **✓ It's fine** remembers a file as correct (`data/check_exceptions.json`, valid as long as the file is unchanged) so it is not reported again. **Actions by tick box**: suggested fixes and clear duplicates are pre-ticked, **✓ Done** applies everything in one go (one undo for all). **🗑 Set aside** (for duplicates) moves the file into `_aussortiert/` inside the series folder – with an `.ignore` file so Jellyfin skips it; undo works too. **Delete permanently …** then deletes everything in `_aussortiert` (with a list and a confirmation – a network share has no recycle bin). If a file is twice as long and the following episode is missing (finale as one title on the DVD), this is shown as a note instead of a missing episode. Toggles show matching files and differing episode titles as well. **Fix selected** renames the ticked files within their folder, **Undo** reverts it.

### Library (*Library* tab)

Enter the **library folder** that holds your series once (e.g. `\\SERVER\Media\Shows`, several are possible). You then see all series with seasons, episode count and the result of the last check. **📂 Open** opens the folder in Explorer, **🔍 Check** jumps to the *Check* tab (the TMDB series is taken over), **✎ Rename** per season to the *Rename* tab.

Below it is the **list of missing episodes**: it is updated by every check (stored in `data/missing.json`). Tick what you have ripped again, add a note (e.g. "disc 3") or open the season folder.

Status meanings: **reliable** · **by elimination** (no reference subtitles for that episode, but all others matched – worth a quick check) · **uncertain** (not renamed unless you choose an episode) · **→ Extras**.

### Command line

```
python ripnamer.py "\\SERVER\Media\The Big Bang Theory\Season 7"              # preview only
python ripnamer.py "…\Season 7" --serie "The Big Bang Theory" --ausfuehren     # rename
python ripnamer.py "…\Season 7" --rueckgaengig                                  # undo
python ripnamer.py "\\SERVER\Media\The Big Bang Theory" --pruefen               # check a sorted series
```

Options: `--serie NAME`, `--staffel N` (season), `--tmdb-id ID`, `--ausfuehren` (execute), `--auch-unsichere` (also rename uncertain matches), `--rueckgaengig` (undo), `--pruefen` (check a sorted series: folder = series folder; with `--staffel` only that season, with `--ausfuehren` the suggested names are applied). The season is detected from folder names like `Season 7`, `Staffel 7` or `S07`. Command-line output is in German.

## Configuration

All settings can be changed on the Settings tab; they are stored in `config.ini` (created on first start, with comments).

| Option | Default | Meaning |
|---|---|---|
| `sprache` | `en` | language of the subtitle track and of the reference subtitles |
| `titel_sprache` | `en-US` | language of the episode titles in the file names |
| `schnell_minuten` | `3` | quick mode: minutes read first |
| `schnell_min_score` / `schnell_min_abstand` | `0.50` / `0.25` | when the quick result counts as clear (match and lead over 2nd best) |
| `gruendlich` | `nein` | always read the whole file |
| `folgen_in_staffelordner` | `ja` | move episodes from CD folders into the season folder |
| `extras_verschieben` | `ja` | move extras into `extras/` |
| `extras_name` | `Staffel {staffel} - Extras {nr}` | name for extras (`{nr}` = two-digit running number) |
| `min_score` / `min_abstand` | `0.15` / `0.05` | when a match counts as reliable |
| `verschluesseln` | `ja` | encrypt API keys and password (Windows DPAPI) |
| `parallel` | `3` | how many files are read at the same time (1–8) |
| `specials_suchen` | `ja` | compare extras with the specials (season 0) on TMDB |
| `specials_ordner` | `staffel` | where specials go: `staffel` = season folder, `season00` = own `Season 00` folder |
| `srt_speichern` | `ja` | automatically save `.en.srt` next to episodes the scan read completely anyway (all episodes: button 📝 Create .srt) |
| `discdb` | `ja` | compare the result with TheDiscDB |
| `log_max_mb` | `500` | keep older logs in `data/logs/` up to this size in total (0 = only the last one) |
| `player`, `tesseract`, `mkvtoolnix_ordner`, `ffmpeg` | | program paths (empty = search automatically) |

## Files and privacy

```
RipNamer/
├── RipNamer.bat              start the app (Windows)
├── app.py                 small local web server for the UI (only reachable from this PC)
├── app.html               the UI
├── ripnamer.py      core logic and command line
├── requirements.txt       Python packages
├── LICENSE                MIT license
├── config.ini             your settings and API keys – never share or publish this file
└── data/                  created by the program
    ├── cache/subs/        downloaded subtitles (<TMDB-ID>/S07_en/E01.srt …)
    ├── cache/ocr/         recognized text per MKV (makes re-scans fast)
    ├── log.txt            detailed log of the current/last run
    ├── logs/              older logs (at most log_max_mb in total, oldest are deleted first)
    ├── queue.json         the queue
    ├── api_counter.json   API request counter shown in the footer
    └── ui_state.json      last folder and series
```

Each renamed folder gets a `rename_log.csv` that makes **Undo** possible.

- **Encryption:** with `verschluesseln = ja`, API keys and password are encrypted with Windows DPAPI – only your Windows account on this PC can read them. This protects the file if it ends up in a backup, cloud folder or network share; it does not protect against malware running under your account. When you move the program to another PC, enter the keys again.
- **Network:** the UI server listens on `127.0.0.1` only. The program contacts TMDB and the subtitle services you configured, nothing else.

## Troubleshooting

- **Look at `data/log.txt`** (older runs: `data/logs/`) – it lists every file with its length, the chosen subtitle track, timing, the start of the recognized text and the final decision.
- *"keine lesbare Untertitelspur"* – the file has no subtitle track in the configured language. Files with **no** subtitles at all are treated as extras.
- *Everything is "uncertain"* – check that the subtitle language matches (`sprache`) and that Tesseract has that language installed (Setup tab).
- *Episodes treated as extras* – check the runtime shown next to the season. Files between 1.7 × and 2.6 × the runtime are checked as possible double episodes; anything longer counts as a "play all" title. Choose the episode (or double episode) manually in the drop-down.
- *Wrong reference subtitles* – Settings tab → **Cache** → *Delete subtitles*; the next scan downloads them again.
- *OpenSubtitles daily limit* – already downloaded subtitles are kept; run the scan again the next day, or add SubDL/SubSource keys.

## Limitations

- Needs a subtitle track in the MKV (DVD/Blu-ray image subtitles or text). Episodes without any subtitles cannot be identified.
- OCR is tuned for typical white/grey subtitles; unusual coloured or italic subtitles may be recognized less well (detection still works with partly wrong text).
- Double episodes stored as one file are not split (they are named `S01E01-E02`, which Jellyfin supports).
- The EXE is not code-signed, so Windows SmartScreen may warn on first start ("More info" → "Run anyway").

## Credits

This product uses the [TMDB](https://www.themoviedb.org/) API but is not endorsed or certified by TMDB.
Disc data from [TheDiscDB](https://thediscdb.com) ([data repository](https://github.com/TheDiscDb/data), MIT license).
Subtitles are provided by [SubDL](https://subdl.com), [Gestdown](https://www.gestdown.info) / Addic7ed,
[SubSource](https://subsource.net) and [OpenSubtitles](https://www.opensubtitles.com).
Uses [MKVToolNix](https://mkvtoolnix.download), [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) and [FFmpeg](https://ffmpeg.org) – bundled in the Windows package under their own licenses, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
Please respect the terms of use of these services.

## License

MIT License – see [LICENSE](LICENSE). Use at your own risk, without any warranty.

This program only renames existing MKV files. It does not circumvent any copy protection and contains no function to do so.
