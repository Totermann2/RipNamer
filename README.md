# RipNamer 🎬

**Automatically identify and rename TV episodes in MKV files, by reading their subtitles.**

MKV files from discs (e.g. from MakeMKV) are often named `title_t00.mkv`, `title_t01.mkv` … – usually in the wrong order, mixed with
"play all" titles, trailers and dozens of tiny clips. RipNamer reads the subtitle track of each file, compares it
with subtitles downloaded for the season and renames every episode the way Jellyfin, Plex and Kodi expect:

```
CD1/title_t03.mkv   →   The Big Bang Theory - S07E05 - The Workplace Proximity.mkv
CD1/title_t11.mkv   →   extras/CD1/Staffel 7 - Extras 01.mkv
```

🇩🇪 Deutsche Anleitung: [README.de.md](README.de.md)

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
- **Undo** – every rename is logged and can be reverted
- **Stopwatch** – live scan time plus the duration of every step (episode list, reference subtitles, inspecting files, reading & OCR, matching, renaming) and the read time per file
- **Browser-based UI in German and English** (starts in German, switch top right), settings page with connection tests, setup page that checks all required programs
- **Portable** – everything (settings, cache, log) lives in the program folder. Delete the folder and it's gone completely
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

The **Setup** tab of the app checks all of these and shows download links and commands.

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

1. Download or clone this repository into a folder of your choice, e.g. `C:\Tools\RipNamer`.
2. Install Python, then in that folder run `pip install -r requirements.txt`.
3. Install MKVToolNix, Tesseract and (recommended) ffmpeg.
4. Double-click **`start.bat`** (or run `python app.py`). The app opens in your browser at `http://127.0.0.1:8765`.
5. Enter your API keys on the **Settings** tab. The **Setup** tab shows whether everything is installed.

## Usage

1. **Series** – search by name, IMDb link or IMDb ID and pick the series.
2. **Season** – every season shows its number of episodes. The season is never selected automatically: if the folder name matches a season, it is only outlined and has to be clicked.
3. **Folder** – type the path of the season folder (network paths like `\\SERVER\Media\Show\Season 8` work) or click *Browse …*. Sub-folders such as `CD1`, `CD2` are included; an existing `extras` folder is skipped. Series and season are suggested from the folder name. When you pick another folder, the season has to be chosen again.
4. **Start scan** – progress is shown live. Afterwards you see per file: detected episode, accuracy, status, new name, **▶ Play** and **IMDb ↗**. Sort the list, hide extras, or change any assignment with the drop-down.
5. **Rename all** – episodes go into the season folder, extras into `extras/<CD folder>/` as `Staffel 8 - Extras 01.mkv` …, empty CD folders are removed. **Undo** restores everything.

Status meanings: **reliable** · **by elimination** (no reference subtitles for that episode, but all others matched – worth a quick check) · **uncertain** (not renamed unless you choose an episode) · **→ Extras**.

### Command line

```
python series_renamer.py "\\SERVER\Media\The Big Bang Theory\Season 7"              # preview only
python series_renamer.py "…\Season 7" --serie "The Big Bang Theory" --ausfuehren     # rename
python series_renamer.py "…\Season 7" --rueckgaengig                                  # undo
```

Options: `--serie NAME`, `--staffel N` (season), `--tmdb-id ID`, `--ausfuehren` (execute), `--auch-unsichere` (also rename uncertain matches), `--rueckgaengig` (undo). The season is detected from folder names like `Season 7`, `Staffel 7` or `S07`. Command-line output is in German.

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
| `player`, `tesseract`, `mkvtoolnix_ordner`, `ffmpeg` | | program paths (empty = search automatically) |

## Files and privacy

```
RipNamer/
├── start.bat              start the app (Windows)
├── app.py                 small local web server for the UI (only reachable from this PC)
├── app.html               the UI
├── series_renamer.py      core logic and command line
├── requirements.txt       Python packages
├── LICENSE                MIT license
├── config.ini             your settings and API keys – never share or publish this file
└── data/                  created by the program
    ├── cache/subs/        downloaded subtitles (<TMDB-ID>/S07_en/E01.srt …)
    ├── cache/ocr/         recognized text per MKV (makes re-scans fast)
    ├── log.txt            detailed log of the last run
    ├── api_counter.json   API request counter shown in the footer
    └── ui_state.json      last folder and series
```

Each renamed folder gets a `rename_log.csv` that makes **Undo** possible.

- **Encryption:** with `verschluesseln = ja`, API keys and password are encrypted with Windows DPAPI – only your Windows account on this PC can read them. This protects the file if it ends up in a backup, cloud folder or network share; it does not protect against malware running under your account. When you move the program to another PC, enter the keys again.
- **Network:** the UI server listens on `127.0.0.1` only. The program contacts TMDB and the subtitle services you configured, nothing else.

## Troubleshooting

- **Look at `data/log.txt`** – it lists every file with its length, the chosen subtitle track, timing, the start of the recognized text and the final decision.
- *"keine lesbare Untertitelspur"* – the file has no subtitle track in the configured language. Files with **no** subtitles at all are treated as extras.
- *Everything is "uncertain"* – check that the subtitle language matches (`sprache`) and that Tesseract has that language installed (Setup tab).
- *Episodes treated as extras* – check the runtime shown next to the season; very long double episodes can exceed 1.7 × the runtime. Choose the episode manually in the drop-down.
- *OpenSubtitles daily limit* – already downloaded subtitles are kept; run the scan again the next day, or add SubDL/SubSource keys.

## Limitations

- Needs a subtitle track in the MKV (DVD/Blu-ray image subtitles or text). Episodes without any subtitles cannot be identified.
- OCR is tuned for typical white/grey subtitles; unusual coloured or italic subtitles may be recognized less well (detection still works with partly wrong text).
- Double episodes stored as one file are not split.

## Credits

This product uses the [TMDB](https://www.themoviedb.org/) API but is not endorsed or certified by TMDB.
Subtitles are provided by [SubDL](https://subdl.com), [Gestdown](https://www.gestdown.info) / Addic7ed,
[SubSource](https://subsource.net) and [OpenSubtitles](https://www.opensubtitles.com).
Uses [MKVToolNix](https://mkvtoolnix.download), [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) and [FFmpeg](https://ffmpeg.org).
Please respect the terms of use of these services.

## License

MIT License – see [LICENSE](LICENSE). Use at your own risk, without any warranty.

This program only renames existing MKV files. It does not circumvent any copy protection and contains no function to do so.
