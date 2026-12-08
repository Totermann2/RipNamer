#!/usr/bin/env python3
"""
RipNamer – Programmkern und Kommandozeile
==================================================

Erkennt Serienfolgen in MKV-Dateien (z. B. von DVD/Blu-ray) anhand ihrer Untertitel und benennt sie
Jellyfin/Plex-gerecht um:  "Serie - S07E01 - Folgentitel.mkv"

Ablauf
  1. Folgenliste (Nummer, Titel, Laufzeit) von TMDB holen
  2. Vergleichs-Untertitel der Staffel laden (SubDL, Gestdown, SubSource, OpenSubtitles)
  3. Untertitelspur jeder MKV lesen – Bild-Untertitel (VobSub/PGS) per OCR (Tesseract) –,
     zuerst nur die ersten Minuten (ffmpeg), bei Unsicherheit die ganze Datei
  4. Texte vergleichen und jede Datei einer Folge zuordnen
  5. Umbenennen, Extras in den extras-Ordner, alles rückgängig machbar

Die Oberfläche (app.py) nutzt dieselben Funktionen.
Alle Daten (Zwischenspeicher, Protokoll …) liegen im Unterordner "data" neben diesem Skript.

Benötigt: Python 3.9+, requests, Pillow, MKVToolNix, Tesseract-OCR, optional ffmpeg
"""

import argparse
import concurrent.futures
import configparser
import csv
import datetime
import hashlib
import io
import json
import math
import os
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("Missing: requests  ->  pip install requests pillow")
try:
    from PIL import Image
except ImportError:
    sys.exit("Missing: Pillow  ->  pip install requests pillow")

VERSION = "1.13"
if getattr(sys, "frozen", False):   # als RipNamer.exe gestartet (PyInstaller)
    SKRIPT_ORDNER = Path(sys.executable).resolve().parent          # Daten und config.ini neben der EXE
    RESSOURCEN_ORDNER = Path(getattr(sys, "_MEIPASS", SKRIPT_ORDNER))  # app.html und assets aus der EXE
else:
    SKRIPT_ORDNER = Path(__file__).resolve().parent
    RESSOURCEN_ORDNER = SKRIPT_ORDNER
CONFIG_DATEI = SKRIPT_ORDNER / "config.ini"
# Mitgelieferte Programme (Windows-Paket): tools/ffmpeg, tools/mkvtoolnix, tools/tesseract neben der EXE
TOOLS_ORDNER = [SKRIPT_ORDNER / "tools", RESSOURCEN_ORDNER / "tools"]

# Ohne Konsolenfenster (RipNamer.exe) gibt es kein stdout – Ausgaben gehen dann nur ins Protokoll
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
if os.name == "nt":
    # ffmpeg, Tesseract und mkvextract sollen kein schwarzes Fenster aufblitzen lassen
    class _OhneFenster(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("creationflags", 0x08000000)   # CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)
    subprocess.Popen = _OhneFenster
DATEN_ORDNER = SKRIPT_ORDNER / "data"           # alles, was das Programm selbst anlegt
CACHE_ORDNER = DATEN_ORDNER / "cache"           # Untertitel (subs/) und OCR-Ergebnisse (ocr/)
TESSDATA_ORDNER = DATEN_ORDNER / "tessdata"     # selbst heruntergeladene Tesseract-Sprachpakete
PROTOKOLL_DATEI = DATEN_ORDNER / "log.txt"     # ausführliches Protokoll des aktuellen/letzten Laufs
PROTOKOLL_ORDNER = DATEN_ORDNER / "logs"        # ältere Protokolle (zusammen höchstens log_max_mb)
ALTE_DATEN_ORDNER = [Path.home() / ".serien_umbenennen",  # frühere Versionen speicherten hier …
                     SKRIPT_ORDNER / "daten"]               # … und hier (deutsche Dateinamen)
ALTE_DATEINAMEN = {"protokoll.txt": "log.txt", "api_zaehler.json": "api_counter.json",
                   "oberflaeche.json": "ui_state.json"}
LOG_NAME = "rename_log.csv"                     # liegt im Serienordner, für "Rückgängig"
LOG_NAME_ALT = "umbenennen_log.csv"             # so hieß es in früheren Versionen
TMP_PREFIX = "__rename_"                        # Zwischenname beim Umbenennen
EXTRAS_MUSTER = "Staffel {staffel} - Extras {nr}"  # Standardname für Extras ({nr} zweistellig)
EXTRAS_ORDNER = "extras"                        # Jellyfin/Plex erkennen diesen Ordnernamen
SPECIALS_ORDNER = "Season 00"
BEGLEIT_ENDUNGEN = (".srt", ".ass", ".ssa", ".vtt", ".sub", ".idx", ".sup")   # Untertitel neben einer Folge                   # Jellyfin: Specials (Staffel 0) gehören in diesen Ordner
USER_AGENT = f"RipNamer v{VERSION}"

CONFIG_VORLAGE = """\
[tmdb]
# API-Schlüssel (v3) ODER Lese-Token (v4, beginnt mit "eyJ") von https://www.themoviedb.org/settings/api
api_key =

[opensubtitles]
# API-Key von https://www.opensubtitles.com/consumers  (+ dein normaler Login für mehr Downloads)
api_key =
username =
password =

[subdl]
# API-Key von https://subdl.com/panel/api  (optional, kann ganze Staffeln auf einmal liefern)
api_key =

[subsource]
# API-Key von https://subsource.net  (optional, Konto -> API)
api_key =

[gestdown]
# Gestdown (Addic7ed-Untertitel) braucht kein Konto. Auf "nein" setzen zum Abschalten.
aktiv = ja

[allgemein]
# API-Schlüssel und Passwort verschlüsselt speichern (Windows-Datenschutz, nur dein Konto kann sie lesen)
verschluesseln = ja
# Sprache der Untertitel in der MKV und der heruntergeladenen Untertitel
sprache = en
# Sprache der Folgentitel im Dateinamen (TMDB-Code)
titel_sprache = en-US
# Schnell-Modus: erst nur die ersten X Minuten lesen. Nur wenn das Ergebnis unsicher ist,
# wird die ganze Datei gelesen und ALLE Untertitel verglichen.
schnell_minuten = 3
# Ab dieser Übereinstimmung (und diesem Abstand zur zweitbesten Folge) reicht der Anfang
schnell_min_score = 0.50
schnell_min_abstand = 0.25
# gruendlich = ja -> immer die ganze Datei lesen und alle Untertitel vergleichen
gruendlich = nein
# Pfad zu ffmpeg (leer lassen, wenn per winget installiert oder im PATH)
ffmpeg =
# Erkannte Folgen aus CD-Unterordnern in den Staffelordner verschieben (ja/nein)
folgen_in_staffelordner = ja
# Übersprungene Titel ("Alle abspielen", kurze Clips) nach extras/CD1 ... verschieben (ja/nein)
extras_verschieben = ja
# Name für Extras: {staffel} = Staffelnummer, {nr} = laufende Nummer (zweistellig)
extras_name = Staffel {staffel} - Extras {nr}
# Programm zum Abspielen in der Oberfläche (leer = Standardprogramm für .mkv, z. B. VLC)
player =
# Pfade zu den Programmen (leer lassen, wenn sie im PATH sind)
tesseract = C:\\Program Files\\Tesseract-OCR\\tesseract.exe
mkvtoolnix_ordner = C:\\Program Files\\MKVToolNix
# Ab welcher Übereinstimmung eine Zuordnung als sicher gilt
min_score = 0.15
min_abstand = 0.05
# Wie viele Dateien gleichzeitig gelesen werden (Texterkennung). 1 = eine nach der anderen
parallel = 3
# Extras mit den Specials (Staffel 0) bei TMDB vergleichen und Treffer als S00Exx benennen (ja/nein)
specials_suchen = ja
# Wohin erkannte Specials kommen: staffel = in den Staffelordner (bei der Staffel, zu der sie gehören),
# season00 = in einen eigenen Ordner "Season 00" neben den Staffeln (offizielle Jellyfin-Empfehlung)
specials_ordner = staffel
# Erkannte Untertitel als .srt neben die Folge legen ("Folge.en.srt"). Jellyfin muss Bild-Untertitel dann nicht
# ins Bild einbrennen. Kostet beim Scan etwas Zeit, weil jede erkannte Folge einmal ganz gelesen wird (ja/nein)
srt_speichern = ja
# Ergebnis mit TheDiscDB (thediscdb.com) vergleichen – dort steht für viele Blu-rays, welcher Titel welche Folge ist.
# Abweichungen werden als „unsicher“ markiert (ja/nein)
discdb = ja
# Ältere Protokolle in data/logs aufheben – zusammen höchstens so viele MB
log_max_mb = 500
"""

SPRACHE_3 = {"en": "eng", "de": "deu", "fr": "fra", "es": "spa", "it": "ita", "nl": "nld"}
SPRACHE_NAME = {"en": "English", "de": "German", "fr": "French", "es": "Spanish",
                "it": "Italian", "nl": "Dutch"}
SPRACHE_2_ALT = {"eng": "en", "ger": "de", "deu": "de", "fre": "fr", "fra": "fr",
                 "spa": "es", "ita": "it", "dut": "nl", "nld": "nl"}


# --------------------------------------------------------------------------- #
#  Hilfsfunktionen
# --------------------------------------------------------------------------- #

PROTOKOLL = None  # offene Protokolldatei (data/log.txt)


def info(text=""):
    print(text, flush=True)
    log(text)


def ohne_schluessel(text):
    """Entfernt API-Schlüssel aus Fehlermeldungen und Adressen (z. B. ...?api_key=geheim)."""
    return re.sub(r"(api_key=|apikey=|token=)[^&\s)'\"]+", r"\1***", str(text), flags=re.I)


def log(text=""):
    """Schreibt nur ins Protokoll (Details für die Fehlersuche)."""
    text = ohne_schluessel(text)
    if PROTOKOLL:
        PROTOKOLL.write(f"{time.strftime('%H:%M:%S')} {text}\n")
        PROTOKOLL.flush()


GEHEIME_FELDER = {("tmdb", "api_key"), ("opensubtitles", "api_key"), ("opensubtitles", "username"),
                  ("opensubtitles", "password"), ("subdl", "api_key"), ("subsource", "api_key")}
DPAPI_PREFIX = "dpapi:"
NICHT_ENTSCHLUESSELBAR = set()   # Felder, die beim letzten Laden nicht entschlüsselt werden konnten


def _dpapi(daten, verschluesseln):
    """Windows-Datenschutz (DPAPI): nur dieses Windows-Benutzerkonto kann es wieder lesen."""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    puffer = ctypes.create_string_buffer(daten, len(daten))
    ein = BLOB(len(daten), ctypes.cast(puffer, ctypes.POINTER(ctypes.c_char)))
    aus = BLOB()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    if verschluesseln:
        ok = crypt32.CryptProtectData(ctypes.byref(ein), ctypes.c_wchar_p("RipNamer"), None, None,
                                      None, 0x01, ctypes.byref(aus))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(ein), None, None, None, None, 0x01, ctypes.byref(aus))
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(aus.pbData, aus.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(aus.pbData, ctypes.c_void_p))


def geheim_verschluesseln(text):
    """Gibt 'dpapi:…' zurück – oder den Klartext, wenn das nicht geht (z. B. nicht Windows)."""
    if not text or sys.platform != "win32":
        return text
    try:
        import base64
        roh = _dpapi(text.encode("utf-8"), True)
        if _dpapi(roh, False).decode("utf-8") != text:  # Gegenprobe
            raise RuntimeError("Gegenprobe fehlgeschlagen")
        return DPAPI_PREFIX + base64.b64encode(roh).decode("ascii")
    except Exception as e:
        log(f"Encryption not possible, saving plain text: {e}")
        return text


def geheim_entschluesseln(wert):
    if not wert or not wert.startswith(DPAPI_PREFIX):
        return wert
    import base64
    try:
        return _dpapi(base64.b64decode(wert[len(DPAPI_PREFIX):]), False).decode("utf-8")
    except Exception as e:
        log(f"Decryption failed: {e}")
        raise RuntimeError("Ein gespeicherter Schlüssel lässt sich nicht entschlüsseln (anderer PC oder "
                           "Windows-Konto?). Bitte in den Einstellungen neu eingeben.")


def lade_config(beenden=True):
    if not CONFIG_DATEI.exists():
        CONFIG_DATEI.write_text(CONFIG_VORLAGE, encoding="utf-8")
        if beenden:
            sys.exit(f"config.ini wurde angelegt: {CONFIG_DATEI}\n"
                     f"Bitte API-Schlüssel eintragen (oder die Oberfläche benutzen) und erneut starten.")
    cfg = configparser.ConfigParser(interpolation=None)  # '%' in Passwörtern erlaubt
    cfg.read(CONFIG_DATEI, encoding="utf-8")
    NICHT_ENTSCHLUESSELBAR.clear()
    for abschnitt, feld in GEHEIME_FELDER:
        if cfg.has_option(abschnitt, feld):
            try:
                cfg.set(abschnitt, feld, geheim_entschluesseln(cfg.get(abschnitt, feld)))
            except RuntimeError as e:
                if not NICHT_ENTSCHLUESSELBAR:
                    info(f"Note: {e}")
                NICHT_ENTSCHLUESSELBAR.add(f"{abschnitt}.{feld}")
                cfg.set(abschnitt, feld, "")
    return cfg


def config_schreiben(werte, verschluesseln=True):
    """werte: {abschnitt: {feld: wert}} (Klartext). Baut die config.ini aus der Vorlage neu auf,
    damit alle Erklär-Kommentare erhalten bleiben. Nicht angegebene Felder behalten ihren Wert."""
    alt = configparser.ConfigParser(interpolation=None)
    if CONFIG_DATEI.exists():
        alt.read(CONFIG_DATEI, encoding="utf-8")  # roh, d. h. noch verschlüsselt
    text, abschnitt, zeilen = CONFIG_VORLAGE, None, []
    for zeile in text.splitlines():
        m_ab = re.match(r"^\[(\w+)\]", zeile)
        m_feld = re.match(r"^(\w+)\s*=", zeile)
        if m_ab:
            abschnitt = m_ab.group(1)
        elif m_feld and abschnitt:
            feld = m_feld.group(1)
            if feld in werte.get(abschnitt, {}):
                wert = str(werte[abschnitt][feld] if werte[abschnitt][feld] is not None else "").strip()
                if (abschnitt, feld) in GEHEIME_FELDER and verschluesseln:
                    wert = geheim_verschluesseln(wert)
            elif alt.has_option(abschnitt, feld):
                wert = alt.get(abschnitt, feld)
                if (abschnitt, feld) in GEHEIME_FELDER and verschluesseln and not wert.startswith(DPAPI_PREFIX):
                    wert = geheim_verschluesseln(wert)
                elif (abschnitt, feld) in GEHEIME_FELDER and not verschluesseln and wert.startswith(DPAPI_PREFIX):
                    wert = geheim_entschluesseln(wert)
            else:
                zeilen.append(zeile)
                continue
            zeile = f"{feld} = {wert}" if wert != "" else f"{feld} ="
        zeilen.append(zeile)
    CONFIG_DATEI.write_text("\n".join(zeilen) + "\n", encoding="utf-8")


def mitgeliefert(name):
    """Pfad eines mitgelieferten Programms (tools/<name>.exe oder tools/<unterordner>/<name>.exe) oder None."""
    for t in TOOLS_ORDNER:
        if not t.is_dir():
            continue
        for k in [t / (name + ".exe"), t / name] + [u / (name + ".exe") for u in sorted(t.iterdir()) if u.is_dir()] \
                + [u / "bin" / (name + ".exe") for u in sorted(t.iterdir()) if u.is_dir()]:
            if k.is_file():
                return k
    return None


def _pfad_merken(name, pfad):
    """Mitgeliefertes Tesseract: Sprachdateien liegen in tools/tesseract/tessdata."""
    if name == "tesseract" and pfad and mitgeliefert("tesseract") and Path(pfad) == mitgeliefert("tesseract"):
        os.environ["TESSDATA_PREFIX"] = str(Path(pfad).parent / "tessdata")
    return pfad


def finde_programm(name, ordner=""):
    """Sucht ein Programm im angegebenen Ordner, unter den mitgelieferten Programmen oder im PATH."""
    kandidaten = []
    if ordner:
        p = Path(ordner)
        if p.is_file():
            kandidaten.append(p)
        else:
            kandidaten += [p / name, p / (name + ".exe")]
    if mitgeliefert(name):
        kandidaten.append(mitgeliefert(name))
    for k in kandidaten:
        if k.exists():
            return _pfad_merken(name, str(k))
    gefunden = shutil.which(name)
    if gefunden:
        return gefunden
    sys.exit(f"Programm nicht gefunden: {name}  (Pfad in config.ini prüfen)")


def finde_programm_optional(name, pfad=""):
    """Wie finde_programm, aber ohne Abbruch (None, wenn nicht da). Sucht auch im winget-Ordner."""
    kandidaten = []
    if pfad:
        p = Path(pfad)
        kandidaten += [p] if p.suffix else [p / name, p / (name + ".exe")]
    if mitgeliefert(name):
        kandidaten.append(mitgeliefert(name))
    lokal = os.environ.get("LOCALAPPDATA")
    if lokal:
        kandidaten.append(Path(lokal) / "Microsoft" / "WinGet" / "Links" / (name + ".exe"))
    for k in kandidaten:
        if k.is_file():
            return _pfad_merken(name, str(k))
    return shutil.which(name)


def ist_ja(wert):
    return str(wert or "").strip().lower() in ("ja", "yes", "1", "true", "on")


def dateiname_sauber(text):
    text = re.sub(r"(?<=\d):(?=\d)", "-", text)   # Uhrzeiten: „1:23:45“ -> „1-23-45“ (Doppelpunkt ist verboten)
    text = re.sub(r'[<>:"/\\|?*]', "", text)
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    return text


def staffel_aus_ordner(ordner):
    m = re.search(r"(?:season|staffel|s)\s*0*(\d{1,2})\b", ordner.name, re.I)
    return int(m.group(1)) if m else None


def episode_aus_dateiname(name):
    m = re.search(r"[Ss](\d{1,2})[ ._-]?[EeXx](\d{1,3})", name)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r"\b(\d{1,2})x(\d{2})\b", name)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None


def folgen_aus_dateiname(name):
    """Wie episode_aus_dateiname, erkennt aber auch Doppelfolgen (S01E01E02, S01E01-E02, S01E01-02).
    Gibt (staffel, [folgen], text_nach_der_nummer) zurück oder None."""
    m = re.search(r"[Ss](\d{1,2})[ ._-]?[Ee](\d{1,3})", name)
    if not m:   # ausgeschrieben: „Game Of Thrones Season 1 E01“, „Staffel 2 Folge 3“
        m = re.search(r"(?:season|staffel)[ ._-]*(\d{1,2})[ ._-]*(?:e|ep|episode|folge)[ ._-]*(\d{1,3})(?!\d)",
                      name, re.I)
    if not m:
        m = re.search(r"\b(\d{1,2})x(\d{2})\b", name)
        return (int(m.group(1)), [int(m.group(2))], name[m.end():]) if m else None
    staffel, folgen, ende = int(m.group(1)), [int(m.group(2))], m.end()
    while True:  # weitere Folgen direkt dahinter – nur fortlaufende Nummern (sonst z. B. „-720p“)
        w = re.match(r"(?:[ ._]?-[ ._]?|[ ._]?)[Ee](\d{1,3})|-(\d{1,3})(?!\d)(?![pPiI])", name[ende:])
        if not w:
            break
        nr = int(w.group(1) or w.group(2))
        if not folgen[-1] < nr <= folgen[-1] + 3:
            break
        folgen.append(nr)
        ende += w.end()
    return staffel, folgen, name[ende:]


# --------------------------------------------------------------------------- #
#  Text-Normalisierung und Vergleich
# --------------------------------------------------------------------------- #

def srt_zu_text(roh):
    zeilen = []
    for z in roh.splitlines():
        z = z.strip()
        if not z or z.isdigit() or "-->" in z:
            continue
        z = re.sub(r"<[^>]+>|\{[^}]*\}", "", z)
        zeilen.append(z)
    return "\n".join(zeilen)


def lese_textdatei(pfad_oder_bytes):
    daten = pfad_oder_bytes if isinstance(pfad_oder_bytes, bytes) else Path(pfad_oder_bytes).read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return daten.decode(enc)
        except UnicodeDecodeError:
            continue
    return daten.decode("utf-8", errors="ignore")


def woerter(text):
    text = text.lower().replace("’", "'")
    return re.findall(r"[a-zäöüß0-9']+", text)


def bigramme(text):
    w = [x for x in woerter(text) if len(x) > 1 or x in ("i", "a")]
    return {(w[i], w[i + 1]) for i in range(len(w) - 1)}


class Abgleich:
    """Gewichteter Abgleich: Welcher Anteil der OCR-Wortpaare kommt in der Referenz vor?
    Wortpaare, die in allen Folgen vorkommen (Intro, Floskeln), zählen kaum."""

    def __init__(self, referenzen):  # {episode_nr: text}
        self.ref = {ep: bigramme(t) for ep, t in referenzen.items()}
        n = len(self.ref)
        df = {}
        for s in self.ref.values():
            for b in s:
                df[b] = df.get(b, 0) + 1
        self.idf = {b: math.log((n + 1) / (d + 0.5)) for b, d in df.items()}
        self.idf_unbekannt = math.log((n + 1) / 0.5)

    def bewerte(self, text):
        probe = bigramme(text)
        if not probe:
            return {ep: 0.0 for ep in self.ref}
        gewichte = {b: self.idf.get(b, self.idf_unbekannt) for b in probe}
        gesamt = sum(gewichte.values())
        return {ep: sum(g for b, g in gewichte.items() if b in s) / gesamt
                for ep, s in self.ref.items()}


def zuordnen(scores):
    """scores: {datei: {ep: score}} -> {datei: ep}. Höchste Werte zuerst, jede Folge nur einmal."""
    paare = sorted(((sc, d, ep) for d, eps in scores.items() for ep, sc in eps.items()),
                   reverse=True)
    belegt_d, belegt_ep, ergebnis = set(), set(), {}
    for sc, d, ep in paare:
        if d in belegt_d or ep in belegt_ep or sc <= 0:
            continue
        ergebnis[d] = ep
        belegt_d.add(d)
        belegt_ep.add(ep)
    return ergebnis


# --------------------------------------------------------------------------- #
#  PGS (Blu-ray-Untertitel) lesen
# --------------------------------------------------------------------------- #

def lese_pgs(daten):
    """Zerlegt eine .sup-Datei in Anzeige-Sets. Gibt Liste von Bildbeschreibungen zurück:
    [pts, [(breite, hoehe, rle_bytes)], palette_dict, ende_pts oder None]"""
    pos, n = 0, len(daten)
    objekte, paletten = {}, {}
    pcs = None
    ergebnisse = []
    letzte_signatur = None
    while pos + 13 <= n:
        if daten[pos:pos + 2] != b"PG":
            nxt = daten.find(b"PG", pos + 1)
            if nxt < 0:
                break
            pos = nxt
            continue
        pts = struct.unpack(">I", daten[pos + 2:pos + 6])[0]
        typ = daten[pos + 10]
        groesse = struct.unpack(">H", daten[pos + 11:pos + 13])[0]
        seg = daten[pos + 13:pos + 13 + groesse]
        pos += 13 + groesse

        if typ == 0x16 and len(seg) >= 11:  # PCS
            zustand = seg[7]
            if zustand & 0x80:  # Epochenstart -> alte Objekte verwerfen
                objekte.clear()
            anzahl = seg[10]
            refs, p = [], 11
            for _ in range(anzahl):
                if p + 8 > len(seg):
                    break
                obj_id = struct.unpack(">H", seg[p:p + 2])[0]
                crop = seg[p + 3]
                refs.append(obj_id)
                p += 16 if crop & 0x80 else 8
            pcs = {"pts": pts, "palette": seg[9], "objekte": refs}
        elif typ == 0x14 and len(seg) >= 2:  # PDS
            pal = paletten.setdefault(seg[0], {})
            for i in range(2, len(seg) - 4, 5):
                pal[seg[i]] = (seg[i + 1], seg[i + 4])  # (Y, Alpha)
        elif typ == 0x15 and len(seg) >= 4:  # ODS
            obj_id = struct.unpack(">H", seg[0:2])[0]
            version, flag = seg[2], seg[3]
            if flag & 0x80:
                b, h = struct.unpack(">HH", seg[7:11])
                objekte[obj_id] = {"b": b, "h": h, "v": version, "daten": bytearray(seg[11:])}
            elif obj_id in objekte:
                objekte[obj_id]["daten"] += seg[4:]
        elif typ == 0x80:  # END
            if pcs and pcs["objekte"]:
                teile = [objekte[o] for o in pcs["objekte"] if o in objekte]
                signatur = tuple((id(t), t["v"]) for t in teile)
                if teile and signatur != letzte_signatur:
                    if ergebnisse and ergebnisse[-1][3] is None:   # neues Bild ersetzt das vorige
                        ergebnisse[-1][3] = pcs["pts"]
                    ergebnisse.append([pcs["pts"],
                                       [(t["b"], t["h"], bytes(t["daten"])) for t in teile],
                                       dict(paletten.get(pcs["palette"], {})), None])
                    letzte_signatur = signatur
            elif pcs is not None:
                if ergebnisse and ergebnisse[-1][3] is None:       # leeres Bild = Untertitel ausblenden
                    ergebnisse[-1][3] = pcs["pts"]
                letzte_signatur = None
            pcs = None
    return ergebnisse


def pgs_zeiten(sets):
    """Start/Ende (Sekunden) der Anzeige-Sets aus lese_pgs. PTS läuft mit 90 kHz."""
    zeiten = []
    for pts, _, _, ende in sets:
        start = pts / 90000
        stopp = ende / 90000 if ende is not None and ende > pts else start + 3
        zeiten.append((start, min(stopp, start + 10)))
    return zeiten


def rle_dekodieren(b, h, rle):
    pixel = bytearray()
    zeilenstart = 0
    i, n = 0, len(rle)
    while i < n:
        c = rle[i]
        i += 1
        if c:
            pixel.append(c)
            continue
        if i >= n:
            break
        f = rle[i]
        i += 1
        if f == 0:  # Zeilenende -> auf volle Breite auffüllen bzw. kürzen
            soll_ende = zeilenstart + b
            if len(pixel) < soll_ende:
                pixel.extend(b"\x00" * (soll_ende - len(pixel)))
            else:
                del pixel[soll_ende:]
            zeilenstart = soll_ende
            continue
        art = f >> 6
        if art == 0:
            anz, farbe = f & 0x3F, 0
        elif art == 1:
            anz, farbe = ((f & 0x3F) << 8) | rle[i], 0
            i += 1
        elif art == 2:
            anz, farbe = f & 0x3F, rle[i]
            i += 1
        else:
            anz, farbe = ((f & 0x3F) << 8) | rle[i], rle[i + 1]
            i += 2
        pixel.extend(bytes([farbe]) * anz)
    soll = b * h
    if len(pixel) < soll:
        pixel.extend(b"\x00" * (soll - len(pixel)))
    return bytes(pixel[:soll])


def pgs_bild(teile, palette):
    """Baut ein Schwarz-auf-Weiß-Bild (für OCR) aus den Objekten eines Anzeige-Sets."""
    lut = bytearray(255 for _ in range(256))
    for idx, (y, alpha) in palette.items():
        if alpha >= 128 and y >= 100:  # heller, deckender Pixel = Schriftfüllung
            lut[idx] = 0
    bilder = []
    for b, h, rle in teile:
        if b == 0 or h == 0:
            continue
        px = rle_dekodieren(b, h, rle).translate(bytes(lut))
        bilder.append(Image.frombytes("L", (b, h), px))
    if not bilder:
        return None
    breite = max(i.width for i in bilder)
    gesamt = Image.new("L", (breite, sum(i.height for i in bilder)), 255)
    y = 0
    for i in bilder:
        gesamt.paste(i, (0, y))
        y += i.height
    box = Image.eval(gesamt, lambda v: 255 - v).getbbox()
    return gesamt.crop(box) if box else None


# --------------------------------------------------------------------------- #
#  VobSub (DVD-Untertitel) lesen: .idx (Farbpalette) + .sub (MPEG-PS mit SPU-Paketen)
# --------------------------------------------------------------------------- #

def lese_idx_palette(text):
    """16 RGB-Farben aus der .idx-Datei."""
    m = re.search(r"^palette:\s*(.+)$", text, re.M | re.I)
    if not m:
        return [(i * 17, i * 17, i * 17) for i in range(16)]
    farben = []
    for teil in m.group(1).split(","):
        teil = teil.strip()
        try:
            farben.append((int(teil[0:2], 16), int(teil[2:4], 16), int(teil[4:6], 16)))
        except ValueError:
            farben.append((0, 0, 0))
    return (farben + [(0, 0, 0)] * 16)[:16]


def lese_idx_zeiten(text):
    """Startzeiten (Sekunden) der Untertitel aus der .idx-Datei – in derselben Reihenfolge wie die Pakete."""
    zeiten = []
    for m in re.finditer(r"^timestamp:\s*(-?)(\d+):(\d+):(\d+):(\d+)", text, re.M | re.I):
        wert = int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4)) + int(m.group(5)) / 1000
        zeiten.append(-wert if m.group(1) else wert)
    return zeiten


def spu_zeiten(spu):
    """(Beginn, Ende) relativ zum Paket in Sekunden aus den SPU-Steuerbefehlen; Ende None, wenn unbekannt."""
    if len(spu) < 4:
        return 0.0, None
    pos, gesehen = struct.unpack(">H", spu[2:4])[0], set()
    beginn, ende = 0.0, None
    while pos + 4 <= len(spu) and pos not in gesehen:
        gesehen.add(pos)
        verzoegerung = struct.unpack(">H", spu[pos:pos + 2])[0] * 1024 / 90000
        naechste = struct.unpack(">H", spu[pos + 2:pos + 4])[0]
        i = pos + 4
        while i < len(spu):
            cmd = spu[i]
            i += 1
            if cmd == 0xFF:
                break
            elif cmd == 0x01:
                beginn = verzoegerung
            elif cmd == 0x02:
                ende = verzoegerung
            elif cmd in (0x03, 0x04):
                i += 2
            elif cmd == 0x05:
                i += 6
            elif cmd == 0x06:
                i += 4
            elif cmd != 0x00:
                break
        if naechste == pos:
            break
        pos = naechste
    return beginn, ende


def vobsub_pakete(daten):
    """Zerlegt eine .sub-Datei (MPEG-Programmstrom) und setzt die SPU-Pakete zusammen."""
    pos, n = 0, len(daten)
    puffer = {}  # Substream-ID -> [soll_groesse, bytearray]
    pakete = []
    while pos + 4 <= n:
        if daten[pos:pos + 3] != b"\x00\x00\x01":
            nxt = daten.find(b"\x00\x00\x01", pos + 1)
            if nxt < 0:
                break
            pos = nxt
            continue
        sid = daten[pos + 3]
        if sid == 0xBA:  # Pack-Header
            if pos + 14 > n:
                break
            if (daten[pos + 4] & 0xC0) == 0x40:  # MPEG-2
                pos += 14 + (daten[pos + 13] & 0x07)
            else:  # MPEG-1
                pos += 12
            continue
        if sid == 0xB9:  # Programmende
            pos += 4
            continue
        if pos + 6 > n:
            break
        laenge = struct.unpack(">H", daten[pos + 4:pos + 6])[0]
        ende = pos + 6 + laenge
        if sid == 0xBD and pos + 9 <= n:
            kopf = daten[pos + 8]
            start = pos + 9 + kopf
            if start < ende:
                sub = daten[start]
                nutz = daten[start + 1:ende]
                if 0x20 <= sub <= 0x3F:
                    p = puffer.get(sub)
                    if p is None or not p[1]:
                        if len(nutz) >= 2:
                            p = [struct.unpack(">H", nutz[0:2])[0], bytearray(nutz)]
                            puffer[sub] = p
                    else:
                        p[1] += nutz
                    if p is not None and p[0] and len(p[1]) >= p[0]:
                        pakete.append(bytes(p[1][:p[0]]))
                        puffer[sub] = None
        pos = ende
    return pakete


def spu_dekodieren(spu, palette16):
    """Dekodiert ein DVD-Untertitelbild (SPU) zu einem Schwarz-auf-Weiß-Bild für OCR."""
    if len(spu) < 4:
        return None
    ctrl = struct.unpack(">H", spu[2:4])[0]
    farb_idx, alpha = [0, 1, 2, 3], [0, 15, 15, 15]
    x1 = x2 = y1 = y2 = None
    off_oben = off_unten = None
    pos, gesehen = ctrl, set()
    while pos + 4 <= len(spu) and pos not in gesehen:
        gesehen.add(pos)
        naechste = struct.unpack(">H", spu[pos + 2:pos + 4])[0]
        i = pos + 4
        while i < len(spu):
            cmd = spu[i]
            i += 1
            if cmd == 0xFF:
                break
            elif cmd in (0x00, 0x01, 0x02):
                continue
            elif cmd == 0x03 and i + 2 <= len(spu):
                b0, b1 = spu[i], spu[i + 1]
                farb_idx = [b1 & 0x0F, b1 >> 4, b0 & 0x0F, b0 >> 4]
                i += 2
            elif cmd == 0x04 and i + 2 <= len(spu):
                b0, b1 = spu[i], spu[i + 1]
                alpha = [b1 & 0x0F, b1 >> 4, b0 & 0x0F, b0 >> 4]
                i += 2
            elif cmd == 0x05 and i + 6 <= len(spu):
                c = spu[i:i + 6]
                x1 = (c[0] << 4) | (c[1] >> 4)
                x2 = ((c[1] & 0x0F) << 8) | c[2]
                y1 = (c[3] << 4) | (c[4] >> 4)
                y2 = ((c[4] & 0x0F) << 8) | c[5]
                i += 6
            elif cmd == 0x06 and i + 4 <= len(spu):
                off_oben, off_unten = struct.unpack(">HH", spu[i:i + 4])
                i += 4
            else:
                break  # unbekannter Befehl
        if naechste == pos:
            break
        pos = naechste
    if None in (x1, x2, y1, y2, off_oben, off_unten):
        return None
    breite, hoehe = x2 - x1 + 1, y2 - y1 + 1
    if breite <= 0 or hoehe <= 0 or breite > 2000 or hoehe > 1200:
        return None

    # Welche der 4 Farben ist Schrift? Sichtbar (alpha > 0) und eher hell.
    hell = []
    for k in range(4):
        r, g, b = palette16[farb_idx[k]]
        hell.append(0.299 * r + 0.587 * g + 0.114 * b)
    sichtbar = [k for k in range(4) if alpha[k] > 0]
    if not sichtbar:
        return None
    if len(sichtbar) == 1:
        schrift = set(sichtbar)
    else:
        lo, hi = min(hell[k] for k in sichtbar), max(hell[k] for k in sichtbar)
        schrift = {k for k in sichtbar if hell[k] >= (lo + hi) / 2} if hi - lo > 20 else set(sichtbar)
    wert = bytes(0 if k in schrift else 255 for k in range(4))

    pixel = bytearray(b"\xff" * (breite * hoehe))

    def feld(offset, start_zeile):
        nib_pos = offset * 2  # Position in Halbbytes
        ende = ctrl * 2

        def nibble():
            nonlocal nib_pos
            if nib_pos >= ende:
                return 0
            b = spu[nib_pos // 2]
            v = (b >> 4) if nib_pos % 2 == 0 else (b & 0x0F)
            nib_pos += 1
            return v

        y = start_zeile
        while y < hoehe and nib_pos < ende:
            x = 0
            while x < breite:
                v = nibble()
                if v < 0x4:
                    v = (v << 4) | nibble()
                    if v < 0x10:
                        v = (v << 4) | nibble()
                        if v < 0x40:
                            v = (v << 4) | nibble()
                anz, farbe = v >> 2, v & 3
                if anz == 0:
                    anz = breite - x
                anz = min(anz, breite - x)
                if wert[farbe] == 0:
                    start = y * breite + x
                    pixel[start:start + anz] = b"\x00" * anz
                x += anz
            if nib_pos % 2:
                nib_pos += 1  # Zeilenende auf volles Byte
            y += 2

    feld(off_oben, 0)
    feld(off_unten, 1)
    bild = Image.frombytes("L", (breite, hoehe), bytes(pixel))
    box = Image.eval(bild, lambda v: 255 - v).getbbox()
    if not box:
        return None
    bild = bild.crop(box)
    # DVD-Untertitel sind klein (Schrift ~20 px) -> für OCR vergrößern
    return bild.resize((bild.width * 2, bild.height * 2), Image.LANCZOS)


# Tesseract nutzt sonst selbst mehrere Kerne – wenn wir mehrere Dateien gleichzeitig lesen, bremst das eher.
OCR_UMGEBUNG = {**os.environ, "OMP_THREAD_LIMIT": "1"}


def ocr_bilder_einzeln(bilder, tesseract, sprache3, pro_aufruf=12):
    """Mehrere Untertitelbilder untereinander auf ein Blatt legen und gemeinsam erkennen (schnell).
    Über die Wortpositionen (Tesseract-TSV) wird der Text wieder den einzelnen Bildern zugeordnet.
    Gibt eine Liste mit einem Text pro Bild zurück."""
    ergebnis = []
    for start in range(0, len(bilder), pro_aufruf):
        gruppe = bilder[start:start + pro_aufruf]
        rand = 25
        breite = max(i.width for i in gruppe) + 2 * rand
        hoehe = sum(i.height + rand for i in gruppe) + rand
        blatt = Image.new("L", (breite, hoehe), 255)
        bereiche, y = [], rand
        for i in gruppe:
            blatt.paste(i, (rand, y))
            bereiche.append((y - rand / 2, y + i.height + rand / 2))
            y += i.height + rand
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            blatt.save(tmp, "PNG")
            tmp_pfad = tmp.name
        try:
            # eigenes Sprachpaket (data/tessdata): dort gibt es den Konfig-Ordner „tsv“ nicht -> per -c einschalten
            tsv = (["--tessdata-dir", str(TESSDATA_ORDNER), "-l", sprache3, "--psm", "6", "-c", "tessedit_create_tsv=1"]
                   if (TESSDATA_ORDNER / f"{sprache3}.traineddata").exists()
                   else ["-l", sprache3, "--psm", "6", "tsv"])
            r = subprocess.run([tesseract, tmp_pfad, "stdout", *tsv],
                               env=OCR_UMGEBUNG, capture_output=True, text=True, encoding="utf-8", errors="ignore")
            if r.returncode != 0 and not r.stdout:
                raise RuntimeError(r.stderr.strip()[:300])
        finally:
            os.unlink(tmp_pfad)
        zeilen = [{} for _ in gruppe]   # pro Bild: (block, absatz, zeile) -> [Wörter], Reihenfolge bleibt
        for zeile in r.stdout.splitlines()[1:]:
            teile = zeile.split("\t")
            if len(teile) < 12 or teile[0] != "5" or not teile[11].strip():
                continue
            try:
                mitte = int(teile[7]) + int(teile[9]) / 2
            except ValueError:
                continue
            nr = next((k for k, (o, u) in enumerate(bereiche) if o <= mitte < u), None)
            if nr is not None:
                zeilen[nr].setdefault((teile[2], teile[3], teile[4]), []).append(teile[11])
        ergebnis += ["\n".join(" ".join(w) for w in z.values()) for z in zeilen]
    return ergebnis


def ocr_bilder(bilder, tesseract, sprache3, pro_aufruf=12):
    """Text aller Untertitelbilder (für den Vergleich)."""
    return "\n".join(t for t in ocr_bilder_einzeln(bilder, tesseract, sprache3, pro_aufruf) if t)


def srt_zeit(sek):
    ms = max(0, int(round(sek * 1000)))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def ocr_aufraeumen(text):
    """Typische Tesseract-Fehler in Untertiteln: senkrechter Strich statt großem I."""
    text = re.sub(r"(?<![A-Za-z0-9])\|(?![A-Za-z0-9])", "I", text)
    text = re.sub(r"(?<=\s)\|(?=[a-z'])|^\|(?=[a-z'])", "I", text, flags=re.M)
    text = re.sub(r"\bl(?=['’](m|ll|ve|d)\b)", "I", text)          # l'm -> I'm
    text = re.sub(r"(?<![\w'’])l(?=\s)", "I", text)                  # einzelnes l -> I
    return text.strip()


def srt_bauen(eintraege):
    """eintraege: [(start_sek, ende_sek, text)] -> Inhalt einer .srt-Datei (leere Texte fallen weg)."""
    bloecke, nr = [], 0
    eintraege = sorted((e for e in eintraege if e[2] and e[2].strip()), key=lambda e: e[0])
    zusammen = []   # gleicher Text direkt hintereinander (Blu-rays blenden oft in zwei Schritten ein) -> ein Eintrag
    for e in eintraege:
        if zusammen and zusammen[-1][2].strip() == e[2].strip() and e[0] - zusammen[-1][1] < 0.5:
            zusammen[-1] = (zusammen[-1][0], max(zusammen[-1][1], e[1]), zusammen[-1][2])
        else:
            zusammen.append(e)
    eintraege = zusammen
    for i, (start, ende, text) in enumerate(eintraege):
        if i + 1 < len(eintraege):
            ende = min(ende, eintraege[i + 1][0])   # nicht in den nächsten Untertitel hineinragen
        if ende <= start:
            ende = start + 1
        nr += 1
        bloecke.append(f"{nr}\n{srt_zeit(start)} --> {srt_zeit(ende)}\n{ocr_aufraeumen(text)}\n")
    return "\n".join(bloecke)


# --------------------------------------------------------------------------- #
#  MKV auslesen
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
#  Schnell: PGS-Untertitel direkt über den Index (Cues) der MKV lesen
# --------------------------------------------------------------------------- #
# Untertitel stecken zwischen Bild und Ton. ffmpeg/mkvextract müssen dafür die ganze Datei (bzw. die ersten
# Minuten) lesen – bei Blu-rays über das Netzwerk mehrere GB. MKVToolNix legt aber für jeden Untertitel einen
# Index-Eintrag (Cue) mit der genauen Position an. Damit werden nur die Untertitel selbst gelesen (ein paar MB).
# Klappt das nicht (kein Index, unbekanntes Format), wird wie bisher ffmpeg/mkvextract benutzt.

def _ebml_vint(f, ist_id=False):
    erstes = f.read(1)
    if not erstes:
        raise EOFError
    b = erstes[0]
    laenge = 1
    maske = 0x80
    while laenge <= 8 and not (b & maske):
        maske >>= 1
        laenge += 1
    if laenge > 8:
        raise ValueError("ungültige EBML-Zahl")
    rest = f.read(laenge - 1)
    if ist_id:
        return int.from_bytes(erstes + rest, "big")
    wert = b & (maske - 1)
    for x in rest:
        wert = (wert << 8) | x
    if wert == (1 << (7 * laenge)) - 1:
        return -1   # unbekannte Größe
    return wert


def _ebml_kinder(f, ende):
    """Liefert (id, daten_start, groesse) aller Elemente bis 'ende'."""
    while f.tell() < ende:
        try:
            eid = _ebml_vint(f, True)
            groesse = _ebml_vint(f)
        except EOFError:
            return
        start = f.tell()
        yield eid, start, groesse
        if groesse < 0:
            return
        f.seek(start + groesse)


def _ebml_uint(f, groesse):
    return int.from_bytes(f.read(groesse), "big") if groesse else 0


CUES_MAX_MB = 64   # so groß darf der Index höchstens sein


def _ohne_index(grund):
    log(f"  index not usable: {grund}")
    return None


# Fortschritt der Dateien, die gerade gelesen werden (für die Anzeige): {dateiname: "45 %" / "OCR" …}
LESE_STAND = {}


def lese_stand(datei, text=None):
    if text is None:
        LESE_STAND.pop(Path(datei).name, None)
    else:
        LESE_STAND[Path(datei).name] = text


def _mit_fortschritt(befehl, datei, prozent_aus_zeile, vorne=""):
    """Startet ein Programm und meldet dabei den Fortschritt (Prozent) für die Anzeige.
    Gibt (returncode, stdout, stderr) zurück."""
    proc = subprocess.Popen(befehl, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="ignore")
    fehler = []
    t = threading.Thread(target=lambda: fehler.append(proc.stderr.read()), daemon=True)
    t.start()
    ausgabe = []
    for zeile in proc.stdout:
        ausgabe.append(zeile)
        p = prozent_aus_zeile(zeile)
        if p is not None:
            lese_stand(datei, f"{vorne}{max(0, min(100, p)):.0f} %")
    proc.wait()
    t.join(5)
    return proc.returncode, "".join(ausgabe[-200:]), "".join(fehler)


def sup_anhaengen(vorne, hinten):
    """Zwei .sup-Stücke zusammenfügen; was hinten zeitlich schon vorne enthalten ist, fällt weg."""
    def segmente(daten):
        pos = 0
        while pos + 13 <= len(daten) and daten[pos:pos + 2] == b"PG":
            laenge = 13 + struct.unpack(">H", daten[pos + 11:pos + 13])[0]
            yield struct.unpack(">I", daten[pos + 2:pos + 6])[0], daten[pos:pos + laenge]
            pos += laenge
    letzte = max((pts for pts, _ in segmente(vorne)), default=-1)
    return vorne + b"".join(seg for pts, seg in segmente(hinten) if pts > letzte)


def pgs_ueber_cues(datei, spur_nummer, bis_sekunden=None, ab_sekunden=0):
    """Liest die PGS-Spur 'spur_nummer' (Matroska-Tracknummer) über den Index und gibt sie als .sup-Bytes
    zurück – oder None, wenn das nicht geht (dann normaler Weg)."""
    import zlib
    with open(datei, "rb") as f:
        dateiende = f.seek(0, 2)
        f.seek(0)
        segment_start = None
        for eid, start, groesse in _ebml_kinder(f, dateiende):
            if eid == 0x18538067:   # Segment
                segment_start = start
                segment_ende = start + groesse if groesse >= 0 else dateiende
                break
        if segment_start is None:
            return _ohne_index("no Matroska segment")
        # SeekHead am Anfang: wo liegen Info, Tracks und Cues?
        orte = {}
        f.seek(segment_start)
        for eid, start, groesse in _ebml_kinder(f, segment_ende):
            if eid == 0x114D9B74:   # SeekHead
                for sid, sstart, sgroesse in _ebml_kinder(f, start + groesse):
                    if sid != 0x4DBB:
                        continue
                    ziel_id = ziel_pos = None
                    for kid, kstart, kgroesse in _ebml_kinder(f, sstart + sgroesse):
                        if kid == 0x53AB:
                            ziel_id = int.from_bytes(f.read(kgroesse), "big")
                        elif kid == 0x53AC:
                            ziel_pos = _ebml_uint(f, kgroesse)
                    if ziel_id is not None and ziel_pos is not None:
                        orte.setdefault(ziel_id, segment_start + ziel_pos)
            elif eid in (0x1549A966, 0x1654AE6B, 0x1C53BB6B):
                orte[eid] = ("hier", start, groesse)   # Element liegt direkt hier
            elif eid == 0x1F43B675:
                break   # erster Cluster erreicht – SeekHead/Info/Tracks liegen davor

        def element(eid):
            o = orte.get(eid)
            if o is None:
                return None
            if isinstance(o, tuple):
                return o[1], o[2]
            f.seek(o)
            kid = _ebml_vint(f, True)
            groesse = _ebml_vint(f)
            return (f.tell(), groesse) if kid == eid and groesse >= 0 else None

        # Zeitskala
        skala = 1_000_000
        info_el = element(0x1549A966)
        if info_el:
            for kid, kstart, kgroesse in _ebml_kinder(f, info_el[0] + info_el[1]):
                if kid == 0x2AD7B1:
                    skala = _ebml_uint(f, kgroesse)
        # Spur: Kompression
        tracks = element(0x1654AE6B)
        if not tracks:
            return _ohne_index("no track list")
        f.seek(tracks[0])
        komp = None   # None = keine, ("zlib",) oder ("kopf", bytes)
        gefunden = False
        for eid, start, groesse in list(_ebml_kinder(f, tracks[0] + tracks[1])):
            if eid != 0xAE:
                continue
            nummer, codec, k = None, None, None
            f.seek(start)
            for kid, kstart, kgroesse in _ebml_kinder(f, start + groesse):
                if kid == 0xD7:
                    nummer = _ebml_uint(f, kgroesse)
                elif kid == 0x86:
                    codec = f.read(kgroesse).decode("ascii", "ignore")
                elif kid == 0x6D80:   # ContentEncodings
                    for cid, cstart, cgroesse in _ebml_kinder(f, kstart + kgroesse):
                        if cid != 0x6240:
                            continue
                        for eid2, s2, g2 in _ebml_kinder(f, cstart + cgroesse):
                            if eid2 == 0x5034:   # ContentCompression
                                algo, einst = 0, b""
                                for eid3, s3, g3 in _ebml_kinder(f, s2 + g2):
                                    if eid3 == 0x4254:
                                        algo = _ebml_uint(f, g3)
                                    elif eid3 == 0x4255:
                                        einst = f.read(g3)
                                if algo == 0:
                                    k = ("zlib",)
                                elif algo == 3:
                                    k = ("kopf", einst)
                                else:
                                    k = ("unbekannt",)
                            elif eid2 == 0x5035:   # ContentEncryption
                                k = ("unbekannt",)
            if nummer == spur_nummer:
                if codec != "S_HDMV/PGS" or (k and k[0] == "unbekannt"):
                    return _ohne_index(f"codec {codec} / compression {k}")
                komp, gefunden = k, True
                break
        if not gefunden:
            return _ohne_index(f"track {spur_nummer} not found")
        # Index lesen
        cues = element(0x1C53BB6B)
        if not cues or cues[1] > CUES_MAX_MB * 1024 * 1024:
            return _ohne_index("no cues" if not cues else f"cues too large ({cues[1]} B)")
        f.seek(cues[0])
        roh = io.BytesIO(f.read(cues[1]))
        positionen, spuren_im_index = [], set()
        for eid, start, groesse in _ebml_kinder(roh, cues[1]):
            if eid != 0xBB:
                continue
            zeit, punkte = 0, []
            for kid, kstart, kgroesse in _ebml_kinder(roh, start + groesse):
                if kid == 0xB3:
                    zeit = _ebml_uint(roh, kgroesse)
                elif kid == 0xB7:
                    spur = cluster = relativ = None
                    for pid, pstart, pgroesse in _ebml_kinder(roh, kstart + kgroesse):
                        if pid == 0xF7:
                            spur = _ebml_uint(roh, pgroesse)
                        elif pid == 0xF1:
                            cluster = _ebml_uint(roh, pgroesse)
                        elif pid == 0xF0:
                            relativ = _ebml_uint(roh, pgroesse)
                    spuren_im_index.add(spur)
                    if spur == spur_nummer:
                        punkte.append((cluster, relativ))
            for cluster, relativ in punkte:
                if cluster is None or relativ is None:
                    return _ohne_index("cues without exact block position")
                positionen.append((zeit, cluster, relativ))
        if not positionen:
            return _ohne_index(f"cues contain no entries for subtitle track {spur_nummer} "
                               f"(only for: {sorted(spuren_im_index)})")
        positionen.sort()
        aus = bytearray()
        cluster_daten = {}
        for zeit, cluster, relativ in positionen:
            ms = zeit * skala / 1e6
            if bis_sekunden is not None and ms > bis_sekunden * 1000:
                break
            if ms < ab_sekunden * 1000:
                continue
            if cluster not in cluster_daten:   # Datenanfang des Clusters
                f.seek(segment_start + cluster)
                if _ebml_vint(f, True) != 0x1F43B675:
                    return None
                _ebml_vint(f)
                cluster_daten[cluster] = f.tell()
            f.seek(cluster_daten[cluster] + relativ)
            eid = _ebml_vint(f, True)
            groesse = _ebml_vint(f)
            if eid == 0xA0:   # BlockGroup -> Block darin suchen
                ende = f.tell() + groesse
                block = None
                for kid, kstart, kgroesse in _ebml_kinder(f, ende):
                    if kid == 0xA1:
                        f.seek(kstart)
                        block = f.read(kgroesse)
                        break
                if block is None:
                    continue
            elif eid == 0xA3:
                block = f.read(groesse)
            else:
                return None
            bio = io.BytesIO(block)
            if _ebml_vint(bio) != spur_nummer:
                return None
            bio.read(2)
            flags = bio.read(1)[0]
            if flags & 0x06:   # Lacing kommt bei Untertiteln nicht vor
                return None
            daten = bio.read()
            if komp:
                daten = zlib.decompress(daten) if komp[0] == "zlib" else komp[1] + daten
            pts = int(round(ms * 90))
            p = 0
            while p + 3 <= len(daten):
                groesse_seg = struct.unpack(">H", daten[p + 1:p + 3])[0]
                aus += b"PG" + struct.pack(">II", pts & 0xFFFFFFFF, 0) + daten[p:p + 3 + groesse_seg]
                p += 3 + groesse_seg
        return bytes(aus)


_KENNUNG = {}   # (pfad, größe, mtime) -> Kennung des Inhalts (für den Zwischenspeicher)


def datei_kennung(datei):
    """Kennung einer Datei, die Umbenennen und Verschieben übersteht: Größe + Änderungszeit + Prüfsumme der
    ersten 64 KB (darin steht bei MKV u. a. die eindeutige Segment-ID). So muss eine Folge nach dem
    Umbenennen (z. B. beim Prüfen) nicht noch einmal gelesen werden."""
    st = Path(datei).stat()
    schluessel = (str(Path(datei).resolve()), st.st_size, int(st.st_mtime))
    if schluessel not in _KENNUNG:
        with open(datei, "rb") as f:
            kopf = hashlib.sha1(f.read(65536)).hexdigest()[:16]
        _KENNUNG[schluessel] = f"{st.st_size}|{int(st.st_mtime)}|{kopf}"
    return _KENNUNG[schluessel]


def ocr_cache_pfade(datei, sprache, schnell_minuten):
    """Zwischenspeicher für eine Datei: ganzer Text, Anfang (Schnell-Modus), fertige .srt."""
    ocr = CACHE_ORDNER / "ocr"
    # Englisch ohne Zusatz, andere Sprachen mit Sprachkürzel
    sp = "" if sprache == "en" else f"|{sprache}"
    teile = ("|voll" + sp, f"|teil{schnell_minuten}" + sp, f"|srt|{sprache}")
    endungen = (".txt", ".txt", ".srt")
    basis = f"{datei_kennung(datei)}|v5"
    neu = tuple(ocr / (hashlib.sha1((basis + t).encode()).hexdigest() + e) for t, e in zip(teile, endungen))
    # alte Zwischenspeicher (bis 1.11: nach Pfad) einmalig übernehmen
    st = Path(datei).stat()
    alt_basis = f"{Path(datei).resolve()}|{st.st_size}|{int(st.st_mtime)}|v4"
    for t, e, n in zip(teile, endungen, neu):
        if not n.exists():
            a = ocr / (hashlib.sha1((alt_basis + t).encode()).hexdigest() + e)
            if a.exists():
                try:
                    a.replace(n)
                except OSError:
                    pass
    return neu


def texte_vergleichen(cfg, datei, tmdb_id, staffel, ep, sprache=None):
    """Für die Anzeige „Text zeigen“: erkannter Untertitel der Datei (aus dem Zwischenspeicher) und der
    heruntergeladene Vergleichs-Untertitel der Folge ep. Liest nichts neu."""
    sprache = sprache or cfg.get("allgemein", "sprache", fallback="en")
    minuten = cfg.getfloat("allgemein", "schnell_minuten", fallback=3)
    voll, teil, _ = ocr_cache_pfade(datei, sprache, minuten)
    eigen, umfang = None, None
    if voll.exists():
        eigen, umfang = voll.read_text(encoding="utf-8"), "ganz"
    elif teil.exists():
        eigen, umfang = teil.read_text(encoding="utf-8"), minuten
    cache = UntertitelCache(tmdb_id, staffel, sprache)
    folgen = sorted(int(p.stem[1:]) for p in cache.ordner.glob("E*.srt") if p.stem[1:].isdigit())
    referenz = None
    if ep is not None and cache.hat(int(ep)):
        referenz = srt_zu_text(cache.pfad(int(ep)).read_text(encoding="utf-8", errors="ignore"))
    return {"eigen": eigen, "umfang": umfang, "referenz": referenz, "ep": ep, "folgen": folgen,
            "sprache": sprache}


_MKV_INFO = {}   # (pfad, größe, mtime) -> Ausgabe von mkvmerge -J


class MkvLeser:
    def __init__(self, cfg):
        ordner = cfg.get("allgemein", "mkvtoolnix_ordner", fallback="")
        self.mkvmerge = finde_programm("mkvmerge", ordner)
        self.mkvextract = finde_programm("mkvextract", ordner)
        self.tesseract = finde_programm("tesseract", cfg.get("allgemein", "tesseract", fallback=""))
        self.ffmpeg = finde_programm_optional("ffmpeg", cfg.get("allgemein", "ffmpeg", fallback=""))
        self.sprache = cfg.get("allgemein", "sprache", fallback="en")
        self.sprache3 = SPRACHE_3.get(self.sprache, self.sprache)
        self.schnell_minuten = cfg.getfloat("allgemein", "schnell_minuten", fallback=3)
        self.gruendlich = cfg.get("allgemein", "gruendlich", fallback="nein").strip().lower() in (
            "ja", "yes", "1", "true")
        self.srt_aktiv = ist_ja(cfg.get("allgemein", "srt_speichern", fallback="ja"))
        (CACHE_ORDNER / "ocr").mkdir(parents=True, exist_ok=True)
        if not self.ffmpeg and not self.gruendlich:
            info("Note: ffmpeg not found – always reading the whole file (slower).")
        log(f"ffmpeg: {self.ffmpeg or 'not found'}, gruendlich={self.gruendlich}, "
            f"schnell_minuten={self.schnell_minuten}")

    def untersuchen(self, datei):
        st = Path(datei).stat()
        schluessel = (str(Path(datei).resolve()), st.st_size, int(st.st_mtime))
        if schluessel in _MKV_INFO:   # mkvmerge pro Datei nur einmal fragen (kostet übers Netzwerk Sekunden)
            return _MKV_INFO[schluessel]
        r = subprocess.run([self.mkvmerge, "-J", str(datei)], capture_output=True,
                           text=True, encoding="utf-8", errors="ignore")
        if r.returncode not in (0, 1):
            log(f"mkvmerge error for {datei}: {r.stderr or r.stdout}")
            raise RuntimeError(f"mkvmerge-Fehler: {r.stderr or r.stdout}")
        meta = json.loads(r.stdout)
        log(f"{datei.name}: tracks:")
        for t in meta.get("tracks", []):
            p = t.get("properties", {})
            log(f"    id={t.get('id')} type={t.get('type')} codec={p.get('codec_id')} "
                f"lang={p.get('language')}/{p.get('language_ietf')} name={p.get('track_name')} "
                f"forced={p.get('forced_track')} default={p.get('default_track')}"
                + (f" entries={p.get('tag_number_of_frames')}" if t.get("type") == "subtitles" else ""))
        _MKV_INFO[schluessel] = meta
        return meta

    @staticmethod
    def dauer_minuten(meta):
        ns = meta.get("container", {}).get("properties", {}).get("duration") or 0
        return ns / 1e9 / 60

    def waehle_spur(self, meta):
        """Beste Untertitelspur in der gewünschten Sprache (nicht 'forced', meiste Einträge)."""
        beste, beste_wert = None, -1
        for t in meta.get("tracks", []):
            if t.get("type") != "subtitles":
                continue
            p = t.get("properties", {})
            codec = p.get("codec_id", "")
            if codec not in ("S_HDMV/PGS", "S_VOBSUB", "S_TEXT/UTF8", "S_TEXT/ASS", "S_TEXT/SSA"):
                continue
            lang = p.get("language_ietf") or p.get("language") or ""
            lang2 = SPRACHE_2_ALT.get(lang, lang.split("-")[0])
            if lang2 != self.sprache:
                continue
            wert = int(p.get("tag_number_of_frames") or p.get("num_index_entries") or 1)
            if p.get("forced_track"):
                wert = 0
            if codec.startswith("S_TEXT"):
                wert += 10 ** 9  # Textspur braucht kein OCR -> bevorzugen
            if wert > beste_wert:
                beste, beste_wert = t, wert
        return beste

    # ---- Untertitelspur holen ----------------------------------------------

    def _spur_holen(self, datei, spur, meta, tmp, minuten=None, ab_minuten=0):
        """Holt die Untertitelspur als Datei (.sup / .sub+.idx / .srt).
        minuten=None: ganze Datei mit mkvextract. Sonst: ffmpeg liest nur bis Minute 'minuten'
        (ab Minute 'ab_minuten' – nur für PGS, zum Weiterlesen ohne den Anfang noch einmal zu holen)."""
        codec = spur["properties"]["codec_id"]
        endung = {"S_HDMV/PGS": ".sup", "S_VOBSUB": ".sub"}.get(codec, ".srt")
        ziel = Path(tmp) / (("teil" if minuten else "spur") + endung)
        quelle, spur_id = datei, spur["id"]
        t0 = time.time()
        if codec == "S_HDMV/PGS" and spur["properties"].get("number"):
            # schneller Weg: nur die Untertitel über den Index lesen statt Minuten/GB an Video
            try:
                sup = pgs_ueber_cues(datei, spur["properties"]["number"], minuten * 60 if minuten else None,
                                     ab_sekunden=ab_minuten * 60 if minuten else 0)
            except Exception as e:
                log(f"  index read failed ({e}) – using ffmpeg/mkvextract")
                sup = None
            if sup:
                ziel.write_bytes(sup)
                log(f"  read via index: {len(sup)} B in {time.time() - t0:.1f} s"
                    + (f" (min {ab_minuten:g}–{minuten:g})" if minuten else ""))
                return ziel, codec
            log("  no usable index – using ffmpeg/mkvextract")
        if minuten:
            # Position der Spur unter den Untertitelspuren (für ffmpeg "-map 0:s:N")
            subs = [t["id"] for t in meta.get("tracks", []) if t.get("type") == "subtitles"]
            n = subs.index(spur["id"])
            zwischen = Path(tmp) / "teil.mkv"
            sek = (minuten - ab_minuten) * 60
            # ab_minuten: springt über den Index des Videos (schnell) und behält die echten Zeitstempel
            start = ["-ss", str(int(ab_minuten * 60)), "-copyts"] if ab_minuten else []

            def ffmpeg_prozent(zeile):
                m = re.match(r"out_time_(?:us|ms)=(\d+)", zeile)
                return int(m.group(1)) / 1e6 / sek * 100 if m else None
            rc, _, fehler = _mit_fortschritt(
                [self.ffmpeg, "-v", "error", "-y", "-nostats", "-progress", "pipe:1", *start, "-t", str(int(sek)),
                 "-i", str(datei), "-map", f"0:s:{n}", "-c", "copy", str(zwischen)],
                datei, ffmpeg_prozent, vorne=f"{minuten:g} min: ")
            log(f"  ffmpeg ({minuten} min): rc={rc}, {time.time() - t0:.1f} s"
                + (f", message: {fehler.strip()[:300]}" if fehler.strip() else ""))
            if rc != 0 or not zwischen.exists():
                raise RuntimeError("ffmpeg konnte den Anfang nicht lesen")
            quelle, spur_id = zwischen, 0
            t0 = time.time()
        def mkvextract_prozent(zeile):
            m = re.search(r"(\d{1,3})\s*%", zeile)
            return int(m.group(1)) if m and not minuten else None
        rc, aus, fehler = _mit_fortschritt([self.mkvextract, str(quelle), "tracks", f"{spur_id}:{ziel}"],
                                           datei, mkvextract_prozent, vorne="")
        log(f"  mkvextract: rc={rc}, {time.time() - t0:.1f} s, files: "
            + ", ".join(f"{p.name} ({p.stat().st_size} B)" for p in Path(tmp).iterdir()))
        if rc not in (0, 1) or not ziel.exists():
            log(f"  mkvextract output: {aus[-1000:]} {fehler[-500:]}")
            raise RuntimeError(f"mkvextract-Fehler: {aus[-300:]}")
        return ziel, codec

    def _text_aus_spur(self, ziel, codec, name, mit_zeiten=False):
        """Erkennt den Text aller Untertitel in der Spurdatei.
        Gibt (text, quelle, anzahl, srt) zurück – srt nur mit mit_zeiten=True (sonst None)."""
        if codec == "S_HDMV/PGS":
            sets = lese_pgs(ziel.read_bytes())
            alle = list(zip((pgs_bild(t, p) for _, t, p, _ in sets), pgs_zeiten(sets)))
            log(f"  PGS: {len(sets)} subtitles, {sum(1 for b, _ in alle if b is not None)} readable images")
        elif codec == "S_VOBSUB":
            idx = ziel.with_suffix(".idx")
            idx_text = lese_textdatei(idx) if idx.exists() else ""
            palette = lese_idx_palette(idx_text)
            pakete = vobsub_pakete(ziel.read_bytes())
            starts = lese_idx_zeiten(idx_text)
            if len(starts) != len(pakete):
                if mit_zeiten:
                    log(f"  VobSub: {len(starts)} times in the idx but {len(pakete)} packets – no .srt possible")
                starts = [None] * len(pakete)
            alle = []
            for spu, t0 in zip(pakete, starts):
                try:
                    b = spu_dekodieren(spu, palette)
                except Exception as e:
                    log(f"  SPU error: {e}")
                    b = None
                zeit = None
                if t0 is not None:
                    beginn, ende = spu_zeiten(spu)
                    zeit = (t0 + beginn, t0 + (ende if ende and ende > beginn else beginn + 3))
                alle.append((b, zeit))
            log(f"  VobSub: {len(pakete)} subtitles, {sum(1 for b, _ in alle if b is not None)} readable images, "
                f"idx: {idx.exists()}")
        else:
            roh = lese_textdatei(ziel)
            text = srt_zu_text(roh)
            srt = roh if mit_zeiten and codec == "S_TEXT/UTF8" else None
            return text, "Textspur", len(text.splitlines()), srt
        alle = [(b, z) for b, z in alle if b is not None]
        bilder = [b for b, _ in alle]
        if not bilder:
            return "", "OCR (0 Bilder)", 0, None
        if os.environ.get("SERIEN_DEBUG_BILDER"):
            debug = DATEN_ORDNER / "debug_images"
            debug.mkdir(exist_ok=True)
            for i, b in enumerate(bilder[:5]):
                b.save(debug / f"{name}_{i}.png")
        t0 = time.time()
        lese_stand(name.replace("_teil", "") + ".mkv", "OCR")
        texte = ocr_bilder_einzeln(bilder, self.tesseract, self.sprache3)
        text = "\n".join(t for t in texte if t)
        log(f"  OCR: {len(bilder)} images in {time.time() - t0:.1f} s")
        srt = None
        if mit_zeiten and all(z is not None for _, z in alle):
            srt = srt_bauen([(z[0], z[1], t) for (_, z), t in zip(alle, texte)])
        return text, f"OCR ({len(bilder)} Bilder)", len(bilder), srt

    # ---- Hauptablauf pro Datei ----------------------------------------------

    def text_lesen(self, datei, meta, ist_eindeutig=None, nur_ganz=False):
        """Stufe 1: nur die ersten Minuten lesen. Ist das Ergebnis eindeutig -> fertig.
        Stufe 2: ganze Datei, alle Untertitel.
        ist_eindeutig(text) -> (bool, beschreibung) entscheidet über Stufe 2."""
        cache_voll, cache_teil, cache_srt = self._cache_pfade(datei)

        if cache_voll.exists():
            log("  from cache (whole file)")
            return cache_voll.read_text(encoding="utf-8"), "Cache, ganze Datei"
        if cache_teil.exists() and not self.gruendlich and not nur_ganz:
            text = cache_teil.read_text(encoding="utf-8")
            if ist_eindeutig is None or ist_eindeutig(text)[0]:
                log("  from cache (beginning)")
                return text, f"Cache, erste {self.schnell_minuten:g} min"

        spur = self.waehle_spur(meta)
        if spur is None:
            vorhanden = [f"{t['properties'].get('codec_id', '?')}/"
                         f"{t['properties'].get('language_ietf') or t['properties'].get('language') or '?'}"
                         for t in meta.get("tracks", []) if t.get("type") == "subtitles"]
            raise RuntimeError(f"keine lesbare Untertitelspur in Sprache '{self.sprache}'. "
                               f"Vorhanden: {', '.join(vorhanden) or 'gar keine Untertitel'}")
        codec = spur["properties"]["codec_id"]
        log(f"  chosen track: id={spur['id']} codec={codec} "
            f"lang={spur['properties'].get('language')} name={spur['properties'].get('track_name')}")

        # Stufe 1: nur der Anfang (Textspuren brauchen kein OCR -> direkt ganz lesen)
        if self.ffmpeg and not self.gruendlich and not nur_ganz and not codec.startswith("S_TEXT"):
            # in Schritten: erst 3 Minuten, nur wenn das nicht reicht bis zur eingestellten Länge
            schritte = [SCHNELL_ERSTER_SCHRITT, self.schnell_minuten] \
                if self.schnell_minuten > SCHNELL_ERSTER_SCHRITT * 1.5 else [self.schnell_minuten]
            try:
                bisher, ab = b"", 0   # PGS: schon gelesener Anfang – beim nächsten Schritt nur weiterlesen
                for minuten in schritte:
                    with tempfile.TemporaryDirectory() as tmp:
                        weiter = codec == "S_HDMV/PGS" and ab > 0
                        ziel, _ = self._spur_holen(datei, spur, meta, tmp, minuten=minuten,
                                                   ab_minuten=ab if weiter else 0)
                        if codec == "S_HDMV/PGS":
                            bisher = sup_anhaengen(bisher, ziel.read_bytes()) if weiter else ziel.read_bytes()
                            ziel.write_bytes(bisher)
                            ab = minuten
                        text, quelle, anzahl, _ = self._text_aus_spur(ziel, codec, datei.stem + "_teil")
                    ok, grund = ist_eindeutig(text) if ist_eindeutig else (True, "")
                    log(f"  stage 1 ({minuten:g} min): {anzahl} subtitles, {len(text)} characters, clear={ok} {grund}")
                    log(f"  recognised text (beginning): {text[:300]!r}")
                    if ok or minuten == schritte[-1]:
                        cache_teil.write_text(text, encoding="utf-8")
                    if ok:
                        lese_stand(datei)
                        return text, f"erste {minuten:g} min, {quelle}"
                info(f"      uncertain {grund} – reading whole file ...")
            except Exception as e:
                log(f"  stage 1 failed: {e}")
                log(traceback.format_exc())

        # Stufe 2: ganze Datei, alle Untertitel
        try:
            text, quelle = self._ganz_lesen(datei, spur, cache_voll, cache_srt)
        finally:
            lese_stand(datei)
        return text, f"ganze Datei, {quelle}"

    def _cache_pfade(self, datei):
        return ocr_cache_pfade(datei, self.sprache, self.schnell_minuten)

    def _ganz_lesen(self, datei, spur, cache_voll, cache_srt):
        """Ganze Untertitelspur lesen; schreibt den Text und (wenn eingeschaltet) die .srt in den Zwischenspeicher."""
        codec = spur["properties"]["codec_id"]
        with tempfile.TemporaryDirectory() as tmp:
            ziel, _ = self._spur_holen(datei, spur, None, tmp)
            text, quelle, anzahl, srt = self._text_aus_spur(ziel, codec, datei.stem, mit_zeiten=self.srt_aktiv)
        if not text.strip():
            raise RuntimeError("Untertitelspur enthält keinen lesbaren Text")
        log(f"  stage 2: {anzahl} subtitles, {len(text)} characters")
        log(f"  recognised text (beginning): {text[:300]!r}")
        cache_voll.write_text(text, encoding="utf-8")
        if srt:
            cache_srt.write_text(srt, encoding="utf-8")
        return text, quelle

    def srt_holen(self, datei, meta):
        """Pfad einer .srt (aus dem Zwischenspeicher) für die ganze Datei – liest die Spur, falls nötig, noch
        einmal ganz. None, wenn sich keine .srt bauen lässt (z. B. ASS-Untertitel, fehlende Zeiten)."""
        cache_voll, _, cache_srt = self._cache_pfade(datei)
        if cache_srt.exists():
            return cache_srt
        spur = self.waehle_spur(meta)
        if spur is None:
            return None
        if spur["properties"]["codec_id"] not in ("S_HDMV/PGS", "S_VOBSUB", "S_TEXT/UTF8"):
            log(f"  {datei.name}: subtitle format {spur['properties']['codec_id']} – no .srt")
            return None
        self._ganz_lesen(datei, spur, cache_voll, cache_srt)
        return cache_srt if cache_srt.exists() else None


# --------------------------------------------------------------------------- #
#  TMDB
# --------------------------------------------------------------------------- #

class Tmdb:
    BASIS = "https://api.themoviedb.org/3"

    def __init__(self, schluessel, sprache):
        if not schluessel:
            sys.exit("Bitte TMDB api_key in config.ini eintragen.")
        self.s = requests.Session()
        self.params = {"language": sprache}
        if schluessel.startswith("eyJ"):
            self.s.headers["Authorization"] = f"Bearer {schluessel}"
        else:
            self.params["api_key"] = schluessel

    def _get(self, pfad, **extra):
        r = self.s.get(self.BASIS + pfad, params={**self.params, **extra}, timeout=30)
        r.raise_for_status()
        return r.json()

    def serie_suchen(self, name):
        treffer = self._get("/search/tv", query=name).get("results", [])
        if not treffer:
            sys.exit(f"TMDB findet keine Serie '{name}'. Mit --serie den richtigen Namen angeben "
                     f"oder mit --tmdb-id die ID.")
        return treffer[0]["id"], treffer[0]["name"]

    def serie(self, tmdb_id):
        return self._get(f"/tv/{tmdb_id}")["name"]

    def externe_ids(self, tmdb_id):
        """IMDb- und TVDB-ID (brauchen SubSource und Gestdown)."""
        try:
            d = self._get(f"/tv/{tmdb_id}/external_ids")
            return d.get("imdb_id"), d.get("tvdb_id")
        except Exception:
            return None, None

    def staffel(self, tmdb_id, staffel):
        d = self._get(f"/tv/{tmdb_id}/season/{staffel}")
        self.laufzeit = laufzeit_aus_tmdb(d.get("episodes", []))
        self.ausstrahlung = {e["episode_number"]: e.get("air_date") for e in d.get("episodes", [])}
        self.laufzeiten = {e["episode_number"]: e["runtime"] for e in d.get("episodes", []) if e.get("runtime")}
        return {e["episode_number"]: e.get("name") or f"Episode {e['episode_number']}"
                for e in d.get("episodes", [])}


def laufzeit_aus_tmdb(folgen):
    """Typische Folgenlänge in Minuten laut TMDB (Median der Laufzeiten), None wenn unbekannt."""
    werte = [e.get("runtime") for e in folgen if e.get("runtime")]
    return statistics.median(werte) if werte else None


# --------------------------------------------------------------------------- #
#  Untertitel-Quellen
# --------------------------------------------------------------------------- #

AEHNLICH_GRENZE = 0.5   # verschiedene Folgen einer Serie teilen ca. 10–20 % der Wortpaare, dieselbe Folge > 80 %


def aehnlichkeit(a, b):
    """Anteil gemeinsamer Wortpaare (bezogen auf den kleineren Text), 0 bis 1."""
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def srt_ende_minuten(roh):
    """Zeitpunkt des letzten Untertitels in Minuten (None, wenn keine Zeitangaben)."""
    zeiten = re.findall(r"-->\s*(\d+):(\d\d):(\d\d)", roh)
    if not zeiten:
        return None
    return max(int(h) * 60 + int(m) + int(s_) / 60 for h, m, s_ in zeiten)


_SRT_ZEIT = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})")


def srt_bloecke(roh):
    """[(start_s, ende_s, text)] aus einer .srt (robust auch bei Leerzeilen zwischen den Textzeilen)."""
    roh = roh.replace("\ufeff", "").replace("\r", "")
    treffer = list(_SRT_ZEIT.finditer(roh))
    aus = []
    for k, m in enumerate(treffer):
        g = [int(x) for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 10 ** len(m.group(4))
        ende = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 10 ** len(m.group(8))
        stueck = roh[m.end():treffer[k + 1].start() if k + 1 < len(treffer) else len(roh)]
        zeilen = [z.strip() for z in stueck.split("\n") if z.strip()]
        if k + 1 < len(treffer) and zeilen and zeilen[-1].isdigit():
            zeilen.pop()   # Nummer des nächsten Blocks
        aus.append((start, ende, "\n".join(zeilen)))
    return aus


def _srt_bauen(bloecke):
    def z(t):
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    return "\n".join(f"{i}\n{z(a)} --> {z(b)}\n{t}\n" for i, (a, b, t) in enumerate(bloecke, 1))


def doppel_referenzen_teilen(cache, episoden, laufzeiten):
    """Manche Quellen liefern für eine Doppelfolge (z. B. Finale, zusammen ausgestrahlt) EINEN Untertitel
    über beide Folgen – unter Folge N, oft auch unter N+1. Dann passen beide Dateien zu N. Ist der
    Untertitel von N so lang wie N und N+1 zusammen (laut TMDB), wird er an der größten Pause um das Ende
    von N herum geteilt: erste Hälfte -> N, zweite -> N+1. Gibt [(N, N+1)] der geteilten Folgen zurück."""
    geteilt = []
    for a in sorted(episoden):
        b = a + 1
        la, lb = laufzeiten.get(a), laufzeiten.get(b)
        if b not in episoden or not la or not lb or not cache.hat(a):
            continue
        roh_a = cache.pfad(a).read_text(encoding="utf-8")
        ende = srt_ende_minuten(roh_a)
        if not ende or ende < la * 1.5 or abs(ende - (la + lb)) > 0.25 * (la + lb):
            continue
        if cache.hat(b):   # N+1 vorhanden: nur teilen, wenn es derselbe lange Untertitel ist
            roh_b = cache.pfad(b).read_text(encoding="utf-8")
            if (aehnlichkeit(bigramme(srt_zu_text(roh_a)), bigramme(srt_zu_text(roh_b))) < AEHNLICH_GRENZE
                    or (srt_ende_minuten(roh_b) or 0) < lb * 1.5):
                continue
        bloecke = srt_bloecke(roh_a)
        # Grenze ungefähr dort, wo N im Verhältnis der Laufzeiten endet; genau an der größten Pause ±3 min
        mitte = ende * 60 * la / (la + lb)
        von, bis = mitte - 180, mitte + 180
        pausen = [(bloecke[i + 1][0] - bloecke[i][1], i) for i in range(len(bloecke) - 1)
                  if von <= bloecke[i][1] <= bis]
        if not pausen:
            continue
        _, i = max(pausen)
        teil1, teil2 = bloecke[:i + 1], bloecke[i + 1:]
        if len(teil1) < 50 or len(teil2) < 50:
            continue
        sicherung = cache.ordner / "doppel"
        sicherung.mkdir(exist_ok=True)
        (sicherung / f"E{a:02d}-E{b:02d}.srt").write_text(roh_a, encoding="utf-8")
        cache.pfad(a).write_text(_srt_bauen(teil1), encoding="utf-8")
        cache.pfad(b).write_text(_srt_bauen(teil2), encoding="utf-8")
        t = teil1[-1][1]
        info(f"  Reference subtitle E{a:02d} covers E{a:02d} and E{b:02d} together ({ende:.0f} min, double episode)"
             f" – split at {int(t // 60)}:{int(t % 60):02d}")
        geteilt.append((a, b))
    return geteilt


def referenzen_pruefen(cache, episoden, laufzeiten=None):
    """Sucht Vergleichs-Untertitel, die fast gleich sind (z. B. falsch beschriftete Downloads:
    'E10' enthält in Wirklichkeit E08). Gibt (zu_verwerfen [ep], hinweise [dict]) zurück.
    Welche Datei falsch ist, entscheidet die Länge: Der letzte Untertitel muss zur Laufzeit der Folge
    laut TMDB passen. Lässt sich das nicht entscheiden, wird nichts verworfen, nur gewarnt."""
    laufzeiten = laufzeiten or {}
    roh = {ep: cache.pfad(ep).read_text(encoding="utf-8") for ep in sorted(episoden) if cache.hat(ep)}
    bg = {ep: bigramme(srt_zu_text(t)) for ep, t in roh.items()}
    eps = [ep for ep in bg if bg[ep]]
    # Gruppen ähnlicher Untertitel bilden
    gruppe = {ep: {ep} for ep in eps}
    for i, a in enumerate(eps):
        for b in eps[i + 1:]:
            if aehnlichkeit(bg[a], bg[b]) >= AEHNLICH_GRENZE:
                g = gruppe[a] | gruppe[b]
                for x in g:
                    gruppe[x] = g
    verwerfen, hinweise, gesehen = [], [], set()
    for ep in eps:
        g = gruppe[ep]
        if len(g) < 2 or min(g) in gesehen:
            continue
        gesehen.add(min(g))
        abweichung = {}
        for x in g:
            ende, soll = srt_ende_minuten(roh[x]), laufzeiten.get(x)
            if ende and soll:
                abweichung[x] = abs(ende - soll)
        folgen = sorted(g)
        if len(abweichung) == len(g):
            beste = min(abweichung, key=abweichung.get)
            rest = [x for x in folgen if x != beste]
            if all(abweichung[x] - abweichung[beste] >= 3 for x in rest):
                verwerfen += rest
                hinweise.append({"art": "verworfen", "folgen": rest, "gleich_wie": beste})
                info("  Reference subtitle " + ", ".join(f"E{x:02d}" for x in rest)
                     + f" actually contains E{beste:02d} – downloading again")
                continue
        if len(g) >= 3:
            # drei oder mehr Folgen mit demselben Text: höchstens eine kann stimmen -> alle neu laden
            verwerfen += folgen
            hinweise.append({"art": "verworfen", "folgen": folgen, "gleich_wie": None})
            info(f"  {len(folgen)} reference subtitles are identical (" + ", ".join(f"E{x:02d}" for x in folgen[:8])
                 + (" …" if len(folgen) > 8 else "") + ") – discarded")
            continue
        hinweise.append({"art": "unklar", "folgen": folgen})
        info("  Warning: the reference subtitles " + ", ".join(f"E{x:02d}" for x in folgen)
             + " are almost identical – one of them is probably wrong")
    return verwerfen, hinweise


class UntertitelCache:
    def __init__(self, tmdb_id, staffel, sprache):
        self.ordner = CACHE_ORDNER / "subs" / f"{tmdb_id}" / f"S{staffel:02d}_{sprache}"
        self.ordner.mkdir(parents=True, exist_ok=True)

    def pfad(self, ep):
        return self.ordner / f"E{ep:02d}.srt"

    def hat(self, ep):
        return self.pfad(ep).exists()

    def abgelehnt_ordner(self):
        return self.ordner / "abgelehnt"

    def abgelehnte(self, ep):
        """Bigramme der Untertitel, die für diese Folge schon als falsch erkannt wurden."""
        o = self.abgelehnt_ordner()
        if not o.is_dir():
            return []
        return [bigramme(srt_zu_text(p.read_text(encoding="utf-8")))
                for p in sorted(o.glob(f"E{ep:02d}_*.srt"))]

    def speichern(self, ep, text):
        """Speichert einen Vergleichs-Untertitel. Gibt False zurück (und speichert nicht), wenn derselbe
        Text für diese Folge schon einmal als falsch verworfen wurde."""
        neu = bigramme(srt_zu_text(text))
        for alt in self.abgelehnte(ep):
            if neu and alt and aehnlichkeit(neu, alt) >= AEHNLICH_GRENZE:
                info(f"    E{ep:02d}: same wrong subtitle as before – not used")
                return False
        self.pfad(ep).write_text(text, encoding="utf-8")
        return True

    def verwerfen(self, ep):
        """Verschiebt den Untertitel einer Folge nach abgelehnt/ (wird nicht noch einmal übernommen)."""
        if not self.hat(ep):
            return
        o = self.abgelehnt_ordner()
        o.mkdir(exist_ok=True)
        nr = 1
        while (o / f"E{ep:02d}_{nr}.srt").exists():
            nr += 1
        self.pfad(ep).replace(o / f"E{ep:02d}_{nr}.srt")

    def alle(self):
        erg = {}
        for p in self.ordner.glob("E*.srt"):
            m = re.match(r"E(\d+)\.srt", p.name)
            if m:
                erg[int(m.group(1))] = srt_zu_text(p.read_text(encoding="utf-8"))
        return erg


def subdl_laden(api_key, tmdb_id, staffel, sprache, cache, fehlend):
    """SubDL: sucht Staffelpakete und Einzelfolgen, entpackt die ZIPs."""
    if not api_key or not fehlend:
        return
    info("  SubDL: searching subtitles ...")
    basis = {"api_key": api_key, "tmdb_id": tmdb_id, "type": "tv", "season_number": staffel,
             "languages": sprache.upper(), "subs_per_page": 30}
    gesehen = set()
    for extra in ({"full_season": 1}, {}):
        try:
            r = requests.get("https://api.subdl.com/api/v1/subtitles",
                             params={**basis, **extra}, timeout=30)
            d = r.json()
        except Exception as e:
            info(f"  SubDL error: {ohne_schluessel(e)}")
            return
        if not d.get("status"):
            info(f"  SubDL: {d.get('error') or 'no results'}")
            continue
        for sub in d.get("subtitles", []):
            url = sub.get("url")
            if not url or url in gesehen or not (fehlend - set(cache.alle())):
                continue
            # Einzelfolgen, die gar nicht fehlen, nicht herunterladen (spart das Download-Limit)
            try:
                sub_ep = int(sub.get("episode") or 0)
            except (TypeError, ValueError):
                sub_ep = 0
            if sub_ep and sub_ep not in (fehlend - set(cache.alle())):
                continue
            gesehen.add(url)
            try:
                z = requests.get("https://dl.subdl.com" + url, timeout=60)
                if z.status_code == 429:
                    info("  SubDL: download limit reached (too many downloads) – trying the next source")
                    return
                z.raise_for_status()
                archiv = zipfile.ZipFile(io.BytesIO(z.content))
            except Exception as e:
                info(f"  SubDL: download failed ({ohne_schluessel(e)})")
                continue
            for name in archiv.namelist():
                if not name.lower().endswith(".srt"):
                    continue
                se = episode_aus_dateiname(Path(name).name)
                if not se and sub.get("episode"):
                    se = (staffel, int(sub["episode"]))
                if se and se[0] == staffel and se[1] in fehlend and not cache.hat(se[1]):
                    cache.speichern(se[1], lese_textdatei(archiv.read(name)))
            time.sleep(0.5)
        if not (fehlend - set(cache.alle())):
            break


def gestdown_laden(tvdb_id, staffel, sprache, cache, fehlend):
    """Gestdown (Untertitel von Addic7ed): kostenlos, ohne Konto, nur Serien. Braucht die TVDB-ID."""
    if not tvdb_id or not fehlend:
        return
    info("  Gestdown: searching subtitles ...")
    basis = "https://api.gestdown.info"
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    try:
        r = s.get(f"{basis}/shows/external/tvdb/{tvdb_id}", timeout=30)
        if r.status_code == 404:
            info("  Gestdown: series not available")
            return
        r.raise_for_status()
        shows = r.json().get("shows", [])
    except Exception as e:
        info(f"  Gestdown error: {ohne_schluessel(e)}")
        return
    if not shows:
        info("  Gestdown: series not available")
        return
    show_id = shows[0]["id"]
    sprachen = [SPRACHE_NAME.get(sprache, sprache), sprache]
    geladen = 0
    for ep in sorted(fehlend):
        if cache.hat(ep):
            continue
        for lang in sprachen:
            try:
                r = s.get(f"{basis}/subtitles/get/{show_id}/{staffel}/{ep}/{lang}", timeout=30)
                if r.status_code == 429:
                    info("  Gestdown: too many requests, waiting 10 s ...")
                    time.sleep(10)
                    r = s.get(f"{basis}/subtitles/get/{show_id}/{staffel}/{ep}/{lang}", timeout=30)
                if not r.ok:
                    continue
                subs = [x for x in r.json().get("matchingSubtitles", []) if x.get("completed")]
            except Exception:
                continue
            if not subs:
                continue
            subs.sort(key=lambda x: (x.get("hearingImpaired", False), -x.get("downloadCount", 0)))
            try:
                d = s.get(basis + subs[0]["downloadUri"], timeout=60, allow_redirects=True)
                d.raise_for_status()
                if cache.speichern(ep, lese_textdatei(d.content)):
                    geladen += 1
            except Exception as e:
                info(f"  Gestdown: download E{ep:02d} failed ({e})")
            break
        time.sleep(0.5)
    info(f"  Gestdown: {geladen} episodes downloaded")


def _wartezeit(kopf, standard=10):
    """Wartezeit aus einem Rate-Limit-Header: Sekunden ('30') oder Zeitpunkt ('2026-12-08T13:19:05.658Z')."""
    warte = standard
    if kopf:
        try:
            warte = int(float(kopf))
        except ValueError:
            try:
                ziel = datetime.datetime.fromisoformat(kopf.replace("Z", "+00:00"))
                warte = (ziel - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
            except ValueError:
                pass
    return min(max(int(warte) + 1, 2), 60)


def subsource_laden(api_key, imdb_id, serienname, staffel, sprache, cache, fehlend):
    """SubSource: kostenloser API-Schlüssel, Download kommt als ZIP."""
    if not api_key or not fehlend:
        return
    info("  SubSource: searching subtitles ...")
    basis = "https://api.subsource.net/api/v1/"
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT

    def get(pfad, **params):
        for _ in range(3):
            r = s.get(basis + pfad, params={"api_key": api_key, **params}, timeout=60)
            if r.status_code == 429:
                warte = _wartezeit(r.headers.get("X-RateLimit-Reset"))
                info(f"  SubSource: rate limit, waiting {warte} s ...")
                time.sleep(warte)
                continue
            return r
        return r

    try:
        suche = {"searchType": "imdb", "imdb": imdb_id} if imdb_id else \
                {"searchType": "text", "q": serienname.lower()}
        r = get("movies/search", season=staffel, **suche)
        r.raise_for_status()
        treffer = r.json().get("data", [])
    except Exception as e:
        info(f"  SubSource error: {ohne_schluessel(e)}")
        return
    if not treffer:
        info("  SubSource: series not found")
        return
    movie_id = treffer[0]["movieId"]
    geladen = 0
    for ep in sorted(fehlend):
        if cache.hat(ep):
            continue
        try:
            r = get("subtitles", movieId=movie_id, language=SPRACHE_NAME.get(sprache, sprache).lower(),
                    limit=100, seasonNumber=staffel, episodeNumber=ep)
            if not r.ok:
                continue
            subs = r.json().get("data", [])
            if not subs:
                continue
            d = get(f"subtitles/{subs[0]['subtitleId']}/download")
            d.raise_for_status()
            inhalt = d.content
            if zipfile.is_zipfile(io.BytesIO(inhalt)):
                archiv = zipfile.ZipFile(io.BytesIO(inhalt))
                srts = [n for n in archiv.namelist() if n.lower().endswith(".srt")]
                if not srts:
                    continue
                # bei mehreren Dateien die nehmen, die zur Folge passt
                passend = [n for n in srts if episode_aus_dateiname(Path(n).name) == (staffel, ep)]
                inhalt = archiv.read((passend or srts)[0])
            if cache.speichern(ep, lese_textdatei(inhalt)):
                geladen += 1
        except Exception as e:
            info(f"  SubSource: E{ep:02d} failed ({ohne_schluessel(e)})")
        time.sleep(1)
    info(f"  SubSource: {geladen} episodes downloaded")


class OpenSubtitles:
    BASIS = "https://api.opensubtitles.com/api/v1"

    def __init__(self, api_key, benutzer, passwort):
        self.ok = bool(api_key)
        self.s = requests.Session()
        self.s.headers.update({"Api-Key": api_key or "", "User-Agent": USER_AGENT,
                               "Accept": "application/json"})
        self.basis = self.BASIS
        self.eingeloggt = False
        self.benutzer, self.passwort = benutzer, passwort

    def login(self):
        if self.eingeloggt or not (self.benutzer and self.passwort):
            return
        r = self.s.post(self.BASIS + "/login", json={"username": self.benutzer,
                                                     "password": self.passwort}, timeout=30)
        if r.ok:
            d = r.json()
            self.s.headers["Authorization"] = f"Bearer {d['token']}"
            if d.get("base_url"):
                self.basis = f"https://{d['base_url']}/api/v1"
            self.eingeloggt = True
        else:
            info(f"  OpenSubtitles login failed ({r.status_code}) – trying without login")

    def laden(self, tmdb_id, staffel, sprache, cache, fehlend):
        if not self.ok or not fehlend:
            return
        info("  OpenSubtitles: searching subtitles ...")
        self.login()
        kandidaten = {}  # ep -> (downloads, file_id)
        seite = 1
        while True:
            r = self.s.get(self.basis + "/subtitles",
                           params={"parent_tmdb_id": tmdb_id, "season_number": staffel,
                                   "languages": sprache, "page": seite}, timeout=30)
            if not r.ok:
                info(f"  OpenSubtitles search failed ({r.status_code}): {r.text[:200]}")
                return
            d = r.json()
            for eintrag in d.get("data", []):
                a = eintrag.get("attributes", {})
                fd = a.get("feature_details", {})
                ep = fd.get("episode_number")
                if fd.get("season_number") != staffel or ep not in fehlend or not a.get("files"):
                    continue
                wert = (0 if a.get("ai_translated") or a.get("machine_translated") else 1,
                        a.get("download_count", 0))
                if ep not in kandidaten or wert > kandidaten[ep][0]:
                    kandidaten[ep] = (wert, a["files"][0]["file_id"])
            if seite >= d.get("total_pages", 1) or seite >= 10:
                break
            seite += 1
            time.sleep(0.3)

        for ep in sorted(fehlend):
            if cache.hat(ep) or ep not in kandidaten:
                continue
            r = self.s.post(self.basis + "/download", json={"file_id": kandidaten[ep][1]}, timeout=30)
            if r.status_code in (406, 429) or (r.ok and not r.json().get("link")):
                info("  OpenSubtitles: daily limit reached. Subtitles already downloaded stay "
                     "saved – just run again tomorrow.")
                return
            if not r.ok:
                info(f"  OpenSubtitles: download E{ep:02d} failed ({r.status_code})")
                continue
            d = r.json()
            datei = requests.get(d["link"], timeout=60)
            if cache.speichern(ep, lese_textdatei(datei.content)):
                info(f"    E{ep:02d} downloaded ({d.get('remaining', '?')} downloads left today)")
            time.sleep(1)


# --------------------------------------------------------------------------- #
#  Filme (BETA – work in progress, ungetestet)
# --------------------------------------------------------------------------- #
# Bei Filmen ist meist klar, welcher Film es ist – schwierig ist nur, welche Datei der Disc der Hauptfilm ist.
# 1. Länge mit der TMDB-Laufzeit vergleichen. 2. Bei mehreren passenden Titeln (Playlist-Tricks auf Blu-rays)
# den Anfang der Untertitel mit einem heruntergeladenen Film-Untertitel vergleichen. 3. Alles andere -> extras/.
# Benennung nach Jellyfin: „Titel (Jahr) [tmdbid-X]/Titel (Jahr) [tmdbid-X].mkv“, Fassung als „… - Extended“.

FILM_TOLERANZ_MIN = 5          # so viele Minuten darf der Hauptfilm von der TMDB-Laufzeit abweichen (mind.)
FILM_TOLERANZ_ANTEIL = 0.06    # … oder so viel Prozent der Laufzeit, je nachdem, was größer ist
FILM_EDITIONEN = ("Extended", "Director's Cut", "Theatrical", "Unrated", "Uncut", "Remastered")


def film_name(titel, jahr, tmdb_id=None, edition=None):
    """(Ordnername, Dateiname ohne Endung) nach Jellyfin: „Titel (Jahr) [tmdbid-X]“, Fassung als „ - Extended“."""
    ordner = serienordner_name(titel, jahr, tmdb_id)
    datei = ordner + (f" - {dateiname_sauber(edition)}" if edition else "")
    return ordner, datei


def film_untertitel(cfg, tmdb_id, sprache):
    """Ein Vergleichs-Untertitel für den ganzen Film (SubDL, sonst OpenSubtitles). Zwischengespeichert.
    Gibt den Text (ohne Zeiten) oder None zurück."""
    ordner = CACHE_ORDNER / "subs" / "film"
    ordner.mkdir(parents=True, exist_ok=True)
    pfad = ordner / f"{tmdb_id}_{sprache}.srt"
    if pfad.exists():
        return srt_zu_text(pfad.read_text(encoding="utf-8"))
    k = lambda abschnitt, feld: cfg.get(abschnitt, feld, fallback="").strip()
    roh = None
    if k("subdl", "api_key"):
        try:
            info("  SubDL: searching movie subtitle ...")
            d = requests.get("https://api.subdl.com/api/v1/subtitles",
                             params={"api_key": k("subdl", "api_key"), "tmdb_id": tmdb_id, "type": "movie",
                                     "languages": sprache.upper(), "subs_per_page": 10}, timeout=30).json()
            for sub in (d.get("subtitles") or [])[:3]:
                if not sub.get("url"):
                    continue
                z = requests.get("https://dl.subdl.com" + sub["url"], timeout=60)
                if z.status_code == 429:
                    info("  SubDL: download limit reached")
                    break
                z.raise_for_status()
                archiv = zipfile.ZipFile(io.BytesIO(z.content))
                srts = sorted((n for n in archiv.namelist() if n.lower().endswith(".srt")),
                              key=lambda n: -archiv.getinfo(n).file_size)
                if srts:
                    roh = lese_textdatei(archiv.read(srts[0]))
                    break
        except Exception as e:
            info(f"  SubDL error: {ohne_schluessel(e)}")
    if roh is None and k("opensubtitles", "api_key"):
        try:
            info("  OpenSubtitles: searching movie subtitle ...")
            os_client = OpenSubtitles(k("opensubtitles", "api_key"), k("opensubtitles", "username"),
                                      k("opensubtitles", "password"))
            os_client.login()
            r = os_client.s.get(os_client.basis + "/subtitles", params={"tmdb_id": tmdb_id, "languages": sprache},
                                timeout=30)
            r.raise_for_status()
            beste = None
            for eintrag in r.json().get("data", []):
                a = eintrag.get("attributes", {})
                if not a.get("files"):
                    continue
                wert = (0 if a.get("ai_translated") or a.get("machine_translated") else 1, a.get("download_count", 0))
                if beste is None or wert > beste[0]:
                    beste = (wert, a["files"][0]["file_id"])
            if beste:
                r = os_client.s.post(os_client.basis + "/download", json={"file_id": beste[1]}, timeout=30)
                if r.ok and r.json().get("link"):
                    roh = lese_textdatei(requests.get(r.json()["link"], timeout=60).content)
                else:
                    info(f"  OpenSubtitles: download failed ({r.status_code})")
        except Exception as e:
            info(f"  OpenSubtitles error: {ohne_schluessel(e)}")
    if not roh:
        info("  No movie subtitle found – choosing by length only")
        return None
    pfad.write_text(roh, encoding="utf-8")
    return srt_zu_text(roh)


def film_analysieren(cfg, tmdb, tmdb_id, ordner, fortschritt=None, abbrechen=None):
    """BETA: Welche Datei im Ordner ist der Hauptfilm? Gibt {film, dateien, hinweise} zurück.
    dateien: [{datei, dauer, rolle ('film'/'extra'), score, hinweis}]"""
    abbrechen = abbrechen or (lambda: False)
    ordner = Path(ordner)
    d = tmdb._get(f"/movie/{tmdb_id}")
    titel = d.get("title") or d.get("original_title") or f"Film {tmdb_id}"
    jahr = (d.get("release_date") or "")[:4] or None
    laufzeit = d.get("runtime") or None
    film = {"id": tmdb_id, "titel": titel, "jahr": jahr, "laufzeit": laufzeit, "imdb": d.get("imdb_id")}
    info(f"Movie (BETA): {titel} ({jahr or '?'}), TMDB runtime {laufzeit or '?'} min")
    dateien = mkv_dateien(ordner, tiefe=3)
    leser = MkvLeser(cfg)
    eintraege, hinweise = [], []
    for i, datei in enumerate(dateien, 1):
        e = {"datei": datei, "dauer": 0.0, "rolle": "extra", "score": None, "hinweis": ""}
        try:
            e["meta"] = leser.untersuchen(datei)
            e["dauer"] = round(leser.dauer_minuten(e["meta"]), 1)
        except Exception as ex:
            e["hinweis"] = f"Fehler: {ex}"
        eintraege.append(e)
        if fortschritt:
            fortschritt(i, len(dateien), datei.name)
    if not eintraege:
        return {"film": film, "dateien": [], "hinweise": ["keine_dateien"]}
    lang = sorted(eintraege, key=lambda e: -e["dauer"])
    if laufzeit:
        toleranz = max(FILM_TOLERANZ_MIN, FILM_TOLERANZ_ANTEIL * laufzeit)
        kandidaten = [e for e in eintraege if abs(e["dauer"] - laufzeit) <= toleranz]
        if not kandidaten:   # z. B. Extended-Fassung: deutlich länger als die Kinofassung
            kandidaten = [e for e in eintraege if e["dauer"] >= 0.8 * laufzeit][:3]
            if kandidaten:
                hinweise.append("keine_passende_laenge")
    else:
        kandidaten = []
    if not kandidaten:
        kandidaten = lang[:1]
        hinweise.append("nach_laenge")
    if len(kandidaten) > 1 and not abbrechen():
        info(f"  {len(kandidaten)} titles have the right length – comparing subtitles ...")
        ref = film_untertitel(cfg, tmdb_id, leser.sprache)
        if ref:
            ref_bg = bigramme(ref)
            for e in kandidaten:
                if abbrechen():
                    break
                try:
                    text, _ = leser.text_lesen(e["datei"], e["meta"], lambda t: (True, ""))
                    e["score"] = round(aehnlichkeit(bigramme(text), ref_bg), 4)
                    info(f"    {e['datei'].name}: {e['dauer']:.0f} min, {e['score']:.0%} like the movie subtitle")
                except Exception as ex:
                    e["hinweis"] = str(ex)[:200]
            mit = sorted((e for e in kandidaten if e["score"] is not None), key=lambda e: -e["score"])
            if mit:
                if len(mit) > 1 and mit[0]["score"] - mit[1]["score"] < 0.05:
                    hinweise.append("mehrere_aehnlich")   # z. B. gleiche Szenen, andere Reihenfolge (Playlist)
                kandidaten = mit + [e for e in kandidaten if e["score"] is None]
        else:
            hinweise.append("kein_untertitel")
            # ohne Vergleich: der Titel, der der Laufzeit am nächsten ist
            kandidaten.sort(key=lambda e: abs(e["dauer"] - laufzeit) if laufzeit else -e["dauer"])
        if "mehrere_aehnlich" in hinweise or "kein_untertitel" in hinweise:
            hinweise.append("bitte_pruefen")
    haupt = kandidaten[0]
    haupt["rolle"] = "film"
    if laufzeit and haupt["dauer"] - laufzeit > 8:
        hinweise.append("laenger")   # vermutlich Extended / Director's Cut
    for e in eintraege:
        e.pop("meta", None)
        if e is not haupt and e in kandidaten:
            e["hinweis"] = e["hinweis"] or "gleich lang wie der Film"
    info(f"  Main movie: {haupt['datei'].name} ({haupt['dauer']:.0f} min)")
    return {"film": film, "dateien": eintraege, "hinweise": hinweise}


def film_plan(quelle, ziel, film, zuordnung, edition=None):
    """zuordnung: {Datei (Path): 'film' | 'extra' | None}. Gibt (wurzel, plan) für umbenennen_ausfuehren zurück.
    Hauptfilm -> <ziel>/<Titel (Jahr) [tmdbid]>/<…>.mkv, Extras -> <…>/extras/<alter Name>."""
    quelle, ziel = Path(quelle), Path(ziel)
    try:
        wurzel = Path(os.path.commonpath([str(quelle), str(ziel)]))
    except ValueError:
        raise RuntimeError("Quell- und Zielordner müssen auf demselben Laufwerk bzw. derselben Freigabe liegen.")
    ordnername, dateiname = film_name(film["titel"], film.get("jahr"), film.get("id"), edition)
    basis = ziel / ordnername
    filme = [d for d, r in zuordnung.items() if r == "film"]
    if len(filme) != 1:
        raise RuntimeError("Bitte genau eine Datei als Hauptfilm wählen.")
    plan, belegt = [], set()
    for d, rolle in zuordnung.items():
        if rolle == "film":
            z = basis / (dateiname + d.suffix)
        elif rolle == "extra":
            name = d.name
            if name.lower() in belegt:   # gleicher Name auf CD1 und CD2
                name = f"{d.parent.name} - {name}"
            z = basis / EXTRAS_ORDNER / name
        else:
            continue
        belegt.add(z.name.lower())
        plan.append((d, relativ(wurzel, z)))
    return wurzel, plan


# --------------------------------------------------------------------------- #
#  Umbenennen / Rückgängig
# --------------------------------------------------------------------------- #

def undo_log(ordner):
    """Pfad des Umbenennen-Protokolls im Serienordner (auch der Name früherer Versionen) oder None."""
    for name in (LOG_NAME, LOG_NAME_ALT):
        if (Path(ordner) / name).exists():
            return Path(ordner) / name
    return None


def rueckgaengig(ordner, behalten=()):
    ordner = Path(ordner)
    log_datei = undo_log(ordner)
    if not log_datei:
        sys.exit(f"Kein Protokoll gefunden: {Path(ordner) / LOG_NAME}")
    with open(log_datei, newline="", encoding="utf-8") as f:
        zeilen = list(csv.DictReader(f, delimiter=";"))
    # Zeilen eines Durchgangs haben dieselbe Zeit. Durchgänge rückwärts abarbeiten, innerhalb eines
    # Durchgangs über Zwischennamen – so klappen auch getauschte Namen (E04 <-> E06).
    durchgaenge = []
    for z in zeilen:
        if durchgaenge and durchgaenge[-1][0]["zeit"] == z["zeit"]:
            durchgaenge[-1].append(z)
        else:
            durchgaenge.append([z])
    geleert = []
    for gruppe in reversed(durchgaenge):
        for z in gruppe:   # von RipNamer angelegte .srt (ohne alten Namen) wieder löschen
            if not z["alt"] and (ordner / z["neu"]).is_file():
                (ordner / z["neu"]).unlink()
                info(f"  - {z['neu']}")
        gruppe = [z for z in gruppe if z["alt"]]
        wandern = {z["neu"] for z in gruppe if (ordner / z["neu"]).exists()}
        plan = []
        for z in gruppe:
            if z["neu"] not in wandern:
                info(f"  skipped: {z['neu']} (missing)")
            elif (ordner / z["alt"]).exists() and z["alt"] not in wandern:
                info(f"  skipped: {z['neu']} ('{z['alt']}' already exists)")
            else:
                plan.append((ordner / z["neu"], ordner / z["alt"]))
        zwischen = []
        for i, (neu, alt) in enumerate(plan):
            tmp = neu.with_name(f"{TMP_PREFIX}u{i}_{neu.name}")
            neu.rename(tmp)
            zwischen.append((neu, tmp, alt))
        for neu, tmp, alt in zwischen:
            alt.parent.mkdir(parents=True, exist_ok=True)
            tmp.rename(alt)
            geleert.append(neu.parent)
            info(f"  {relativ(ordner, neu)}  ->  {relativ(ordner, alt)}")
    leere_ordner_entfernen(ordner, geleert, behalten)
    for g in {Path(g) for g in geleert if Path(g).name == SPECIALS_ORDNER}:   # leeren Season 00 wieder weg
        try:
            g.rmdir()
        except OSError:
            pass
    ignore = ordner / AUSSORTIERT_ORDNER / ".ignore"   # _aussortiert enthält nur noch .ignore -> weg damit
    if ignore.exists() and [p.name for p in ignore.parent.iterdir()] == [".ignore"]:
        ignore.unlink()
        ignore.parent.rmdir()
    log_datei.rename(log_datei.with_suffix(f".rueckgaengig_{int(time.time())}.csv"))
    info("Done, old names restored.")


# --------------------------------------------------------------------------- #
#  Programmkern (wird von der Kommandozeile und von der Oberfläche genutzt)
# --------------------------------------------------------------------------- #

def alte_daten_uebernehmen():
    """Übernimmt Daten früherer Versionen einmalig in den Ordner "data":
    aus dem Benutzerprofil (~/.serien_umbenennen) und aus dem früheren Ordner "daten" (deutsche Namen).
    Datei für Datei; was es im neuen Ordner schon gibt, bleibt am alten Ort liegen (nichts wird überschrieben)."""
    verschoben = 0
    for alt in ALTE_DATEN_ORDNER:
        if not alt.is_dir() or alt.resolve() == DATEN_ORDNER.resolve():
            continue
        try:
            for quelle in sorted(alt.rglob("*")):
                if not quelle.is_file():
                    continue
                rel = quelle.relative_to(alt)
                if len(rel.parts) == 1:
                    rel = Path(ALTE_DATEINAMEN.get(rel.name, rel.name))
                ziel = DATEN_ORDNER / rel
                if ziel.resolve() == PROTOKOLL_DATEI.resolve() or ziel.exists():
                    if quelle.name == "protokoll.txt":
                        quelle.unlink()  # altes Protokoll wird nicht mehr gebraucht
                    continue
                ziel.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(quelle), str(ziel))
                verschoben += 1
            for ordner in sorted((p for p in alt.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
                try:
                    ordner.rmdir()  # nur leere Ordner
                except OSError:
                    pass
            alt.rmdir()
        except OSError as e:
            log(f"Old data from {alt} not fully moved: {e}")
    if verschoben:
        info(f"{verschoben} saved files from earlier versions moved to {DATEN_ORDNER}.")


class Stoppuhr:
    """Misst, wie lange jeder Arbeitsschritt dauert (für Oberfläche und Protokoll)."""

    def __init__(self):
        self.schritte = []

    def schritt(self, schluessel):
        self.ende()
        self.schritte.append({"key": schluessel, "start": time.time(), "ende": None})

    def ende(self):
        if self.schritte and self.schritte[-1]["ende"] is None:
            self.schritte[-1]["ende"] = time.time()
            x = self.schritte[-1]
            log(f"Step '{x['key']}': {x['ende'] - x['start']:.1f} s")

    def als_liste(self):
        jetzt = time.time()
        return [{"key": x["key"], "start": x["start"], "dauer": round((x["ende"] or jetzt) - x["start"], 2),
                 "laeuft": x["ende"] is None} for x in self.schritte]

    def gesamt(self):
        return sum(x["dauer"] for x in self.als_liste())


def _log_grenze_bytes():
    """log_max_mb aus der config.ini (ohne die ganze Konfiguration zu laden), Standard 500 MB."""
    try:
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(CONFIG_DATEI, encoding="utf-8")
        mb = float(cfg.get("allgemein", "log_max_mb", fallback="500").replace(",", ".") or 500)
    except Exception:
        mb = 500
    return max(0.0, mb) * 1024 * 1024


def protokoll_aufheben():
    """Schiebt das letzte log.txt nach data/logs/log_<Datum>_<Uhrzeit>.txt und löscht die ältesten
    Protokolle, sobald alle zusammen größer als log_max_mb sind (0 = keine alten Protokolle aufheben)."""
    grenze = _log_grenze_bytes()
    if PROTOKOLL_DATEI.exists() and PROTOKOLL_DATEI.stat().st_size > 0 and grenze > 0:
        PROTOKOLL_ORDNER.mkdir(parents=True, exist_ok=True)
        stempel = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(PROTOKOLL_DATEI.stat().st_mtime))
        ziel, n = PROTOKOLL_ORDNER / f"log_{stempel}.txt", 1
        while ziel.exists():
            n += 1
            ziel = PROTOKOLL_ORDNER / f"log_{stempel}_{n}.txt"
        shutil.move(str(PROTOKOLL_DATEI), str(ziel))
    if not PROTOKOLL_ORDNER.is_dir():
        return
    alte = sorted((p for p in PROTOKOLL_ORDNER.glob("log_*.txt") if p.is_file()), key=lambda p: p.stat().st_mtime)
    gesamt = sum(p.stat().st_size for p in alte)
    while alte and gesamt > grenze:
        p = alte.pop(0)
        gesamt -= p.stat().st_size
        p.unlink()


def cache_stand():
    """Größe des Zwischenspeichers: {"subs": {anzahl, bytes, serien}, "ocr": {anzahl, bytes}}."""
    aus = {}
    for art in ("subs", "ocr"):
        ordner = CACHE_ORDNER / art
        dateien = [p for p in ordner.rglob("*") if p.is_file()] if ordner.is_dir() else []
        aus[art] = {"anzahl": len(dateien), "bytes": sum(p.stat().st_size for p in dateien)}
    subs = CACHE_ORDNER / "subs"
    aus["subs"]["serien"] = sum(1 for p in subs.iterdir() if p.is_dir()) if subs.is_dir() else 0
    return aus


def cache_leeren(art):
    """Löscht heruntergeladene Vergleichs-Untertitel ("subs"), erkannte Texte ("ocr") oder beides ("alle").
    Beim nächsten Scan wird alles neu geladen bzw. neu erkannt. Gibt die Anzahl gelöschter Dateien zurück."""
    arten = {"subs": ["subs"], "ocr": ["ocr"], "alle": ["subs", "ocr"]}.get(art)
    if not arten:
        raise RuntimeError(f"Unbekannte Auswahl: {art}")
    anzahl = 0
    for a in arten:
        ordner = CACHE_ORDNER / a
        if ordner.is_dir():
            anzahl += sum(1 for p in ordner.rglob("*") if p.is_file())
            shutil.rmtree(ordner, ignore_errors=True)
    log(f"Cache cleared ({art}): {anzahl} files")
    return anzahl


def protokoll_starten(beschreibung):
    global PROTOKOLL
    if PROTOKOLL:
        try:
            PROTOKOLL.close()
        except Exception:
            pass
    DATEN_ORDNER.mkdir(parents=True, exist_ok=True)
    try:
        protokoll_aufheben()
    except OSError:
        pass  # Aufheben ist nur ein Extra – das neue Protokoll geht trotzdem
    PROTOKOLL = open(PROTOKOLL_DATEI, "w", encoding="utf-8")
    log(f"Start: {beschreibung}")
    log(f"Python {sys.version.split()[0]}, {sys.platform}")


def natuerlich(text):
    """Sortierschlüssel: CD2 vor CD10, (2) vor (10)."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def mkv_dateien(ordner, tiefe=2):
    """Alle MKVs im Ordner und in Unterordnern (z. B. CD1, CD2) – ohne den extras-Ordner."""
    ordner = Path(ordner)
    erg = []
    for wurzel, unterordner, dateien in os.walk(ordner):
        rel = Path(wurzel).relative_to(ordner)
        if len(rel.parts) >= tiefe:
            unterordner[:] = []
        unterordner[:] = [u for u in unterordner if u.lower() not in (EXTRAS_ORDNER, SPECIALS_ORDNER.lower(), "specials")
                          and not u.startswith(".")]
        for name in dateien:
            if name.lower().endswith(".mkv") and not name.startswith((TMP_PREFIX, "__umbenennen_")):
                erg.append(Path(wurzel) / name)
    return sorted(erg, key=lambda p: natuerlich(p.relative_to(ordner).as_posix()))


def relativ(ordner, datei):
    return Path(datei).relative_to(ordner).as_posix()


def ist_extra_vorschlag(ergebnis):
    """Automatisch in die Extras: was beim Scan übersprungen wurde ('Alle abspielen', kurze Clips)
    und Dateien ganz ohne Untertitel. Unsichere oder nicht erkannte Dateien bleiben liegen."""
    h = ergebnis["hinweis"]
    return (ergebnis["ep"] is None and ergebnis["status"] == "-"
            and (h.startswith("übersprungen") or h.startswith("kein Treffer") or "gar keine Untertitel" in h))


def extras_name(muster, staffel, nr, endung=".mkv"):
    """z. B. 'Staffel 8 - Extras 03.mkv'"""
    return dateiname_sauber((muster or EXTRAS_MUSTER).replace("{staffel}", str(staffel))
                            .replace("{nr}", f"{nr:02d}")) + endung


def extras_startnummer(ordner, muster, staffel):
    """Erste freie Nummer: zählt hinter schon vorhandenen Extras im extras-Ordner weiter."""
    vor, _, nach = (muster or EXTRAS_MUSTER).replace("{staffel}", str(staffel)).partition("{nr}")
    regex = re.compile(re.escape(dateiname_sauber(vor + "#")[:-1]) + r"(\d+)" + re.escape(nach) + "$", re.I)
    hoechste = 0
    extras = Path(ordner) / EXTRAS_ORDNER
    if extras.is_dir():
        for p in extras.rglob("*"):
            m = regex.match(p.stem) if p.is_file() else None
            if m:
                hoechste = max(hoechste, int(m.group(1)))
    return hoechste + 1


def extras_nummerieren(ordner, dateien, muster, staffel):
    """Laufende Nummern für die Extras eines Durchgangs: über alle CD-Ordner hinweg, natürlich sortiert."""
    neu = [d for d in dateien if not in_extras_ordner(ordner, d)]
    start = extras_startnummer(ordner, muster, staffel)
    return {d: start + i for i, d in enumerate(sorted(neu, key=lambda d: natuerlich(relativ(ordner, d))))}


def in_extras_ordner(ordner, datei):
    teile = Path(datei).relative_to(ordner).parts
    return len(teile) > 1 and teile[0].lower() == EXTRAS_ORDNER


def ziel_relativ(ordner, datei, aktion, serienname, staffel, episoden, folgen_in_staffelordner=True,
                 extra_nr=None, extras_muster=None, specials=None):
    """aktion: Folgennummer, Doppelfolge ("23-24" oder [23, 24]), Special ("sp:5") oder 'extras'.
    Gibt den Zielpfad relativ zum Staffelordner zurück (Specials: ../Season 00/…).
    Extras: extras/<CD-Ordner>/<Staffel n - Extras nn>.mkv (ohne extra_nr behalten sie ihren Namen)."""
    rel = Path(datei).relative_to(ordner)
    unter = list(rel.parent.parts)
    if aktion == "extras":
        if in_extras_ordner(ordner, datei):
            return rel.as_posix()  # liegt schon im extras-Ordner
        name = extras_name(extras_muster, staffel, extra_nr, rel.suffix) if extra_nr else rel.name
        return "/".join([EXTRAS_ORDNER] + unter + [name])
    sp = special_nummer(aktion)
    if sp is not None:
        titel = (specials or {}).get(sp) or f"Special {sp}"
        name = neuer_name(serienname, 0, sp, titel, rel.suffix)
        unterordner = specials_ordner_relativ(ordner)
        return f"{unterordner}/{name}" if unterordner else name
    folgen = aktion_folgen(aktion)
    if not folgen:
        raise RuntimeError(f"Unbekannte Auswahl: {aktion}")
    name = neuer_name(serienname, staffel, folgen, [episoden[f] for f in folgen], Path(datei).suffix)
    return name if folgen_in_staffelordner else "/".join(unter + [name])


def leere_ordner_entfernen(ordner, kandidaten, behalten=()):
    """Entfernt nur LEERE Unterordner (z. B. CD1 nach dem Verschieben), nie den Staffelordner selbst
    und nie einen Ordner aus behalten (z. B. „Nicht Sortiert“ oder den Filme-Ordner)."""
    ordner = Path(ordner).resolve()
    behalten = {Path(b).resolve() for b in behalten}
    for k in sorted({Path(k) for k in kandidaten}, key=lambda x: -len(x.parts)):
        k = k.resolve()
        while k != ordner and ordner in k.parents and k not in behalten:
            try:
                k.rmdir()  # klappt nur, wenn der Ordner leer ist
                info(f"  removed empty folder: {k.relative_to(ordner).as_posix()}")
            except OSError:
                break
            k = k.parent


def untertitel_besorgen(cfg, tmdb, tmdb_id, serienname, staffel, episoden):
    """Lädt fehlende Vergleichs-Untertitel aus allen Quellen und prüft sie untereinander.
    Gibt ({ep: text}, cache) zurück; cache.hinweise enthält Warnungen zu falschen Untertiteln."""
    sprache = cfg.get("allgemein", "sprache", fallback="en")
    cache = UntertitelCache(tmdb_id, staffel, sprache)
    cache.hinweise = []
    k = lambda abschnitt, feld: cfg.get(abschnitt, feld, fallback="").strip()
    quellen = None

    def laden():
        nonlocal quellen
        fehlend = set(episoden) - set(cache.alle())
        if not fehlend:
            return
        info(f"Downloading subtitles for {len(fehlend)} episodes ...")
        if quellen is None:
            imdb_id, tvdb_id = tmdb.externe_ids(tmdb_id)
            os_client = OpenSubtitles(k("opensubtitles", "api_key"), k("opensubtitles", "username"),
                                      k("opensubtitles", "password"))
            quellen = [  # Reihenfolge: großzügigste Quelle zuerst, OpenSubtitles (Tageslimit) zuletzt
                lambda f: subdl_laden(k("subdl", "api_key"), tmdb_id, staffel, sprache, cache, f),
                lambda f: gestdown_laden(tvdb_id if cfg.get("gestdown", "aktiv", fallback="ja")
                                         .lower() not in ("nein", "no", "0", "false") else None,
                                         staffel, sprache, cache, f),
                lambda f: subsource_laden(k("subsource", "api_key"), imdb_id, serienname, staffel,
                                          sprache, cache, f),
                lambda f: os_client.laden(tmdb_id, staffel, sprache, cache, f),
            ]
        for quelle in quellen:
            fehlend = set(episoden) - set(cache.alle())
            if not fehlend:
                break
            try:
                quelle(fehlend)
            except Exception as e:
                info(f"  Source skipped because of an error: {ohne_schluessel(e)}")

    try:
        d = tmdb._get(f"/tv/{tmdb_id}/season/{staffel}")
        laufzeiten = {e["episode_number"]: e["runtime"] for e in d.get("episodes", []) if e.get("runtime")}
    except Exception:
        laufzeiten = {}
    doppel_referenzen_teilen(cache, episoden, laufzeiten)   # schon gespeicherte Doppelfolgen-Untertitel
    laden()
    # Falsch beschriftete Downloads finden (z. B. 'E10' enthält E08) und durch andere Quellen ersetzen
    for _runde in range(3):
        doppel_referenzen_teilen(cache, episoden, laufzeiten)
        verwerfen, hinweise = referenzen_pruefen(cache, episoden, laufzeiten)
        if not verwerfen:
            cache.hinweise += [h for h in hinweise if h["art"] == "unklar"]
            break
        cache.hinweise += [h for h in hinweise if h["art"] == "verworfen"]
        for ep in verwerfen:
            cache.verwerfen(ep)
        laden()
    referenzen = {ep: t for ep, t in cache.alle().items() if ep in episoden}
    fehlend = sorted(set(episoden) - set(referenzen))
    for h in cache.hinweise:
        h["ersetzt"] = [x for x in h["folgen"] if x in referenzen] if h["art"] == "verworfen" else []
    info(f"Reference subtitles available: {len(referenzen)}/{len(episoden)}"
         + (f"  (missing: {', '.join(f'E{e:02d}' for e in fehlend)})" if fehlend else ""))
    return referenzen, cache


def anzahl_parallel(cfg):
    """Wie viele Dateien gleichzeitig gelesen werden (config: parallel, 1 bis 8)."""
    try:
        n = int(float(str(cfg.get("allgemein", "parallel", fallback="3")).strip() or 3))
    except ValueError:
        n = 3
    return max(1, min(8, n))


def parallel_ausfuehren(auftraege, arbeit, n, fertig=None, abbrechen=None):
    """Führt arbeit(auftrag) für alle Aufträge mit n gleichzeitigen Arbeitern aus.
    fertig(anzahl_erledigt, auftrag) wird nach jedem Auftrag aufgerufen. Gibt {auftrag: ergebnis} zurück;
    nach abbrechen() werden keine neuen Aufträge mehr begonnen (fehlen dann im Ergebnis)."""
    abbrechen = abbrechen or (lambda: False)
    ergebnisse = {}

    def sicher(auftrag):
        if abbrechen():
            return auftrag, None, True
        return auftrag, arbeit(auftrag), False

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, n)) as pool:
        for nr, zukunft in enumerate(concurrent.futures.as_completed([pool.submit(sicher, a) for a in auftraege]), 1):
            auftrag, erg, uebersprungen = zukunft.result()
            if not uebersprungen:
                ergebnisse[auftrag] = erg
            if fertig:
                fertig(nr, auftrag)
    return ergebnisse


def analysieren(cfg, dateien, episoden, referenzen, auch_unsichere=False, fortschritt=None, laufzeit=None,
                phase=None):
    """Liest alle MKVs, vergleicht und ordnet zu.
    Gibt Liste von Ergebnissen zurück (eine pro Datei, gleiche Reihenfolge wie dateien):
    {datei, ep, doppel ([23, 24] bei Doppelfolgen), status ('OK','??','AU','-'), score, abstand, quelle, hinweis, top}"""
    min_score = cfg.getfloat("allgemein", "min_score", fallback=0.15)
    min_abstand = cfg.getfloat("allgemein", "min_abstand", fallback=0.05)
    schnell_score = cfg.getfloat("allgemein", "schnell_min_score", fallback=0.50)
    schnell_abstand = cfg.getfloat("allgemein", "schnell_min_abstand", fallback=0.25)

    phase = phase or (lambda schluessel: None)   # meldet den Beginn jedes Arbeitsschritts (Stoppuhr)
    leser = MkvLeser(cfg)
    metas, dauer, zeit = {}, {}, {}
    phase("untersuchen")
    for d in dateien:
        metas[d] = leser.untersuchen(d)
        dauer[d] = leser.dauer_minuten(metas[d])
    # Typische Folgenlänge: von TMDB. Sonst Median der Dateien über 5 Minuten
    # (nicht aller Dateien – MakeMKV legt oft Dutzende Schnipsel unter 1 Minute an).
    if laufzeit:
        median, herkunft = float(laufzeit), "TMDB"
    else:
        lange = [v for v in dauer.values() if v >= 5]
        median = statistics.median(lange) if lange else (statistics.median(dauer.values()) if dauer else 0)
        herkunft = "files over 5 min"
    info(f"Typical episode length: {median:.0f} min ({herkunft}) – shorter than {0.4 * median:.0f} min counts as extra, "
         f"{1.7 * median:.0f}–{2.6 * median:.0f} min as possible double episode, longer as 'Play all'")
    log("Files and lengths: " + ", ".join(f"{d.parent.name}/{d.name}"
                                            f"={dauer[d]:.1f}" for d in dateien))
    abgleich = Abgleich(referenzen)

    def ist_eindeutig(text):
        sc = abgleich.bewerte(text)
        werte = sorted(sc.values(), reverse=True) + [0, 0]
        ok = werte[0] >= schnell_score and werte[0] - werte[1] >= schnell_abstand
        return ok, f"({werte[0]:.0%}, Abstand {werte[0] - werte[1]:.0%})"

    scores, hinweise, quellen = {}, {}, {}
    kein_treffer = {}   # ganz gelesen, aber zu keiner Folge passend -> Extra (Werte nur für die Anzeige)
    doppel_kandidaten = set()   # doppelt lange Dateien: Doppelfolge oder 'Alle abspielen' – wird nach dem Lesen entschieden
    zu_lesen = []
    for d in dateien:
        if median and dauer[d] > 1.7 * median and len(dateien) > 2:
            if dauer[d] > 2.6 * median:
                hinweise[d] = f"übersprungen: {dauer[d]:.0f} min – vermutlich 'Alle abspielen'-Titel"
                continue
            doppel_kandidaten.add(d)
        elif dauer[d] < 0.4 * median:
            hinweise[d] = f"übersprungen: nur {dauer[d]:.0f} min – vermutlich Extra/Trailer"
            continue
        zu_lesen.append(d)

    n_parallel = anzahl_parallel(cfg)
    info(f"Reading {len(zu_lesen)} files ({n_parallel} at a time) ...")
    phase("lesen")

    def lesen(d):
        info(f"  reading {d.name} ({dauer[d]:.0f} min{', double episode?' if d in doppel_kandidaten else ''}) ...")
        log(f"--- {d.name}")
        t0 = time.time()
        try:
            # Doppelfolge? Dann die ganze Datei lesen – der Anfang zeigt nur die erste Hälfte
            text, quelle = leser.text_lesen(d, metas[d], ist_eindeutig, nur_ganz=d in doppel_kandidaten)
            return text, quelle, None, time.time() - t0
        except Exception as e:
            log(f"Error with {d.name}: {traceback.format_exc()}")
            return None, None, e, time.time() - t0

    if fortschritt:
        fortschritt(0, len(dateien), zu_lesen[0].name if zu_lesen else "")
    uebersprungen = len(dateien) - len(zu_lesen)
    gelesen = parallel_ausfuehren(
        zu_lesen, lesen, n_parallel,
        fertig=(lambda nr, d: fortschritt(uebersprungen + nr, len(dateien), d.name)) if fortschritt else None)

    for d in zu_lesen:
        text, quelle, fehler, zeit[d] = gelesen[d]
        if fehler is not None:
            if "gar keine Untertitel" in str(fehler):
                hinweise[d] = "gar keine Untertitel – vermutlich Extra"
                info(f"      {d.name}: no subtitles – probably an extra")
            else:
                hinweise[d] = f"Fehler: {fehler}"
                info(f"      {d.name}: error: {fehler}")
            doppel_kandidaten.discard(d)
            continue
        if not referenzen:
            continue
        scores[d] = abgleich.bewerte(text)
        quellen[d] = quelle
        best = max(scores[d], key=scores[d].get)
        info(f"      {d.name}: {quelle}, best match E{best:02d} ({scores[d][best]:.0%})")
        top = sorted(scores[d].items(), key=lambda x: -x[1])[:3]
        log(f"  {d.name} Top 3: " + ", ".join(f"E{e:02d}={v:.1%}" for e, v in top))
        # Ganze Datei gelesen, aber zu keiner Folge passend (z. B. Doku, Making-of): Extra.
        # Nur wenn es für jede Folge einen Vergleich gibt – sonst könnte es die Folge ohne Vergleich sein.
        if (scores[d][best] < min_score and "ganze Datei" in (quelle or "") and d not in doppel_kandidaten
                and all(ep in referenzen for ep in episoden)):
            hinweise[d] = f"kein Treffer: passt zu keiner Folge (beste E{best:02d} mit {scores[d][best]:.0%}) – vermutlich Extra"
            info(f"      {d.name}: matches no episode – probably an extra (documentary, making-of …)")
            kein_treffer[d] = scores.pop(d)
    if fortschritt:
        fortschritt(len(dateien), len(dateien), "")

    phase("zuordnen")
    # erst die normal langen Dateien – so kann ein 'Alle abspielen'-Titel keiner echten Folge den Platz wegnehmen
    zuordnung = zuordnen({d: v for d, v in scores.items() if d not in doppel_kandidaten})
    sicherheit = {}
    for d, ep in list(zuordnung.items()):
        sc = scores[d][ep]
        zweit = max([v for e, v in scores[d].items() if e != ep] or [0])
        if sc >= min_score and sc - zweit >= min_abstand:
            sicherheit[d] = "OK"
        else:
            sicherheit[d] = "??"
            if not auch_unsichere:
                del zuordnung[d]  # unsichere Folge bleibt frei

    # doppelt lange Dateien: Doppelfolge (zwei aufeinanderfolgende, noch freie Folgen), eine lange Folge
    # (TMDB zählt sie als eine) – oder ein 'Alle abspielen'-Titel, dessen Folgen schon einzeln da sind
    doppel = {}
    for d in sorted((d for d in doppel_kandidaten if d in scores), key=lambda d: natuerlich(d.as_posix())):
        sc = scores[d]
        belegt = set(zuordnung.values()) | {f for fl in doppel.values() for f in fl}
        rang = sorted(sc, key=sc.get, reverse=True) + [None, None, None]
        a, b, c = rang[0], rang[1], rang[2]
        wert = lambda ep: sc.get(ep, 0) if ep is not None else 0
        if (a is not None and b is not None and abs(a - b) == 1 and not {a, b} & belegt
                and wert(b) >= min_score and wert(b) - wert(c) >= min_abstand):
            erste = min(a, b)
            zuordnung[d], doppel[d], sicherheit[d] = erste, [erste, erste + 1], "OK"
            info(f"      {d.name}: double episode E{erste:02d}+E{erste + 1:02d} ({wert(erste):.0%} / {wert(erste + 1):.0%})")
        elif (a is not None and a not in belegt and a + 1 in episoden and a + 1 not in referenzen
              and a + 1 not in belegt and wert(a) >= min_score and wert(a) - wert(b) >= min_abstand):
            # für die zweite Hälfte gibt es keinen Vergleichs-Untertitel -> vermutlich Doppelfolge, bitte prüfen
            zuordnung[d], doppel[d], sicherheit[d] = a, [a, a + 1], "AU"
            info(f"      {d.name}: probably double episode E{a:02d}+E{a + 1:02d} (no reference for E{a + 1:02d})")
        elif a is not None and a not in belegt and wert(a) >= min_score and wert(a) - wert(b) >= min_abstand:
            zuordnung[d], sicherheit[d] = a, "OK"   # eine (lange) Folge
        else:
            hinweise[d] = f"übersprungen: {dauer[d]:.0f} min – vermutlich 'Alle abspielen'-Titel"
            info(f"      {d.name}: episodes already present separately – probably a 'Play all' title")
            scores.pop(d, None)

    # Ausschluss: genau eine Datei und eine Folge ohne Vergleichs-Untertitel übrig
    vergeben = set(zuordnung.values()) | {f for fl in doppel.values() for f in fl}
    offen_dateien = [d for d in dateien if d not in zuordnung and d not in hinweise
                     and sicherheit.get(d) != "??"]
    offen_folgen = [e for e in episoden if e not in vergeben and e not in referenzen]
    if (len(offen_dateien) == 1 and len(offen_folgen) == 1
            and all(s == "OK" for s in sicherheit.values())):
        d, ep = offen_dateien[0], offen_folgen[0]
        zuordnung[d] = ep
        sicherheit[d] = "AU"

    ergebnisse = []
    for d in dateien:
        sc = scores.get(d, {})
        ep = zuordnung.get(d)
        if d in kein_treffer:
            ergebnisse.append({
                "datei": d, "ep": None, "doppel": None, "vorschlag": None, "status": "-", "score": 0,
                "abstand": 0, "quelle": quellen.get(d, ""), "hinweis": hinweise[d],
                "top": sorted(kein_treffer[d].items(), key=lambda x: -x[1])[:3],
                "dauer": dauer.get(d, 0), "zeit": round(zeit.get(d, 0), 2)})
            continue
        if ep is None and sicherheit.get(d) == "??":  # unsicher: besten Kandidaten trotzdem zeigen
            ep_vorschlag = max(sc, key=sc.get) if sc else None
        else:
            ep_vorschlag = ep
        wert = sc.get(ep_vorschlag, 0) if ep_vorschlag else 0
        if d in doppel:   # Doppelfolge: beide Hälften zusammen (jede Hälfte deckt nur ihren Teil des Textes ab)
            wert = min(1.0, sum(sc.get(f, 0) for f in doppel[d]))
        andere = [v for e, v in sc.items() if e != ep_vorschlag and e not in doppel.get(d, [])]
        zweit = max(andere or [0])
        ergebnisse.append({
            "datei": d, "ep": ep, "doppel": doppel.get(d), "vorschlag": ep_vorschlag,
            "status": sicherheit.get(d, "-") if d in zuordnung or sicherheit.get(d) == "??" else "-",
            "score": wert, "abstand": wert - zweit if ep_vorschlag else 0,
            "quelle": quellen.get(d, ""), "hinweis": hinweise.get(d, ""),
            "top": sorted(sc.items(), key=lambda x: -x[1])[:3],
            "dauer": dauer.get(d, 0), "zeit": round(zeit.get(d, 0), 2),
        })
    log("=== Result ===")
    for e in ergebnisse:
        ziel = ("+".join(f"E{x:02d}" for x in e["doppel"]) if e["doppel"] else f"E{e['ep']:02d}" if e["ep"]
                else "Extra" if ist_extra_vorschlag(e) else "bleibt liegen")
        log(f"  {e['datei'].parent.name}/{e['datei'].name}: {e['dauer']:.1f} min -> {ziel} "
            f"[{e['status']}] {e['score']:.0%} {e['hinweis'][:80]}")
    return ergebnisse


def ergebnis_aktion(e):
    """Standard-Auswahl für ein Ergebnis: Folge, Doppelfolge "23-24", Special "sp:5", 'extras' oder None."""
    if e.get("doppel"):
        return f"{e['doppel'][0]}-{e['doppel'][-1]}"
    if e.get("ep"):
        return e["ep"]
    if e.get("special"):
        return f"sp:{e['special']['nr']}"
    return "extras" if ist_extra_vorschlag(e) else None


# --------------------------------------------------------------------------- #
#  Sprache prüfen: Hat die Spur in der eingestellten Sprache überhaupt Dialoge?
# --------------------------------------------------------------------------- #
# Manche Blu-rays (z. B. die deutsche „Chernobyl“) haben als englische Untertitel nur Einblendungen
# (Ort, Uhrzeit) – ein paar Dutzend Zeilen pro Folge. Damit lässt sich keine Folge erkennen. Dann wird
# automatisch eine andere Sprache mit vollständigen Untertiteln genommen (und laut gewarnt).

NUR_EINBLENDUNGEN_PRO_MIN = 3.0   # weniger Untertitel pro Minute = nur Einblendungen, keine Dialoge
SCHNELL_ERSTER_SCHRITT = 3        # Schnell-Modus: erst so viele Minuten lesen, dann bis schnell_minuten
SPRACHE_MIN_MINUTEN = 15          # kürzere Dateien (Extras) zählen nicht mit
SPRACHE_STICHPROBE = 12           # so viele Dateien werden höchstens angeschaut
VIEL_GROESSER = 3                 # andere Sprache muss so viel mal mehr Untertitel haben


def _untertitel_anzahlen(leser, datei, meta):
    """{Spur-ID: Anzahl Untertitel-Blöcke}. Quelle: Statistik-Tags (NUMBER_OF_FRAMES, von MakeMKV und
    MKVToolNix geschrieben), sonst die Index-Einträge (mkvmerge legt für jeden Untertitel einen an)."""
    subs = [t for t in meta.get("tracks", []) if t.get("type") == "subtitles"]
    anzahl = {t["id"]: t["properties"].get("tag_number_of_frames") for t in subs}
    if any(v is None for v in anzahl.values()):
        try:   # neuere mkvmerge-Versionen zeigen die Statistik-Tags in -J nicht mehr an
            r = subprocess.run([leser.mkvextract, str(datei), "tags", "-"], capture_output=True,
                               timeout=120)
            import xml.etree.ElementTree as ET
            nach_uid = {}
            for tag in ET.fromstring(r.stdout.decode("utf-8", "ignore") or "<Tags/>").iter("Tag"):
                uid = tag.findtext("Targets/TrackUID")
                for simple in tag.iter("Simple"):
                    if uid and simple.findtext("Name") == "NUMBER_OF_FRAMES":
                        nach_uid[str(uid)] = simple.findtext("String")
            for t in subs:
                if anzahl[t["id"]] is None and str(t["properties"].get("uid")) in nach_uid:
                    anzahl[t["id"]] = nach_uid[str(t["properties"].get("uid"))]
        except Exception as e:
            log(f"Language check: tags of {Path(datei).name} not readable: {e}")
    for t in subs:
        if anzahl[t["id"]] is None:
            anzahl[t["id"]] = t["properties"].get("num_index_entries")
    return {k: int(v) for k, v in anzahl.items() if v is not None and str(v).isdigit()}


def _spuren_pro_sprache(meta, minuten, anzahlen):
    """{Sprache (2 Buchstaben): Untertitel pro Minute der besten lesbaren Spur} – None, wenn für eine
    Spur keine Anzahl bekannt ist."""
    werte = {}
    for t in meta.get("tracks", []):
        if t.get("type") != "subtitles":
            continue
        p = t.get("properties", {})
        if p.get("codec_id", "") not in ("S_HDMV/PGS", "S_VOBSUB", "S_TEXT/UTF8", "S_TEXT/ASS", "S_TEXT/SSA"):
            continue
        if p.get("forced_track"):
            continue
        anzahl = anzahlen.get(t["id"])
        if anzahl is None:
            return None
        lang = p.get("language_ietf") or p.get("language") or ""
        lang2 = SPRACHE_2_ALT.get(lang, lang.split("-")[0])
        if p.get("codec_id") == "S_HDMV/PGS":
            anzahl = anzahl / 2   # PGS: jede Zeile hat ein „Einblenden“ und ein „Ausblenden“
        werte[lang2] = max(werte.get(lang2, 0), anzahl / max(minuten, 1))
    return werte


def tesseract_sprachen(cfg):
    """Installierte Tesseract-Sprachen (z. B. {"eng", "deu"}); None, wenn nicht feststellbar."""
    try:
        tess = finde_programm("tesseract", cfg.get("allgemein", "tesseract", fallback=""))
        r = subprocess.run([tess, "--list-langs"], capture_output=True, text=True, encoding="utf-8",
                           errors="ignore", timeout=20)
        vorhanden = {z.strip() for z in (r.stdout + r.stderr).splitlines()[1:] if z.strip()}
    except BaseException:
        return None
    return vorhanden | {p.stem for p in TESSDATA_ORDNER.glob("*.traineddata")}


def tesseract_sprache_laden(sprache3):
    """Lädt ein fehlendes Tesseract-Sprachpaket (z. B. „deu“) in den eigenen Programmordner (data/tessdata).
    Quelle: die offiziellen Sprachdaten von Tesseract auf GitHub. Gibt True zurück, wenn es geklappt hat."""
    ziel = TESSDATA_ORDNER / f"{sprache3}.traineddata"
    if ziel.exists():
        return True
    url = f"https://raw.githubusercontent.com/tesseract-ocr/tessdata/main/{sprache3}.traineddata"
    info(f"Tesseract language pack \"{sprache3}\" missing – downloading it (once, about 15 MB) ...")
    try:
        TESSDATA_ORDNER.mkdir(parents=True, exist_ok=True)
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=180)
        r.raise_for_status()
        if len(r.content) < 100_000:
            raise RuntimeError(f"Datei zu klein ({len(r.content)} Bytes)")
        tmp = ziel.with_suffix(".tmp")
        tmp.write_bytes(r.content)
        tmp.replace(ziel)
        info(f"  saved: {ziel}")
        return True
    except Exception as e:
        info(f"  download failed: {e}")
        return False


def sprache_waehlen(cfg, dateien):
    """Wird nur aufgerufen, wenn mit der eingestellten Sprache kaum eine Folge erkannt wurde: Gibt es eine andere
    Sprache mit viel mehr Untertiteln (z. B. weil die englische Spur nur Einblendungen hat)?
    Gibt (cfg, hinweis) zurück. Ist ein Wechsel sinnvoll und möglich, ist cfg eine Kopie mit anderer Sprache.
    hinweis: None (alles gut) · {"art": "sprache_gewechselt", "von", "nach", "dateien", "gesamt"}
             · {"art": "nur_einblendungen", "von", "dateien", "gesamt", "grund"} (keine andere Sprache möglich)"""
    von = cfg.get("allgemein", "sprache", fallback="en").strip() or "en"
    try:
        leser = MkvLeser(cfg)
    except BaseException as e:
        log(f"Language check skipped: {e}")
        return cfg, None
    lang_dateien = []
    for d in dateien:
        if len(lang_dateien) >= SPRACHE_STICHPROBE:
            break
        try:
            meta = leser.untersuchen(Path(d))
        except Exception as e:
            log(f"Language check: {Path(d).name}: {e}")
            continue
        minuten = MkvLeser.dauer_minuten(meta)
        if minuten < SPRACHE_MIN_MINUTEN:
            continue
        werte = _spuren_pro_sprache(meta, minuten, _untertitel_anzahlen(leser, d, meta))
        if werte is None:
            log(f"Language check: {Path(d).name}: no subtitle counts in the tracks – check not possible")
            return cfg, None
        log(f"Language check: {Path(d).name} ({minuten:.0f} min): "
            + ", ".join(f"{k} {v:.1f}/min" for k, v in sorted(werte.items())))
        lang_dateien.append(werte)
    if not lang_dateien:
        return cfg, None
    # Andere Sprache: Spur muss in (fast) allen Folgen viel größer sein (mind. 3×) und selbst vollständig
    eigen = statistics.mean(w.get(von, 0) for w in lang_dateien)
    installiert = tesseract_sprachen(cfg)
    reihenfolge = [x for x in ["de", "en"] + list(SPRACHE_3) if x != von]
    nach, grund, paket = None, "no other language has clearly more subtitles", None
    for kand in dict.fromkeys(reihenfolge):
        groesser = sum(1 for w in lang_dateien
                       if w.get(kand, 0) >= max(VIEL_GROESSER * w.get(von, 0), NUR_EINBLENDUNGEN_PRO_MIN))
        if groesser * 10 < len(lang_dateien) * 8:
            continue
        if installiert is not None and SPRACHE_3.get(kand, kand) not in installiert \
                and not tesseract_sprache_laden(SPRACHE_3.get(kand, kand)):
            paket = kand
            grund = (f"{SPRACHE_NAME.get(kand, kand)} would have far more subtitles, but the Tesseract language pack "
                     f"\"{SPRACHE_3.get(kand, kand)}\" is missing and could not be downloaded")
            continue
        nach = kand
        break
    basis = {"von": von, "gesamt": len(lang_dateien), "von_min": round(eigen, 1),
             "nur_einblendungen": eigen < NUR_EINBLENDUNGEN_PRO_MIN}
    if not nach:
        if eigen >= NUR_EINBLENDUNGEN_PRO_MIN:
            return cfg, None   # eigene Spur ist normal groß – kein Sprachproblem
        info(f"\n⚠ WARNING: The {SPRACHE_NAME.get(von, von)} subtitle track only contains captions "
             f"(on average {eigen:.1f} subtitles per minute) – recognition will be unreliable ({grund}).")
        return cfg, {"art": "nur_einblendungen", "paket_fehlt": paket, **basis}
    neu = cfg_mit_sprache(cfg, nach)
    andere = statistics.mean(w.get(nach, 0) for w in lang_dateien)
    info(f"\n⚠ WARNING: Hardly any episode was recognised with the {SPRACHE_NAME.get(von, von)} subtitle track "
         f"(on average {eigen:.1f} subtitles per minute). The {SPRACHE_NAME.get(nach, nach)} track has far more "
         f"({andere:.1f} per minute) – comparing again with {SPRACHE_NAME.get(nach, nach)}.")
    return neu, {"art": "sprache_gewechselt", "nach": nach, "nach_min": round(andere, 1), **basis}


def cfg_mit_sprache(cfg, sprache):
    """Kopie der Einstellungen mit anderer Untertitel-Sprache."""
    neu = configparser.ConfigParser(interpolation=None)
    neu.read_dict({abschnitt: dict(cfg.items(abschnitt, raw=True)) for abschnitt in cfg.sections()})
    neu.set("allgemein", "sprache", sprache)
    return neu


def erkennung_schwach(anzahl_gut, anzahl):
    """Wurde mit der eingestellten Sprache kaum etwas erkannt? (weniger als die Hälfte)"""
    return anzahl > 0 and anzahl_gut * 2 < anzahl


def srt_aktiv(cfg):
    return ist_ja(cfg.get("allgemein", "srt_speichern", fallback="ja")) if cfg else False


def srt_endung(cfg):
    return f".{cfg.get('allgemein', 'sprache', fallback='en').strip() or 'en'}.srt"


def srt_vorbereiten(cfg, ergebnisse, fortschritt=None, abbrechen=None, nur_vorhandene=False):
    """Für alle erkannten Folgen und Specials die Untertitel als .srt vorbereiten (Zwischenspeicher).
    Setzt e["srt"] (Pfad im Zwischenspeicher). Gibt die Anzahl der fertigen .srt zurück.
    nur_vorhandene: nur .srt übernehmen, die schon im Zwischenspeicher liegen (Datei wurde beim Scan ohnehin
    ganz gelesen) – kostet nichts. Sonst wird die Spur einmal ganz gelesen (langsam: ganze Datei übers Netz)."""
    if not srt_aktiv(cfg):
        return 0
    kandidaten = [e for e in ergebnisse if ergebnis_aktion(e) not in (None, "extras") or e.get("vorschlag")]
    if not kandidaten:
        return 0
    if nur_vorhandene:
        n = 0
        for e in kandidaten:
            sp = e.get("sprache") or cfg.get("allgemein", "sprache", fallback="en")
            try:
                srt = ocr_cache_pfade(e["datei"], sp, cfg.getfloat("allgemein", "schnell_minuten", fallback=3))[2]
            except OSError:
                continue
            if srt.exists():
                e["srt"] = str(srt)
                e["srt_endung"] = f".{sp}.srt"
                n += 1
        if n:
            info(f"{n} of {len(kandidaten)} files were read completely – their .srt is ready")
        return n
    leser = MkvLeser(cfg)
    info(f"Preparing subtitles as .srt: {len(kandidaten)} files ...")

    def arbeit(i):
        e = kandidaten[i]
        try:
            return leser.srt_holen(e["datei"], leser.untersuchen(e["datei"]))
        except Exception as ex:
            log(f"  .srt for {e['datei'].name} failed: {ex}")
            return None

    erg = parallel_ausfuehren(
        list(range(len(kandidaten))), arbeit, anzahl_parallel(cfg), abbrechen=abbrechen,
        fertig=(lambda nr, i: fortschritt(nr, len(kandidaten), kandidaten[i]["datei"].name)) if fortschritt else None)
    n = 0
    for i, e in enumerate(kandidaten):
        if erg.get(i):
            e["srt"] = str(erg[i])
            e["srt_endung"] = srt_endung(cfg)   # Sprache kann für diesen Durchgang umgestellt sein
            n += 1
    info(f"  {n} of {len(kandidaten)} .srt done")
    return n


def srt_neben_folgen(cfg, dateien, fortschritt=None, abbrechen=None, sprache=None):
    """Auf Knopfdruck: für jede Datei die ganze Untertitelspur lesen und als "Name.<sprache>.srt" daneben
    legen. Dateien, neben denen schon eine .srt liegt, werden übersprungen. Beim späteren Umbenennen wandert
    die .srt mit. Gibt (neu, schon_da, fehlgeschlagen) zurück."""
    dateien = [Path(d) for d in dateien]
    if sprache and sprache != cfg.get("allgemein", "sprache", fallback="en"):
        cfg = cfg_mit_sprache(cfg, sprache)   # beim Scan wurde auf eine andere Spur gewechselt
    endung = srt_endung(cfg)
    offen, schon = [], 0
    for d in dateien:
        if any(b.suffix.lower() == ".srt" for b in begleitdateien(d)):
            schon += 1
        else:
            offen.append(d)
    if not offen:
        return 0, schon, 0
    leser = MkvLeser(cfg)
    leser.srt_aktiv = True      # Zeiten mitlesen, auch wenn "srt_speichern" aus ist
    info(f"Creating .srt files: {len(offen)} files ({schon} already have one) ...")

    def arbeit(i):
        d = offen[i]
        try:
            quelle = leser.srt_holen(d, leser.untersuchen(d))
            if not quelle:
                info(f"  {d.name}: no .srt possible")
                return False
            ziel = d.with_name(d.stem + endung)
            if not ziel.exists():
                shutil.copyfile(quelle, ziel)
                info(f"  + {ziel.name}")
            return True
        except Exception as ex:
            info(f"  {d.name}: .srt failed ({ex})")
            return False

    erg = parallel_ausfuehren(
        list(range(len(offen))), arbeit, anzahl_parallel(cfg), abbrechen=abbrechen,
        fertig=(lambda nr, i: fortschritt(nr, len(offen), offen[i].name)) if fortschritt else None)
    neu = sum(1 for v in erg.values() if v)
    info(f"  {neu} of {len(offen)} .srt created")
    return neu, schon, len(offen) - neu


# --------------------------------------------------------------------------- #
#  TheDiscDB: welcher Titel auf welcher Disc ist welche Folge (zusätzliche Kontrolle)
# --------------------------------------------------------------------------- #
# Die Daten liegen frei (MIT-Lizenz) auf GitHub: github.com/TheDiscDb/data – eine JSON-Datei pro Disc mit
# Länge und Größe jedes Titels und der Folge dahinter. Kein Konto, kein Schlüssel. Ordnerlisten kommen über
# die GitHub-API (ohne Anmeldung 60 Abfragen pro Stunde – RipNamer braucht 2 pro Serie), die Dateien selbst
# über raw.githubusercontent.com. Alles wird zwischengespeichert.

DISCDB_API = "https://api.github.com/repos/TheDiscDb/data/git/trees/main:"
DISCDB_RAW = "https://raw.githubusercontent.com/TheDiscDb/data/main/"
DISCDB_ORDNER = CACHE_ORDNER / "discdb"
DISCDB_TAGE = 14            # so lange gelten die gespeicherten Daten einer Serie
DISCDB_TOLERANZ_SEK = 2     # Länge darf so viele Sekunden abweichen
# Die Größe hilft nur bei gleich langen Titeln: wer beim Rippen Tonspuren weglässt, hat kleinere Dateien.


def discdb_aktiv(cfg):
    return ist_ja(cfg.get("allgemein", "discdb", fallback="ja")) if cfg else False


def _discdb_get(url, json_antwort=True):
    from urllib.parse import quote
    teile = url.split("://", 1)
    url = teile[0] + "://" + quote(teile[1], safe="/:?=&")
    r = requests.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}, timeout=30)
    if r.status_code == 403 and "rate limit" in r.text.lower():
        raise RuntimeError("GitHub-Limit erreicht (60 Abfragen pro Stunde) – später noch einmal")
    r.raise_for_status()
    return r.json() if json_antwort else r.text


def _normal_name(text):
    text = re.sub(r"\(\d{4}\)\s*$", "", text or "").lower().replace("&", "and")
    text = re.sub(r"[^a-z0-9]+", "", text)
    return text[3:] if text.startswith("the") else text


def _discdb_dauer(text):
    try:
        teile = [int(x) for x in str(text).split(":")]
    except ValueError:
        return 0
    sek = 0
    for t in teile:
        sek = sek * 60 + t
    return sek


def _discdb_serienordner(serienname, tmdb_id):
    """Ordnername der Serie im Daten-Repo (z. B. "Game of Thrones (2011)") oder None."""
    liste_pfad = DISCDB_ORDNER / "serien.json"
    liste = _json_lesen(liste_pfad, {})
    if not liste.get("namen") or time.time() - liste.get("zeit", 0) > 7 * 86400:
        baum = _discdb_get(DISCDB_API + "data/series")
        liste = {"zeit": time.time(), "namen": [t["path"] for t in baum.get("tree", []) if t.get("type") == "tree"]}
        DISCDB_ORDNER.mkdir(parents=True, exist_ok=True)
        _json_schreiben(liste_pfad, liste)
    ziel = _normal_name(serienname)
    if not ziel:
        return None
    gleich = [n for n in liste["namen"] if _normal_name(n) == ziel]
    aehnlich = [n for n in liste["namen"] if n not in gleich and ziel in _normal_name(n)]
    jahr = str(JAHRE.get(serienname) or "")
    kandidaten = sorted(gleich, key=lambda n: jahr not in n) + aehnlich[:3]
    for name in kandidaten[:5]:
        try:
            meta = _discdb_get(f"{DISCDB_RAW}data/series/{name}/metadata.json")
        except Exception as e:
            log(f"  TheDiscDB: {name}/metadata.json: {e}")
            continue
        if str((meta.get("ExternalIds") or {}).get("Tmdb") or "") == str(tmdb_id):
            return name
    return None


def _discdb_disc_lesen(pfad):
    """Eine discNN.json -> {name, format, titel: [{dauer, groesse, art, staffel, ep, name}]}"""
    d = _discdb_get(DISCDB_RAW + pfad)
    titel = []
    for t in d.get("Titles") or []:
        item = t.get("Item") or {}
        try:
            st = int(item.get("Season")) if item.get("Season") not in (None, "") else None
            ep = int(item.get("Episode")) if item.get("Episode") not in (None, "") else None
        except ValueError:
            st = ep = None
        titel.append({"dauer": _discdb_dauer(t.get("Duration")), "groesse": int(t.get("Size") or 0),
                      "art": item.get("Type") or "", "staffel": st, "ep": ep, "name": item.get("Title") or "",
                      "quelle": t.get("SourceFile") or ""})
    return {"name": d.get("Name") or Path(pfad).stem, "format": d.get("Format") or "", "titel": titel}


def discdb_serie(tmdb_id, serienname, neu_laden=False):
    """Alle Ausgaben (Releases) einer Serie aus TheDiscDB – zwischengespeichert. None, wenn es keine gibt."""
    pfad = DISCDB_ORDNER / f"{tmdb_id}.json"
    daten = _json_lesen(pfad, None)
    if daten and not neu_laden and time.time() - daten.get("zeit", 0) < DISCDB_TAGE * 86400:
        return daten if daten.get("ordner") else None
    ordner = _discdb_serienordner(serienname, tmdb_id)
    daten = {"zeit": time.time(), "ordner": ordner, "releases": []}
    if ordner:
        baum = _discdb_get(DISCDB_API + f"data/series/{ordner}?recursive=1")
        dateien = [t["path"] for t in baum.get("tree", []) if t.get("type") == "blob"]
        releases = sorted({p.split("/")[0] for p in dateien if "/" in p})
        auftraege = []
        for rel in releases:
            for p in sorted(p for p in dateien if p.startswith(rel + "/")):
                if re.match(r"disc\d+\.json$", p.split("/")[-1]):
                    auftraege.append((rel, f"data/series/{ordner}/{p}"))
                elif re.match(r"disc\d+\.ref$", p.split("/")[-1]):
                    auftraege.append((rel, "ref:" + f"data/series/{ordner}/{p}"))

        def laden(auftrag):
            rel, p = auftrag
            try:
                if p.startswith("ref:"):   # Verweis auf eine Disc einer anderen Ausgabe
                    ref = _discdb_get(DISCDB_RAW + p[4:])
                    p = f"data/{ref['releasePath']}/{ref['disc']}.json"
                return _discdb_disc_lesen(p)
            except Exception as e:
                log(f"  TheDiscDB: {p}: {e}")
                return None

        discs = parallel_ausfuehren(auftraege, laden, 6)
        for rel in releases:
            info_rel = {}
            try:
                info_rel = _discdb_get(f"{DISCDB_RAW}data/series/{ordner}/{rel}/release.json")
            except Exception:
                pass
            daten["releases"].append({
                "slug": rel, "titel": info_rel.get("Title") or rel, "jahr": info_rel.get("Year"),
                "discs": [discs[a] for a in auftraege if a[0] == rel and discs.get(a)]})
    DISCDB_ORDNER.mkdir(parents=True, exist_ok=True)
    _json_schreiben(pfad, daten)
    return daten if ordner else None


def discdb_zuordnen(dateien, releases):
    """dateien: [(schluessel, dauer_sek, groesse_bytes)]. Sucht die Ausgabe, deren Titel am besten zu den
    Dateien passen (Länge auf wenige Sekunden genau, Größe ungefähr). Gibt (release, {schluessel: titel}) zurück
    oder (None, {})."""
    beste, beste_zuordnung, beste_wert = None, {}, 0
    lange = [d for d in dateien if d[1] >= 300]
    for rel in releases:
        alle = [(disc, t) for disc in rel["discs"] for t in disc["titel"] if t["dauer"]]
        paare = []
        for schluessel, dauer, groesse in dateien:
            for nr, (disc, t) in enumerate(alle):
                abw = abs(t["dauer"] - dauer)
                if abw > DISCDB_TOLERANZ_SEK:
                    continue
                g_abw = abs(t["groesse"] - groesse) / max(t["groesse"], 1) if t["groesse"] and groesse else 0
                paare.append((abw + min(g_abw, 1), schluessel, nr, dauer))
        moeglich = {}   # alle Folgen, die von der Länge her passen würden (bei fast gleich langen Folgen mehrere)
        for _, schluessel, nr, _ in paare:
            t = alle[nr][1]
            if t["art"] == "Episode" and t["ep"] is not None:
                moeglich.setdefault(schluessel, set()).add((t["staffel"], t["ep"]))
        zuordnung, belegt = {}, set()
        for _, schluessel, nr, _ in sorted(paare):
            if schluessel in zuordnung or nr in belegt:
                continue
            disc, t = alle[nr]
            zuordnung[schluessel] = {**t, "disc": disc["name"], "format": disc["format"],
                                     "moeglich": moeglich.get(schluessel, set())}
            belegt.add(nr)
        wert = sum(1 for s, d, _ in lange if s in zuordnung)
        if wert > beste_wert:
            beste, beste_zuordnung, beste_wert = rel, zuordnung, wert
    # mindestens 2 lange Dateien und die Hälfte aller langen Dateien müssen passen
    if not beste or beste_wert < 2 or beste_wert < len(lange) / 2:
        return None, {}
    return beste, beste_zuordnung


def discdb_abgleichen(cfg, tmdb_id, serienname, staffel, ergebnisse, bericht=None):
    """Vergleicht das Ergebnis mit TheDiscDB. Setzt je Datei e["discdb"] = {art, staffel, ep, name, disc, urteil}
    mit urteil "gleich", "anders" (andere Folge – Datei wird auf „unsicher“ gesetzt), "hinweis" (Vorschlag für
    eine nicht erkannte Datei) oder "info". Bei "anders" bleibt die Datei liegen, bis du eine Folge auswählst. bericht bekommt eine Zusammenfassung für die Oberfläche."""
    bericht = bericht if bericht is not None else {}
    if not discdb_aktiv(cfg):
        return bericht
    try:
        daten = discdb_serie(tmdb_id, serienname)
    except Exception as e:
        log(f"TheDiscDB not reachable: {traceback.format_exc()}")
        bericht.update(status="fehler", fehler=str(e))
        info(f"TheDiscDB: not reachable ({e})")
        return bericht
    if not daten or not daten.get("releases"):
        bericht.update(status="serie_fehlt")
        info("TheDiscDB: series not in the database")
        return bericht
    dateien = []
    for i, e in enumerate(ergebnisse):
        try:
            groesse = e["datei"].stat().st_size
        except OSError:
            groesse = 0
        dateien.append((i, e.get("dauer", 0) * 60, groesse))
    rel, zuordnung = discdb_zuordnen(dateien, daten["releases"])
    if not rel:
        bericht.update(status="disc_fehlt", ausgaben=len(daten["releases"]))
        info(f"TheDiscDB: none of the {len(daten['releases'])} releases matches the files")
        return bericht
    vergeben = {f for e in ergebnisse if e.get("ep") for f in (e.get("doppel") or [e["ep"]])}
    gleich = anders = hinweise = 0
    for i, e in enumerate(ergebnisse):
        t = zuordnung.get(i)
        if not t:
            continue
        db = {k: t[k] for k in ("art", "staffel", "ep", "name", "disc")}
        folgen = e.get("doppel") or ([e["ep"]] if e.get("ep") else [])
        ist_folge = t["art"] == "Episode" and t["ep"] is not None and t["staffel"] == staffel
        if folgen and ist_folge:
            if t["ep"] in folgen or any((staffel, f) in t["moeglich"] for f in folgen):
                db["urteil"] = "gleich"
                gleich += 1
            else:
                db["urteil"] = "anders"
                anders += 1
                # wie eine unsichere Zuordnung: Vorschlag bleibt sichtbar, die Datei wird aber nicht angefasst
                e["status"], e["vorschlag"], e["ep"], e["doppel"] = "??", folgen[0], None, None
                e["hinweis"] = (e.get("hinweis") or "") + f" TheDiscDB: laut Disc ist das E{t['ep']:02d}"
                info(f"      {e['datei'].name}: TheDiscDB says E{t['ep']:02d}, recognised was "
                     f"{'+'.join(f'E{f:02d}' for f in folgen)} – please check")
        elif not folgen and ist_folge and t["ep"] not in vergeben:
            db["urteil"] = "hinweis"
            hinweise += 1
            info(f"      {e['datei'].name}: TheDiscDB suggests E{t['ep']:02d}")
        else:
            db["urteil"] = "info"
        e["discdb"] = db
    bericht.update(status="ok", ausgabe=rel["titel"], jahr=rel.get("jahr"), treffer=len(zuordnung),
                   dateien=len(ergebnisse), gleich=gleich, anders=anders, hinweise=hinweise)
    info(f"TheDiscDB: release \"{rel['titel']}\" – {len(zuordnung)} files found, {gleich} confirmed, "
         f"{anders} different, {hinweise} suggestions")
    return bericht


def specials_abgleichen(cfg, tmdb, tmdb_id, serienname, ergebnisse, fortschritt=None, bericht=None):
    """Vergleicht die Extras eines Scans mit den Specials (Staffel 0) bei TMDB. Treffer bekommen
    e["special"] = {nr, titel, score}. Nur Extras mit Untertiteln, die nicht 'Alle abspielen' sind.
    Gibt {nr: titel} aller Specials der Serie zurück (für die Dateinamen).
    bericht (dict) wird für die Anzeige gefüllt: wie viele Extras Untertitel haben, was verglichen wurde,
    grund = warum nichts verglichen wurde (aus, keine_extras, keine_untertitel, keine_specials,
    keine_passenden, keine_vergleiche) oder None."""
    b = bericht if bericht is not None else {}
    extras = [e for e in ergebnisse if ist_extra_vorschlag(e)]
    b.update(extras=len(extras), alle_abspielen=0, mit_ut=0, andere_sprache=0, ohne_ut=0, zu_kurz=0,
             tmdb_specials=0, passend=0, referenzen=0, verglichen=0, treffer=0, grund=None,
             sprache=cfg.get("allgemein", "sprache", fallback="en"))
    if cfg.get("allgemein", "specials_suchen", fallback="ja").strip().lower() not in ("ja", "yes", "1", "true"):
        b["grund"] = "aus"
        return {}
    if not extras:
        b["grund"] = "keine_extras"
        return {}

    # 1. Welche Extras haben überhaupt eine Untertitelspur (in der eingestellten Sprache)?
    leser = MkvLeser(cfg)
    metas = {}
    kandidaten = []
    for e in extras:
        if "Alle abspielen" in e["hinweis"]:
            b["alle_abspielen"] += 1
            continue
        try:
            meta = metas[id(e)] = leser.untersuchen(e["datei"])
        except Exception as ex:
            log(f"Specials: {e['datei'].name}: {ex}")
            b["ohne_ut"] += 1
            continue
        if leser.waehle_spur(meta) is not None:
            b["mit_ut"] += 1
            if e.get("dauer", 0) >= 1.5:
                kandidaten.append(e)
            else:
                b["zu_kurz"] += 1
        elif any(t.get("type") == "subtitles" for t in meta.get("tracks", [])):
            b["andere_sprache"] += 1
        else:
            b["ohne_ut"] += 1
    info(f"\nExtras: {len(extras)} – {b['mit_ut']} with subtitles ({b['sprache']}), "
         f"{b['andere_sprache']} other language only, {b['ohne_ut']} without, {b['alle_abspielen']} 'Play all'")
    if not kandidaten:
        b["grund"] = "keine_untertitel"
        return {}

    # 2. Specials bei TMDB
    try:
        d = tmdb._get(f"/tv/{tmdb_id}/season/0")
    except Exception as ex:
        log(f"Specials: no season 0 on TMDB ({ex})")
        d = {}
    alle = {e["episode_number"]: e.get("name") or f"Special {e['episode_number']}" for e in d.get("episodes", [])}
    b["tmdb_specials"] = len(alle)
    if not alle:
        b["grund"] = "keine_specials"
        info("Specials: TMDB has no specials for this series")
        return {}
    # nur Specials mit passender Länge (spart Untertitel-Downloads), höchstens 30
    laengen = [e["dauer"] for e in kandidaten]
    passend = {}
    for e in d.get("episodes", []):
        rt = e.get("runtime")
        if not rt or any(0.6 * rt <= l <= 1.5 * rt + 2 for l in laengen):
            passend[e["episode_number"]] = alle[e["episode_number"]]
    passend = dict(sorted(passend.items())[:30])
    b["passend"] = len(passend)
    if not passend:
        b["grund"] = "keine_passenden"
        info("Specials: no special has a matching length")
        return alle

    # 3. Vergleichs-Untertitel der Specials laden und vergleichen
    info(f"Specials: comparing {len(kandidaten)} extras with {len(passend)} specials from TMDB ...")
    referenzen, _ = untertitel_besorgen(cfg, tmdb, tmdb_id, serienname, 0, passend)
    b["referenzen"] = len(referenzen)
    if not referenzen:
        b["grund"] = "keine_vergleiche"
        info("Specials: no reference subtitles found")
        return alle
    abgleich = Abgleich(referenzen)
    min_abstand = cfg.getfloat("allgemein", "min_abstand", fallback=0.05)
    grenze = cfg.getfloat("allgemein", "schnell_min_score", fallback=0.50)   # strenger als bei Folgen

    def lesen(e):
        try:
            text, _ = leser.text_lesen(e["datei"], metas[id(e)], None)
            return abgleich.bewerte(text)
        except Exception as ex:
            log(f"Specials: {e['datei'].name}: {ex}")
            return None

    werte = parallel_ausfuehren(list(range(len(kandidaten))), lambda i: lesen(kandidaten[i]), anzahl_parallel(cfg),
                                fertig=(lambda nr, i: fortschritt(nr, len(kandidaten), kandidaten[i]["datei"].name))
                                if fortschritt else None)
    scores = {i: w for i, w in werte.items() if w}
    b["verglichen"] = len(scores)
    treffer = 0
    for i, ep in zuordnen(scores).items():
        sc = scores[i]
        zweit = max([v for x, v in sc.items() if x != ep] or [0])
        if sc[ep] >= grenze and sc[ep] - zweit >= min_abstand:
            kandidaten[i]["special"] = {"nr": ep, "titel": alle.get(ep, f"Special {ep}"), "score": sc[ep]}
            treffer += 1
            info(f"  {kandidaten[i]['datei'].name} = Special S00E{ep:02d} {alle.get(ep, '')} ({sc[ep]:.0%})")
    b["treffer"] = treffer
    info(f"Specials: {treffer} of {len(kandidaten)} extras recognised")
    return alle


# --------------------------------------------------------------------------- #
#  Prüfen: schon sortierte Serien kontrollieren (meldet nur, was nicht passt)
# --------------------------------------------------------------------------- #

# Unterordner, die Jellyfin/Plex als Extras ansehen – werden beim Prüfen übersprungen
AUSSORTIERT_ORDNER = "_aussortiert"   # doppelte Dateien landen hier (mit .ignore, damit Jellyfin sie nicht zeigt)
EXTRA_ORDNER_NAMEN = {AUSSORTIERT_ORDNER, "extras", "behind the scenes", "deleted scenes", "featurettes", "interviews", "scenes",
                      "shorts", "trailers", "other", "clips", "samples", "backdrops", "theme-music"}
# Reihenfolge der Prüf-Ergebnisse (wichtigstes zuerst)
PRUEF_RANG = {"falsch": 0, "doppelt": 1, "unsicher": 2, "unbekannt": 3, "nicht_pruefbar": 4, "fehler": 5,
              "zaehlung": 8, "ok": 9}
AUSNAHMEN_DATEI = DATEN_ORDNER / "check_exceptions.json"   # mit „Passt so“ bestätigte Dateien


def _ausnahmen_schluessel(ordner):
    return os.path.normcase(os.path.abspath(str(ordner)))


def _ausnahmen_alle():
    try:
        return json.loads(AUSNAHMEN_DATEI.read_text(encoding="utf-8"))
    except Exception:
        return {}


def ausnahmen_lesen(ordner):
    """{relativer Pfad: Dateigröße} der bestätigten Dateien dieses Serienordners."""
    return _ausnahmen_alle().get(_ausnahmen_schluessel(ordner), {})


def ausnahme_gilt(ausnahmen, rel, datei):
    try:
        return rel in ausnahmen and ausnahmen[rel] == Path(datei).stat().st_size
    except OSError:
        return False


def ausnahme_setzen(ordner, rel, datei, an=True):
    """„Passt so“: diese Datei künftig nicht mehr melden (gilt nur, solange die Datei gleich groß bleibt)."""
    alle = _ausnahmen_alle()
    eintraege = alle.setdefault(_ausnahmen_schluessel(ordner), {})
    if an:
        eintraege[rel] = Path(datei).stat().st_size
    else:
        eintraege.pop(rel, None)
    if not eintraege:
        alle.pop(_ausnahmen_schluessel(ordner), None)
    DATEN_ORDNER.mkdir(parents=True, exist_ok=True)
    AUSNAHMEN_DATEI.write_text(json.dumps(alle, ensure_ascii=False, indent=1), encoding="utf-8")


def serie_dateien(ordner, tiefe=3):
    """Alle MKVs eines Serienordners (Season 1/, Season 2/ … auch mit Unterordnern), nach Staffel gruppiert.
    Staffel und Folge kommen aus dem Dateinamen (S01E02). Extras-Ordner werden übersprungen.
    Gibt ({staffel: [(datei, [folgen])]}, [dateien_ohne_folgennummer]) zurück."""
    ordner = Path(ordner)
    staffeln, ohne = {}, []
    for wurzel, unterordner, dateien in os.walk(ordner):
        rel = Path(wurzel).relative_to(ordner)
        if len(rel.parts) >= tiefe:
            unterordner[:] = []
        unterordner[:] = [u for u in unterordner
                          if u.lower() not in EXTRA_ORDNER_NAMEN and not u.startswith(".")]
        for name in dateien:
            if not name.lower().endswith(".mkv") or name.startswith((TMP_PREFIX, "__umbenennen_")):
                continue
            d = Path(wurzel) / name
            f = folgen_aus_dateiname(name)
            if f:
                staffeln.setdefault(f[0], []).append((d, f[1]))
            else:
                ohne.append(d)
    for s in staffeln:
        staffeln[s].sort(key=lambda x: (x[1][0], natuerlich(relativ(ordner, x[0]))))
    ohne.sort(key=lambda d: natuerlich(relativ(ordner, d)))
    return staffeln, ohne


def _vergleichstext(text):
    return re.sub(r"[^a-z0-9äöüß]+", "", text.lower())


def titel_passt(dateiname, titel):
    """Steht der TMDB-Titel (bzw. bei Doppelfolgen alle Titel) im Dateinamen? Satzzeichen egal."""
    f = folgen_aus_dateiname(dateiname)
    rest = _vergleichstext(f[2] if f else dateiname)
    return bool(rest) and all(_vergleichstext(t) in rest for t in titel)


def serie_pruefen(cfg, tmdb, tmdb_id, serienname, ordner, staffeln=None, fortschritt=None, abbrechen=None,
                  sprache_versuch=True):
    """Prüft eine schon sortierte Serie: Passt der Inhalt jeder Datei (Untertitel) zur Folge im Dateinamen?
    staffeln: Liste der zu prüfenden Staffeln (None = alle gefundenen).
    Gibt einen Bericht zurück: {serie, staffeln: [{staffel, folgen, referenzen, fehler, fehlend, titel,
    dateien: [{datei, staffel, name_folgen, status, ist, score_name, score_ist, abstand, top, …}]}],
    ohne_nummer: [dateien], abgebrochen}
    status: ok · falsch (ist eine andere Folge) · unsicher · doppelt · unbekannt (Folge gibt es bei TMDB nicht)
            · nicht_pruefbar (keine Untertitel / kein Vergleich) · fehler"""
    min_score = cfg.getfloat("allgemein", "min_score", fallback=0.15)
    min_abstand = cfg.getfloat("allgemein", "min_abstand", fallback=0.05)
    schnell_score = cfg.getfloat("allgemein", "schnell_min_score", fallback=0.50)
    schnell_abstand = cfg.getfloat("allgemein", "schnell_min_abstand", fallback=0.25)
    abbrechen = abbrechen or (lambda: False)
    jahr_holen(tmdb, tmdb_id, serienname)
    ordner = Path(ordner)

    gruppen, ohne = serie_dateien(ordner)
    auswahl = [s for s in sorted(gruppen, key=lambda s: (s == 0, s)) if staffeln is None or s in set(staffeln)]
    gesamt, erledigt = sum(len(gruppen[s]) for s in auswahl), 0
    bericht = {"serie": serienname, "staffeln": [], "ohne_nummer": ohne, "abgebrochen": False}
    info(f"Checking {serienname}: {len(auswahl)} seasons, {gesamt} files"
         + (f" ({len(ohne)} files without episode number in the name)" if ohne else ""))
    if not auswahl:
        return bericht
    leser = MkvLeser(cfg)
    heute = time.strftime("%Y-%m-%d")
    ausnahmen = ausnahmen_lesen(ordner)

    for s in auswahl:
        if abbrechen():
            bericht["abgebrochen"] = True
            break
        st = {"staffel": s, "folgen": 0, "referenzen": 0, "fehler": None, "fehlend": [], "titel": {},
              "dateien": []}
        bericht["staffeln"].append(st)
        info(f"\n=== Season {s}: {len(gruppen[s])} files ===")
        log(f"=== Check season {s}")
        try:
            episoden = tmdb.staffel(tmdb_id, s)
        except Exception as e:
            nicht_da = isinstance(e, requests.HTTPError) and e.response is not None and e.response.status_code == 404
            st["fehler"] = (f"Staffel {s} gibt es bei TMDB nicht" if nicht_da else f"TMDB-Fehler: {e}")
            info(f"  {st['fehler']}")
            for d, folgen in gruppen[s]:
                st["dateien"].append(_pruef_eintrag(d, s, folgen, status="unbekannt" if nicht_da else "fehler",
                                                    hinweis=st["fehler"]))
            erledigt += len(gruppen[s])
            continue
        laufzeit = getattr(tmdb, "laufzeit", None)
        laufzeiten = getattr(tmdb, "laufzeiten", {}) or {}
        st["laufzeiten"] = laufzeiten
        ausstrahlung = getattr(tmdb, "ausstrahlung", {}) or {}
        st.update(folgen=len(episoden), titel=episoden)
        # Folgennummern aus den Dateinamen, die TMDB nicht kennt (z. B. Scrubs S08E19: TMDB führt „My Finale“
        # als eine Folge E18, IMDb/TVDB als E18 + E19) – dafür trotzdem Vergleichs-Untertitel suchen
        letzte = max(episoden, default=0)
        extra = sorted({f for _, fl in gruppen[s] for f in fl if f not in episoden and 0 < f <= letzte + 3})
        such_folgen = {**episoden, **{f: f"Episode {f}" for f in extra}}
        referenzen, _ = untertitel_besorgen(cfg, tmdb, tmdb_id, serienname, s, such_folgen)
        st["referenzen"] = sum(1 for f in referenzen if f in episoden)
        st["extra_referenzen"] = sorted(f for f in referenzen if f not in episoden)
        abgleich = Abgleich(referenzen) if referenzen else None

        def ist_eindeutig(text):
            sc = abgleich.bewerte(text)
            werte = sorted(sc.values(), reverse=True) + [0, 0]
            ok = werte[0] >= schnell_score and werte[0] - werte[1] >= schnell_abstand
            return ok, f"({werte[0]:.0%}, Abstand {werte[0] - werte[1]:.0%})"

        eintraege = []
        for d, folgen in gruppen[s]:
            e = _pruef_eintrag(d, s, folgen)
            e["nicht_bei_tmdb"] = [f for f in folgen if f not in episoden]
            if not e["nicht_bei_tmdb"]:
                e["titel_abweichung"] = not titel_passt(d.name[:-len(d.suffix)], [episoden[f] for f in folgen])
            eintraege.append(e)

        def lesen(i):
            """Liest eine Datei (läuft parallel). Ergebnis: Text oder None; Fehler landen im Eintrag."""
            e = eintraege[i]
            d, folgen = e["datei"], e["name_folgen"]
            info(f"  reading {relativ(ordner, d)} ...")
            log(f"--- {relativ(ordner, d)}  (name: {', '.join(f'E{f:02d}' for f in folgen)})")
            t0 = time.time()
            e["sprache"] = leser.sprache
            try:
                meta = leser.untersuchen(d)
                e["dauer"] = leser.dauer_minuten(meta)
                if laufzeit and e["dauer"]:
                    if e["dauer"] > 1.7 * laufzeit * len(folgen):
                        e["laenge"] = "lang"
                    elif e["dauer"] < 0.4 * laufzeit:
                        e["laenge"] = "kurz"
                if not abgleich:
                    e.update(status="nicht_pruefbar", ohne_vergleich=True)
                    return None
                text, e["quelle"] = leser.text_lesen(d, meta, ist_eindeutig)
                return text
            except Exception as ex:
                if "gar keine Untertitel" in str(ex) or "keine lesbare Untertitelspur" in str(ex):
                    e.update(status="nicht_pruefbar", keine_untertitel=True, hinweis=str(ex))
                else:
                    e.update(status="fehler", hinweis=str(ex))
                    log(traceback.format_exc())
                info(f"      {d.name}: {ex}")
                return None
            finally:
                e["zeit"] = round(time.time() - t0, 2)

        vorher = erledigt
        gelesen = parallel_ausfuehren(
            list(range(len(eintraege))), lesen, anzahl_parallel(cfg), abbrechen=abbrechen,
            fertig=(lambda nr, i: fortschritt(vorher + nr, gesamt, relativ(ordner, eintraege[i]["datei"])))
            if fortschritt else None)
        erledigt += len(eintraege)
        if len(gelesen) < len(eintraege):
            bericht["abgebrochen"] = True

        for i, e in enumerate(eintraege):
            if i not in gelesen:
                continue   # abgebrochen, bevor die Datei dran war
            st["dateien"].append(e)
            text, folgen = gelesen[i], e["name_folgen"]
            if text is None:
                continue
            sc = abgleich.bewerte(text)
            top = sorted(sc.items(), key=lambda x: -x[1])
            best, best_wert = top[0]
            zweit_wert = top[1][1] if len(top) > 1 else 0
            name_wert = max(sc.get(f, 0) for f in folgen)
            andere = max([v for ep, v in sc.items() if ep not in folgen] or [0])
            e.update(top=top[:3], ist=best, score_ist=best_wert, score_name=name_wert)
            log("  Top 3: " + ", ".join(f"E{ep:02d}={v:.1%}" for ep, v in top[:3]))
            # Inhalt passt eindeutig zu einer anderen Folge (Abstand zur zweitbesten – das ist mindestens
            # die Folge aus dem Namen)
            klar_andere = best not in folgen and best_wert >= min_score and best_wert - zweit_wert >= min_abstand
            if len(e["nicht_bei_tmdb"]) == len(folgen):
                # Folge gibt es bei TMDB nicht. Häufigster Grund: TMDB zählt anders (Doppelfolge als eine Folge)
                if best in folgen and name_wert >= min_score and name_wert - andere >= min_abstand:
                    e.update(status="zaehlung", zaehlung="bestaetigt", abstand=name_wert - andere)
                elif best in episoden and best == min(folgen) - 1:
                    e.update(status="zaehlung", zaehlung="nachbar")   # gehört bei TMDB zur Folge davor
                else:
                    e["status"] = "falsch" if klar_andere else "unbekannt"
            elif not any(f in referenzen for f in folgen):
                e["ohne_vergleich"] = True     # für die Folge im Namen gibt es keinen Vergleichs-Untertitel
                e["status"] = "falsch" if klar_andere else "nicht_pruefbar"
            elif best in folgen:
                ok = name_wert >= min_score and name_wert - andere >= min_abstand
                e.update(status="ok" if ok else "unsicher", abstand=name_wert - andere)
            else:
                e["status"] = "falsch" if klar_andere else "unsicher"
            # doppelt lange Datei mit Folge N im Namen, Inhalt N und N+1 -> passt (Doppelfolge)
            if (e["status"] in ("unsicher", "falsch") and e["laenge"] == "lang" and len(folgen) == 1 and len(top) > 1
                    and {top[0][0], top[1][0]} == {folgen[0], folgen[0] + 1} and top[1][1] >= min_score):
                e.update(status="ok", abstand=name_wert - max([v for ep, v in sc.items() if ep not in
                                                                (folgen[0], folgen[0] + 1)] or [0]))
            if e["status"] == "falsch":
                e["abstand"] = best_wert - zweit_wert
            # deutlich kürzer als die Folge laut TMDB? Dann evtl. ein Teil einer langen Folge (TMDB zählt z. B. ein
            # Doppel-Finale als eine Folge, die Disc hat zwei Titel). Lage im Vergleichs-Untertitel merken.
            r = laufzeiten.get(best)
            if r and e["dauer"] and e["dauer"] < 0.7 * r and best in referenzen and best_wert >= min_score:
                e["teil_lage"] = teil_lage(text, referenzen[best])
            info(f"      {e['datei'].name}: {e['status']}: name E{folgen[0]:02d} ({name_wert:.0%}), "
                 f"content most likely E{best:02d} ({best_wert:.0%})")

        _staffel_auswerten(ordner, serienname, st, episoden, ausstrahlung, heute, ausnahmen)

    # Staffeln, in denen kaum etwas erkannt wurde: hat eine andere Sprache viel mehr Untertitel (z. B. weil die
    # englische Spur nur Einblendungen hat)? Dann diese Staffel noch einmal damit prüfen; das bessere Ergebnis zählt
    gut = lambda st_: sum(1 for e in st_["dateien"] if e["status"] in ("ok", "zaehlung", "falsch")
                          and e["dauer"] >= SPRACHE_MIN_MINUTEN)
    for nr, st in enumerate(bericht["staffeln"]):
        lang = [e for e in st["dateien"] if e["dauer"] >= SPRACHE_MIN_MINUTEN]
        if not sprache_versuch or st["fehler"] or abbrechen() or not erkennung_schwach(gut(st), len(lang)):
            continue
        cfg2, hinweis = sprache_waehlen(cfg, [e["datei"] for e in lang])
        if cfg2 is not cfg:
            info(f"\n=== Season {st['staffel']}: second try with {hinweis['nach']} ===")
            b2 = serie_pruefen(cfg2, tmdb, tmdb_id, serienname, ordner, staffeln=[st["staffel"]],
                               abbrechen=abbrechen, sprache_versuch=False)
            st2 = (b2["staffeln"] or [None])[0]
            if st2 and not b2["abgebrochen"] and gut(st2) > gut(st):
                bericht["staffeln"][nr] = st = st2
            else:
                info(f"⚠ Not better with {hinweis['nach']} either – keeping {hinweis['von']}.")
                hinweis = {**hinweis, "art": "nicht_besser"}
        st["sprache"] = hinweis

    if fortschritt:
        fortschritt(erledigt, gesamt, "")
    log("=== Check result ===")
    for st in bericht["staffeln"]:
        for e in st["dateien"]:
            if e["status"] != "ok":
                log(f"  S{st['staffel']:02d} {relativ(ordner, e['datei'])}: {e['status']} "
                    f"is={e['ist']} {e['score_ist']:.0%} name={e['score_name']:.0%} {e['hinweis'][:80]}")
        if st["fehlend"]:
            log(f"  S{st['staffel']:02d} missing: {', '.join(f'E{x:02d}' for x in st['fehlend'])}")
    return bericht


def _pruef_eintrag(datei, staffel, folgen, status=None, hinweis=""):
    return {"datei": Path(datei), "staffel": staffel, "name_folgen": list(folgen), "status": status,
            "ist": None, "score_name": 0.0, "score_ist": 0.0, "abstand": 0.0, "top": [], "quelle": "",
            "hinweis": hinweis, "dauer": 0.0, "zeit": 0.0, "laenge": None, "titel_abweichung": False,
            "nicht_bei_tmdb": [], "ohne_vergleich": False, "keine_untertitel": False, "zaehlung": None,
            "ausnahme": False, "status_vorher": None,
            "doppelt_mit": [], "vertauscht_mit": None, "inhalt_schon_da": None, "vorschlag": None,
            "doppel_vorschlag": None, "namens_vorschlag": False}


def teil_lage(text, referenz):
    """> 0: der Text gehört eher zur ersten Hälfte der Referenz, < 0: eher zur zweiten."""
    mitte = len(referenz) // 2
    leer = referenz.find(" ", mitte)
    mitte = leer if leer > 0 else mitte
    b = bigramme(text)
    if not b:
        return 0.0
    return (len(b & bigramme(referenz[:mitte])) - len(b & bigramme(referenz[mitte:]))) / len(b)


def teile_erkennen(st):
    """Eine lange TMDB-Folge, auf der Disc in zwei (oder drei) Titeln (z. B. The Big Bang Theory S12E23:
    Finale, bei TMDB eine Folge, auf der DVD „The Change Constant“ + „The Stockholm Syndrome“).
    Alle Teile passen inhaltlich zur selben Folge und sind zusammen so lang wie sie. Setzt e["teil"] = [i, n]
    und e["teil_folge"]; die Reihenfolge folgt dem Inhalt (erste/zweite Hälfte des Vergleichs-Untertitels)."""
    laufzeiten = st.get("laufzeiten") or {}
    nach_inhalt = {}
    for e in st["dateien"]:
        if e.get("teil_lage") is None or not e["ist"]:
            continue
        if e["status"] == "ok" and e["name_folgen"] == [e["ist"]] or e["status"] in ("falsch", "unsicher"):
            nach_inhalt.setdefault(e["ist"], []).append(e)
    st["teile"] = {}
    for n, gruppe in nach_inhalt.items():
        r = laufzeiten.get(n)
        if len(gruppe) not in (2, 3) or not r:
            continue
        summe = sum(e["dauer"] for e in gruppe)
        if not 0.75 * r <= summe <= 1.4 * r:
            continue
        gruppe.sort(key=lambda e: -e["teil_lage"])
        for i, e in enumerate(gruppe, 1):
            e.update(status="ok", teil=[i, len(gruppe)], teil_folge=n, vorschlag=None, inhalt_schon_da=None)
        st["teile"][n] = [e["datei"].name for e in gruppe]
        info(f"  E{n:02d} is one long episode at TMDB ({r} min) – found as {len(gruppe)} parts: "
             + ", ".join(e["datei"].name for e in gruppe))


def _staffel_auswerten(ordner, serienname, st, episoden, ausstrahlung, heute, ausnahmen=None):
    """Vergleicht die Dateien einer Staffel untereinander: doppelte Namen, vertauschte Folgen,
    fehlende Folgen und Korrektur-Vorschläge (neuer Name im selben Ordner)."""
    dateien, s = st["dateien"], st["staffel"]
    rel = lambda e: relativ(ordner, e["datei"])
    # von dir mit „Passt so“ bestätigte Dateien gelten als passend (solange die Datei unverändert ist)
    for e in dateien:
        if e["status"] not in ("ok", None) and ausnahme_gilt(ausnahmen or {}, rel(e), e["datei"]):
            e.update(ausnahme=True, status_vorher=e["status"], status="ok", vorschlag=None)
    teile_erkennen(st)
    # gleiche Folgennummer in mehreren Dateinamen
    nach_name = {}
    for e in dateien:
        if e.get("teil"):
            continue   # Teile einer langen Folge heißen absichtlich gleich (… - part1, … - part2)
        for f in e["name_folgen"]:
            nach_name.setdefault(f, []).append(e)
    for f, gruppe in nach_name.items():
        if len(gruppe) > 1:
            for e in gruppe:
                e["doppelt_mit"] = sorted({rel(x) for x in gruppe if x is not e} | set(e["doppelt_mit"]))
            passende = [e for e in gruppe if e["status"] == "ok"]
            if len(passende) > 1:  # derselbe Inhalt mehrmals
                for e in passende:
                    e["status"] = "doppelt"
    # vertauscht: A heißt E04, ist E06 – und B heißt E06, ist E04
    falsche = [e for e in dateien if e["status"] == "falsch"]
    for a in falsche:
        for b in falsche:
            if a is not b and a["ist"] in b["name_folgen"] and b["ist"] in a["name_folgen"]:
                a["vertauscht_mit"] = rel(b)
    # Inhalt liegt schon richtig benannt vor -> wohl doppelt, kein Vorschlag
    richtig = {f: e for e in dateien if e["status"] in ("ok", "doppelt") for f in e["name_folgen"]}
    for e in falsche:
        if e["ist"] in richtig:
            e["inhalt_schon_da"] = rel(richtig[e["ist"]])
    # Korrektur-Vorschläge: neuer Name im selben Ordner
    vorhaben = {}
    for e in falsche:
        if e["inhalt_schon_da"] or e["ist"] not in episoden:
            continue
        ziel = e["datei"].with_name(neuer_name(serienname, s, e["ist"], episoden[e["ist"]], e["datei"].suffix))
        vorhaben[e["datei"]] = ziel
    wandern = set(vorhaben)
    ziele = [z.resolve() for z in vorhaben.values()]
    for d, ziel in vorhaben.items():
        doppelt_ziel = ziele.count(ziel.resolve()) > 1
        belegt = ziel.exists() and ziel.resolve() != d.resolve() and ziel.resolve() not in {w.resolve() for w in wandern}
        e = next(x for x in falsche if x["datei"] == d)
        if not doppelt_ziel and not belegt:
            e["vorschlag"] = relativ(ordner, ziel)
    # fehlende Folgen (nur schon ausgestrahlte)
    vorhanden = set()
    for e in dateien:
        vorhanden |= ({e["teil_folge"]} if e.get("teil") else {e["ist"]} if e["status"] == "falsch"
                      else set(e["name_folgen"]))
    st["fehlend"] = [f for f in sorted(episoden) if f not in vorhanden
                     and (not ausstrahlung.get(f) or ausstrahlung[f] <= heute)]
    # Doppelfolge in einer Datei? (z. B. Finale als 42-min-Titel auf der DVD, TMDB zählt zwei Folgen)
    st["in_doppel"] = {}
    for e in dateien:
        if e["status"] == "ok" and e["laenge"] == "lang" and len(e["name_folgen"]) == 1:
            naechste = e["name_folgen"][0] + 1
            if naechste in st["fehlend"]:
                st["fehlend"].remove(naechste)
                st["in_doppel"][naechste] = rel(e)
                # Vorschlag: als Doppelfolge benennen (S07E23-E24), dann zählt Jellyfin beide Folgen
                folgen = [e["name_folgen"][0], naechste]
                if all(f in episoden for f in folgen) and not e.get("ausnahme"):
                    ziel = e["datei"].with_name(neuer_name(serienname, s, folgen, [episoden[f] for f in folgen],
                                                           e["datei"].suffix))
                    if not ziel.exists():
                        e.update(vorschlag=relativ(ordner, ziel), doppel_vorschlag=folgen)
    namens_vorschlaege(ordner, serienname, st)
    dateien.sort(key=lambda e: (PRUEF_RANG.get(e["status"], 8), e["name_folgen"][0], rel(e)))


def aussortieren(ordner, dateien):
    """Verschiebt Dateien (z. B. doppelte) nach <Serienordner>/_aussortiert/<gleicher Unterpfad>.
    Wird wie eine Umbenennung protokolliert (Rückgängig geht). Eine .ignore-Datei sorgt dafür, dass
    Jellyfin den Ordner nicht einliest. Löschen musst du den Ordner später selbst."""
    ordner = Path(ordner)
    plan = [(Path(d), f"{AUSSORTIERT_ORDNER}/{relativ(ordner, d)}") for d in dateien]
    erledigt = umbenennen_ausfuehren(ordner, plan)
    ignore_anlegen(ordner)
    return erledigt


def aussortierte_dateien(ordner):
    """[(relativer Pfad, Bytes)] aller Dateien in <Serienordner>/_aussortiert (ohne .ignore)."""
    basis = Path(ordner) / AUSSORTIERT_ORDNER
    if not basis.is_dir():
        return []
    return sorted(((relativ(ordner, p), p.stat().st_size) for p in basis.rglob("*")
                   if p.is_file() and p.name != ".ignore"), key=lambda x: natuerlich(x[0]))


def aussortierte_loeschen(ordner, dateien):
    """Löscht die genannten Dateien ENDGÜLTIG – nur solche, die wirklich in <Serienordner>/_aussortiert liegen.
    Danach werden leere Ordner und, wenn nichts mehr drin ist, _aussortiert selbst entfernt.
    Gibt (Anzahl, Bytes) zurück."""
    ordner = Path(ordner)
    basis = (ordner / AUSSORTIERT_ORDNER).resolve()
    anzahl = groesse = 0
    leer = []
    for rel in dateien:
        p = (ordner / rel)
        if basis not in p.resolve().parents or not p.is_file() or p.name == ".ignore":
            info(f"  skipped (not in {AUSSORTIERT_ORDNER}): {rel}")
            continue
        g = p.stat().st_size
        p.unlink()
        anzahl, groesse = anzahl + 1, groesse + g
        leer.append(p.parent)
        info(f"  deleted: {rel}")
    leere_ordner_entfernen(ordner, leer)
    ignore = basis / ".ignore"
    if ignore.exists() and [x.name for x in basis.iterdir()] == [".ignore"]:
        ignore.unlink()
        basis.rmdir()
    log(f"Permanently deleted: {anzahl} files, {groesse / 1e9:.2f} GB")
    return anzahl, groesse


def ignore_anlegen(ordner):
    """Legt _aussortiert/.ignore an, damit Jellyfin den Ordner überspringt."""
    ignore = Path(ordner) / AUSSORTIERT_ORDNER / ".ignore"
    if ignore.parent.is_dir() and not ignore.exists():
        ignore.write_text("", encoding="utf-8")


# --------------------------------------------------------------------------- #
#  Bibliothek: Serienliste, Prüf-Verlauf und Liste der fehlenden Folgen
# --------------------------------------------------------------------------- #

FEHLEND_DATEI = DATEN_ORDNER / "missing.json"          # fehlende Folgen (aus den Prüfungen)
VERLAUF_DATEI = DATEN_ORDNER / "check_history.json"    # letzte Prüfung je Serienordner


def _json_lesen(pfad, standard):
    try:
        return json.loads(Path(pfad).read_text(encoding="utf-8"))
    except Exception:
        return standard


def _json_schreiben(pfad, daten):
    DATEN_ORDNER.mkdir(parents=True, exist_ok=True)
    tmp = Path(pfad).with_suffix(".tmp")
    tmp.write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(pfad)


FILM_ORDNER = {"filme", "film", "movies", "movie", "kino"}     # Filme: vorerst ausgeklammert
TMDB_BIB_DATEI = DATEN_ORDNER / "library_tmdb.json"           # Cover/Staffel-Infos je Serienordner


def _ist_staffelordner(name):
    return staffel_aus_ordner(Path(name)) is not None or name.lower() in ("specials", "special")


def _ist_serienordner(p):
    """Serie = hat Staffel-Unterordner (Season 1, Staffel 2 …) oder MKVs mit S01E01 im Namen (bis 2 Ebenen tief)."""
    try:
        kinder = list(p.iterdir())
    except OSError:
        return False
    if any(k.is_dir() and _ist_staffelordner(k.name) for k in kinder):
        return True
    for k in kinder:
        if k.is_file() and k.suffix.lower() == ".mkv":
            return True
        if k.is_dir() and not k.name.startswith((".", "_")):
            try:
                if any(x.suffix.lower() == ".mkv" for x in k.iterdir() if x.is_file()):
                    return True
            except OSError:
                pass
    return False


def _serie_einlesen(s, gruppe, wurzel):
    eintrag = {"pfad": str(s), "name": s.name, "gruppe": gruppe, "wurzel": str(wurzel), "staffeln": [],
               "dateien": 0, "ohne_nummer": 0, "fehler": None}
    try:
        gruppen, ohne = serie_dateien(s)
        for nr, dateien in sorted(gruppen.items(), key=lambda x: (x[0] == 0, x[0])):
            ordner = {}
            for d, folgen in dateien:
                ordner[d.parent] = ordner.get(d.parent, 0) + 1
            haupt = max(ordner, key=ordner.get)
            folgen_set = {f for _, fl in dateien for f in fl}
            eintrag["staffeln"].append({"nr": nr, "anzahl": len(dateien), "folgen": len(folgen_set),
                                        "ordner": str(haupt)})
        eintrag["dateien"] = sum(len(v) for v in gruppen.values())
        eintrag["ohne_nummer"] = len(ohne)
        # unsortierte Rips (title_t00.mkv …): Staffelordner nach Ordnernamen zeigen
        unsortiert = {}
        for d in ohne:
            st_ordner = next((q for q in [d.parent, d.parent.parent] if _ist_staffelordner(q.name)), d.parent)
            unsortiert[st_ordner] = unsortiert.get(st_ordner, 0) + 1
        for q, n in sorted(unsortiert.items(), key=lambda x: natuerlich(str(x[0]))):
            eintrag["staffeln"].append({"nr": staffel_aus_ordner(q), "anzahl": n, "folgen": 0, "ordner": str(q),
                                        "unsortiert": True, "name": q.name})
    except OSError as e:
        eintrag["fehler"] = str(e)
    return eintrag


def bibliothek_scannen(wurzeln):
    """Findet die Serien unter den Stammordnern. Sammelordner (z. B. Media → Shows, Nicht Sortiert) werden
    durchsucht, Filmordner übersprungen. Jede Serie bekommt als „gruppe“ den Sammelordner, in dem sie liegt.
    Liest keine MKV, zählt nur Dateien."""
    serien = []

    def durchsuchen(ordner, wurzel, tiefe):
        try:
            unter = sorted((p for p in ordner.iterdir() if p.is_dir() and not p.name.startswith((".", "_", "$"))
                            and p.name.lower() not in FILM_ORDNER and p.name.lower() not in EXTRA_ORDNER_NAMEN),
                           key=lambda p: natuerlich(p.name))
        except OSError as e:
            serien.append({"pfad": str(ordner), "name": ordner.name, "gruppe": ordner.name, "wurzel": str(wurzel),
                           "staffeln": [], "dateien": 0, "ohne_nummer": 0, "fehler": str(e)})
            return
        gruppe = ordner.name if ordner != wurzel else (wurzel.name or str(wurzel))
        for p in unter:
            if _ist_serienordner(p):
                serien.append(_serie_einlesen(p, gruppe, wurzel))
            elif tiefe < 2:
                durchsuchen(p, wurzel, tiefe + 1)   # Sammelordner wie „Shows“ oder „Nicht Sortiert“

    for w in wurzeln:
        w = Path(w)
        if _ist_serienordner(w):   # Stammordner ist selbst eine Serie
            serien.append(_serie_einlesen(w, w.parent.name, w.parent))
        else:
            durchsuchen(w, w, 0)
    return serien


def bibliothek_tmdb(tmdb, ordner, name, tmdb_id=None):
    """Cover, Jahr und Folgenzahl je Staffel von TMDB für einen Serienordner (zwischengespeichert).
    tmdb_id aus einer Prüfung hat Vorrang, sonst Suche nach dem Ordnernamen."""
    schluessel = _ausnahmen_schluessel(ordner)
    cache = _json_lesen(TMDB_BIB_DATEI, {})
    alt = cache.get(schluessel)
    if alt and (not tmdb_id or alt.get("id") == tmdb_id) and time.time() - alt.get("zeit", 0) < 7 * 86400:
        return alt
    if not tmdb_id:   # ID im Ordnernamen, z. B. „Scrubs (2001) [tmdbid-4556]“ – die gilt dann sicher
        m = ID_IM_NAMEN.search(name)
        if m:
            tmdb_id = int(m.group(1))
    automatisch = not tmdb_id
    if not tmdb_id:
        such = ID_IM_NAMEN.sub("", name)
        such = re.sub(r"\s*[\(\[]\d{4}[\)\]]\s*$", "", such).strip()
        treffer = tmdb._get("/search/tv", query=such).get("results", [])
        if not treffer and " - " in such:
            treffer = tmdb._get("/search/tv", query=such.split(" - ")[0]).get("results", [])
        if not treffer:
            info_ = {"id": None, "zeit": time.time()}
            cache[schluessel] = info_
            _json_schreiben(TMDB_BIB_DATEI, cache)
            return info_
        tmdb_id = treffer[0]["id"]
    d = tmdb._get(f"/tv/{tmdb_id}")
    info_ = {"id": tmdb_id, "name": d.get("name"), "jahr": (d.get("first_air_date") or "")[:4],
             "bild": "https://image.tmdb.org/t/p/w154" + d["poster_path"] if d.get("poster_path") else None,
             "status": d.get("status"), "automatisch": automatisch,
             "staffeln": {str(x["season_number"]): x.get("episode_count", 0) for x in d.get("seasons", [])},
             "zeit": time.time()}
    cache[schluessel] = info_
    _json_schreiben(TMDB_BIB_DATEI, cache)
    return info_


# --------------------------------------------------------------------------- #
#  Serienordner nach Jellyfin-Schema benennen: „Scrubs (2001) [tmdbid-4556]“
# --------------------------------------------------------------------------- #

ID_IM_NAMEN = re.compile(r"\s*[\[\(\{]\s*(?:tmdbid|tmdb|tmbid)\s*[-=]\s*(\d+)\s*[\]\)\}]", re.I)
ORDNER_LOG = DATEN_ORDNER / "folder_renames.csv"   # umbenannte Serienordner (für Rückgängig)


def serienordner_name(name, jahr=None, tmdb_id=None, mit_jahr=True, mit_id=True):
    """Ordnername nach Jellyfin-Empfehlung: Name (Jahr) [tmdbid-123]."""
    text = dateiname_sauber(name)
    if mit_jahr and jahr and not re.search(r"\(\d{4}\)\s*$", text):
        text += f" ({jahr})"
    if mit_id and tmdb_id:
        text += f" [tmdbid-{tmdb_id}]"
    return text


def serienordner_vorschau(pfade, mit_jahr=True, mit_id=True):
    """Für jeden Serienordner: neuer Name aus den TMDB-Daten der Bibliothek (nur wenn die Serie bekannt ist)."""
    cache = _json_lesen(TMDB_BIB_DATEI, {})
    liste = []
    for pfad in pfade:
        p = Path(pfad)
        d = cache.get(_ausnahmen_schluessel(p)) or {}
        if not d.get("id") or not d.get("name"):
            continue
        neu = serienordner_name(d["name"], d.get("jahr"), d["id"], mit_jahr, mit_id)
        ziel = p.with_name(neu)
        liste.append({"pfad": str(p), "alt": p.name, "neu": neu, "id": d["id"], "name": d["name"],
                      "jahr": d.get("jahr"), "automatisch": bool(d.get("automatisch")),
                      "gleich": neu == p.name,
                      "belegt": neu.lower() != p.name.lower() and ziel.exists()})
    return liste


def _pfad_umschreiben(wert, alt_key, neu_key, neu_pfad):
    """Ersetzt den alten Serienordner am Anfang eines Pfads (auch in Schlüsseln wie 'pfad|3|8')."""
    n = os.path.normcase(wert)
    if n == alt_key or n.startswith(alt_key + os.sep) or n.startswith(alt_key + "|"):
        basis = neu_key if wert == n else neu_pfad
        return basis + wert[len(alt_key):]
    return wert


def _daten_umziehen(alt, neu):
    """Bibliothek-Cache, Prüf-Verlauf, Ausnahmen und Fehlliste auf den neuen Ordnernamen umstellen."""
    alt_key, neu_key = _ausnahmen_schluessel(alt), _ausnahmen_schluessel(neu)
    neu_pfad = str(neu)

    def umschreiben(x):
        if isinstance(x, dict):
            return {(_pfad_umschreiben(k, alt_key, neu_key, neu_pfad) if isinstance(k, str) else k): umschreiben(v)
                    for k, v in x.items()}
        if isinstance(x, list):
            return [umschreiben(v) for v in x]
        if isinstance(x, str):
            return _pfad_umschreiben(x, alt_key, neu_key, neu_pfad)
        return x

    for datei in (TMDB_BIB_DATEI, VERLAUF_DATEI, AUSNAHMEN_DATEI, FEHLEND_DATEI):
        if datei.exists():
            daten = _json_lesen(datei, None)
            if daten is not None:
                _json_schreiben(datei, umschreiben(daten))


def serienordner_umbenennen(liste, wurzeln):
    """liste: [(pfad, neuer_name)]. Benennt Serienordner um (nur direkt unter einem Ordner der Bibliothek-
    Stammordner), stellt die gespeicherten Daten um und protokolliert für Rückgängig.
    Gibt (erledigt [(alt, neu)], fehler [(pfad, grund)]) zurück."""
    erlaubt = [Path(w).resolve() for w in wurzeln]
    zeit = time.strftime("%Y-%m-%d %H:%M:%S")
    erledigt, fehler = [], []
    for pfad, neu in liste:
        alt = Path(pfad)
        neu = str(neu or "").strip()
        if not neu or neu != dateiname_sauber(neu) or neu.startswith((".", "_")):
            fehler.append((pfad, "ungültiger Name"))
            continue
        if not alt.is_dir() or not any(w == alt.resolve() or w in alt.resolve().parents for w in erlaubt):
            fehler.append((pfad, "nicht in der Bibliothek"))
            continue
        ziel = alt.with_name(neu)
        if ziel.name == alt.name:
            continue
        if ziel.exists() and ziel.name.lower() != alt.name.lower():
            fehler.append((pfad, f"„{neu}“ gibt es schon"))
            continue
        try:
            if ziel.name.lower() == alt.name.lower():   # nur Groß-/Kleinschreibung: über Zwischennamen
                tmp = alt.with_name(f"{TMP_PREFIX}{alt.name}")
                alt.rename(tmp)
                tmp.rename(ziel)
            else:
                alt.rename(ziel)
        except OSError as e:
            fehler.append((pfad, f"{e.strerror or e} – ist eine Datei daraus gerade geöffnet?"))
            continue
        _daten_umziehen(alt, ziel)
        neu_log = not ORDNER_LOG.exists()
        ORDNER_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(ORDNER_LOG, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter=";")
            if neu_log:
                w.writerow(["alt", "neu", "zeit"])
            w.writerow([str(alt), str(ziel), zeit])
        info(f"  {alt.name} -> {ziel.name}")
        erledigt.append((str(alt), str(ziel)))
    return erledigt, fehler


def serienordner_rueckgaengig():
    """Macht die letzte Ordner-Umbenennung (alle Ordner eines Durchgangs) rückgängig. Gibt die Anzahl zurück."""
    if not ORDNER_LOG.exists():
        return 0
    with open(ORDNER_LOG, newline="", encoding="utf-8") as f:
        zeilen = list(csv.DictReader(f, delimiter=";"))
    if not zeilen:
        return 0
    letzte = zeilen[-1]["zeit"]
    gruppe = [z for z in zeilen if z["zeit"] == letzte]
    n = 0
    for z in reversed(gruppe):
        alt, neu = Path(z["alt"]), Path(z["neu"])
        if neu.is_dir() and (not alt.exists() or alt.name.lower() == neu.name.lower()):
            tmp = neu.with_name(f"{TMP_PREFIX}{neu.name}")
            neu.rename(tmp)
            tmp.rename(alt)
            _daten_umziehen(neu, alt)
            info(f"  {neu.name} -> {alt.name}")
            n += 1
        else:
            info(f"  skipped: {neu.name}")
    rest = [z for z in zeilen if z["zeit"] != letzte]
    with open(ORDNER_LOG, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["alt", "neu", "zeit"])
        for z in rest:
            w.writerow([z["alt"], z["neu"], z["zeit"]])
    return n


def verlauf_lesen():
    return _json_lesen(VERLAUF_DATEI, {})


def pruefung_merken(ordner, serienname, tmdb_id, bericht):
    """Merkt sich das Ergebnis der Prüfung (für die Bibliothek) und aktualisiert die Liste der fehlenden Folgen."""
    schluessel = _ausnahmen_schluessel(ordner)
    zeilen = [e for st in bericht["staffeln"] for e in st["dateien"]]
    verlauf = verlauf_lesen()
    verlauf[schluessel] = {
        "pfad": str(ordner), "serie": serienname, "tmdb_id": tmdb_id, "datum": time.strftime("%Y-%m-%d %H:%M"),
        "geprueft": len(zeilen), "probleme": sum(1 for e in zeilen if e["status"] not in ("ok", "zaehlung")),
        "fehlend": sum(len(st["fehlend"]) for st in bericht["staffeln"]), "abgebrochen": bericht["abgebrochen"]}
    _json_schreiben(VERLAUF_DATEI, verlauf)

    # Nur vollständig geprüfte Staffeln zählen (bei Abbruch ist die letzte unvollständig)
    staffeln = [st for st in bericht["staffeln"] if not st["fehler"]]
    if bericht["abgebrochen"] and staffeln:
        staffeln = staffeln[:-1]
    liste = _json_lesen(FEHLEND_DATEI, [])
    alt = {x["id"]: x for x in liste}
    geprueft = {st["staffel"] for st in staffeln}
    liste = [x for x in liste if x["ordner"] != schluessel or x["staffel"] not in geprueft]
    heute = time.strftime("%Y-%m-%d")
    for st in staffeln:
        for f in st["fehlend"]:
            fid = f"{schluessel}|{st['staffel']}|{f}"
            vorher = alt.get(fid, {})
            ordner_staffel = next((str(e["datei"].parent) for e in st["dateien"]), str(ordner))
            liste.append({"id": fid, "ordner": schluessel, "pfad": str(ordner), "serie": serienname,
                          "tmdb_id": tmdb_id, "staffel": st["staffel"], "folge": f, "titel": st["titel"].get(f),
                          "staffel_ordner": ordner_staffel, "seit": vorher.get("seit", heute),
                          "erledigt": vorher.get("erledigt", False), "notiz": vorher.get("notiz", "")})
    liste.sort(key=lambda x: (natuerlich(x["serie"] or ""), x["staffel"] == 0, x["staffel"], x["folge"]))
    _json_schreiben(FEHLEND_DATEI, liste)


def fehlend_lesen():
    return _json_lesen(FEHLEND_DATEI, [])


def fehlend_aendern(fid, erledigt=None, notiz=None, entfernen=False):
    liste = fehlend_lesen()
    if entfernen:
        liste = [x for x in liste if x["id"] != fid]
    else:
        for x in liste:
            if x["id"] == fid:
                if erledigt is not None:
                    x["erledigt"] = bool(erledigt)
                if notiz is not None:
                    x["notiz"] = str(notiz)[:300]
    _json_schreiben(FEHLEND_DATEI, liste)
    return liste


def pruef_bericht_ausgeben(ordner, bericht):
    """Kurzer Bericht für die Kommandozeile: nur was nicht passt."""
    ordner = Path(ordner)
    probleme = 0
    info("\n" + "=" * 100)
    for st in bericht["staffeln"]:
        ok = sum(1 for e in st["dateien"] if e["status"] in ("ok", "zaehlung"))
        schlecht = [e for e in st["dateien"] if e["status"] not in ("ok", "zaehlung")]
        for f, d in st.get("in_doppel", {}).items():
            info(f"  i E{f:02d} is probably inside {d} (file is twice as long)")
        info(f"Season {st['staffel']}: {ok}/{len(st['dateien'])} match"
             + (f" · {st['fehler']}" if st["fehler"] else "")
             + (f" · missing: {', '.join(f'E{x:02d}' for x in st['fehlend'])}" if st["fehlend"] else ""))
        for e in schlecht:
            probleme += 1
            name = ", ".join(f"E{f:02d}" for f in e["name_folgen"])
            text = {"falsch": f"is actually E{(e['ist'] or 0):02d} ({e['score_ist']:.0%})",
                    "unsicher": f"uncertain – name {e['score_name']:.0%}, most likely E{(e['ist'] or 0):02d} "
                                f"({e['score_ist']:.0%})",
                    "doppelt": "content exists twice",
                    "unbekannt": "episode does not exist on TMDB",
                    "nicht_pruefbar": "not checkable (" + ("no subtitles" if e["keine_untertitel"]
                                                         else "no reference subtitle") + ")",
                    "fehler": f"error: {e['hinweis']}"}.get(e["status"], e["status"])
            extra = (f" · swapped with {e['vertauscht_mit']}" if e["vertauscht_mit"] else "") \
                + (f" · already exists as {e['inhalt_schon_da']}" if e["inhalt_schon_da"] else "") \
                + (f" · suggestion: {Path(e['vorschlag']).name}" if e["vorschlag"] else "")
            info(f"  ✗ {relativ(ordner, e['datei'])}  [Name: {name}]  {text}{extra}")
    for st in bericht["staffeln"]:
        for e in st["dateien"]:
            if e["status"] == "zaehlung":
                info(f"  i {relativ(ordner, e['datei'])}: TMDB numbers differently – "
                     + (f"matches the subtitles for E{e['name_folgen'][0]:02d}" if e["zaehlung"] == "bestaetigt"
                        else f"belongs to E{e['ist']:02d} on TMDB (parts merged)"))
    if bericht["ohne_nummer"]:
        info(f"\n{len(bericht['ohne_nummer'])} files without S01E01 in the name (not checked):")
        for d in bericht["ohne_nummer"][:20]:
            info(f"  · {relativ(ordner, d)}")
    info("=" * 100)
    info("Everything matches." if not probleme else f"{probleme} files do not match or are uncertain.")
    return probleme


# Namensschema der Folgen: mit Folgentitel (Standard) und/oder Erscheinungsjahr der Serie.
# „Scrubs (2001) - S01E01 - My First Day.mkv“ – Jellyfin nutzt das Jahr, um die richtige Serie zu finden.
NAMEN = {"titel": True, "jahr": False}
JAHRE = {}   # Serienname -> Jahr der Erstausstrahlung (von TMDB)


def namen_setzen(titel=None, jahr=None):
    if titel is not None:
        NAMEN["titel"] = bool(titel)
    if jahr is not None:
        NAMEN["jahr"] = bool(jahr)


def jahr_merken(serienname, jahr):
    jahr = str(jahr or "")[:4]
    if serienname and jahr.isdigit():
        JAHRE[serienname] = jahr


def jahr_holen(tmdb, tmdb_id, serienname):
    """Holt das Jahr der Erstausstrahlung bei TMDB (einmal pro Serie)."""
    if serienname in JAHRE or not tmdb_id:
        return
    try:
        jahr_merken(serienname, tmdb._get(f"/tv/{tmdb_id}").get("first_air_date"))
    except Exception:
        pass


def serie_im_namen(serienname):
    """Serienname für Dateinamen, je nach Einstellung mit Jahr: „Scrubs (2001)“."""
    j = JAHRE.get(serienname)
    if NAMEN["jahr"] and j and not re.search(r"\(\d{4}\)\s*$", serienname):
        return f"{serienname} ({j})"
    return serienname


def neuer_name(serienname, staffel, ep, titel, endung=".mkv", teil=None):
    """ep: Folgennummer oder Liste (Doppelfolge [23, 24] -> "S07E23-E24", so erkennt Jellyfin beide Folgen).
    titel: Titel oder Liste der Titel (bei Doppelfolgen mit " & " verbunden).
    Folgentitel und Jahr je nach Einstellung (NAMEN)."""
    folgen = list(ep) if isinstance(ep, (list, tuple)) else [ep]
    titel_liste = list(titel) if isinstance(titel, (list, tuple)) else [titel]
    nummer = f"S{staffel:02d}E{folgen[0]:02d}" + (f"-E{folgen[-1]:02d}" if len(folgen) > 1 else "")
    tt = doppel_titel(titel_liste) if NAMEN["titel"] else ""
    # Teil einer langen Folge: „… - part1“ – Jellyfin zeigt die Folge einmal und spielt die Teile nacheinander
    return dateiname_sauber(f"{serie_im_namen(serienname)} - {nummer}" + (f" - {tt}" if tt else "")
                            + (f" - part{teil}" if teil else "")) + endung


def namens_vorschlaege(ordner, serienname, st):
    """Passt alle Vorschläge einer geprüften Staffel an das aktuelle Namensschema an und schlägt für
    passende Dateien, deren Name vom Schema abweicht, einen einheitlichen Namen vor (namens_vorschlag)."""
    s, episoden = st["staffel"], st.get("titel") or {}
    for e in st["dateien"]:
        if e.get("korrigiert") or e.get("aussortiert") or e.get("geloescht"):
            continue
        if e.get("namens_vorschlag"):
            e.update(vorschlag=None, namens_vorschlag=False)
        if e.get("teil"):   # Teil einer langen Folge: Name mit „part1/part2“ (immer vorschlagen, nicht nur Schema)
            n = e["teil_folge"]
            if n in episoden:
                ziel = e["datei"].with_name(neuer_name(serienname, s, n, episoden[n], e["datei"].suffix,
                                                       teil=e["teil"][0]))
                e["vorschlag"] = None if ziel.name.lower() == e["datei"].name.lower() else relativ(ordner, ziel)
            continue
        if e["vorschlag"]:   # Korrektur oder Doppelfolge: nur den Namen neu bilden
            folgen = e.get("doppel_vorschlag") or ([e["ist"]] if e["status"] == "falsch" else e["name_folgen"])
            if folgen and all(f in episoden for f in folgen):
                ziel = e["datei"].with_name(neuer_name(serienname, s, folgen, [episoden[f] for f in folgen],
                                                       e["datei"].suffix))
                e["vorschlag"] = relativ(ordner, ziel)
            continue
        folgen = e["name_folgen"]
        if e["status"] != "ok" or not folgen or not all(f in episoden for f in folgen):
            continue
        ziel = e["datei"].with_name(neuer_name(serienname, s, folgen, [episoden[f] for f in folgen],
                                               e["datei"].suffix))
        if ziel.name.lower() == e["datei"].name.lower() or ziel.exists():
            continue
        e.update(vorschlag=relativ(ordner, ziel), namens_vorschlag=True)


def doppel_titel(titel):
    """Titel einer Doppelfolge: "Something Old & Something New" (gleiche Titel nur einmal)."""
    eindeutig = []
    for t in titel:
        if t and t not in eindeutig:
            eindeutig.append(t)
    return " & ".join(eindeutig)


def aktion_folgen(aktion):
    """Folgen einer Auswahl: 7 -> [7], "23-24" / [23, 24] -> [23, 24], sonst None (extras, Special, leer)."""
    if isinstance(aktion, (list, tuple)):
        return [int(x) for x in aktion]
    if isinstance(aktion, int):
        return [aktion]
    text = str(aktion or "").strip()
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", text)
    if not m:
        return None
    a, b = int(m.group(1)), int(m.group(2) or m.group(1))
    return list(range(a, b + 1)) if a <= b <= a + 3 else None


def special_nummer(aktion):
    """"sp:5" -> 5 (Special S00E05), sonst None."""
    m = re.fullmatch(r"sp:(\d+)", str(aktion or ""))
    return int(m.group(1)) if m else None


def _specials_einstellung():
    try:
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(CONFIG_DATEI, encoding="utf-8")
        return cfg.get("allgemein", "specials_ordner", fallback="staffel").strip().lower()
    except Exception:
        return "staffel"


def specials_ordner_relativ(ordner):
    """Wo Specials hinkommen – relativ zum Staffelordner: neben die Staffel in "Season 00" (Jellyfin-Regel).
    Ist der Ordner kein Staffelordner (z. B. "Nicht Sortiert/Scrubs"), dann in einen Unterordner "Season 00"."""
    if _specials_einstellung() not in ("season00", "season 00", "eigener", "0"):
        return ""          # Standard: Special bleibt im Staffelordner (Jellyfin zeigt es trotzdem unter „Specials“)
    echt = re.fullmatch(r"(?:season|staffel)\s*\d{1,2}", Path(ordner).name.strip(), re.I)
    return f"../{SPECIALS_ORDNER}" if echt else SPECIALS_ORDNER


def begleitdateien(datei):
    """Untertitel neben einer Videodatei, die zu ihr gehören: "Name.srt", "Name.en.srt", "Name.de.forced.srt" …"""
    datei = Path(datei)
    try:
        return [p for p in datei.parent.iterdir()
                if p.is_file() and p.name.lower().startswith(datei.stem.lower() + ".")
                and p.suffix.lower() in BEGLEIT_ENDUNGEN and p.name != datei.name]
    except OSError:
        return []


UMBENENN_STAND = {}   # Fortschritt des laufenden Umbenennens (für die Oberfläche)


def _pfad_schluessel(p):
    """Vergleichsschlüssel für Pfade ohne Zugriff aufs Netz (resolve() öffnet jede Datei – auf SMB langsam)."""
    return os.path.normcase(os.path.abspath(str(p)))


class _OrdnerInhalt:
    """Liest jeden Ordner nur einmal (ein Verzeichnis-Listing statt einer Netzwerk-Abfrage pro Datei)."""
    def __init__(self):
        self.inhalt = {}

    def namen(self, ordner):
        k = _pfad_schluessel(ordner)
        if k not in self.inhalt:
            try:
                with os.scandir(ordner) as it:
                    self.inhalt[k] = [(x.name, x.is_file()) for x in it]
            except OSError:
                self.inhalt[k] = []
        return self.inhalt[k]

    def gibt_es(self, pfad):
        pfad = Path(pfad)
        n = os.path.normcase(pfad.name)
        return any(os.path.normcase(x) == n for x, _ in self.namen(pfad.parent))

    def begleiter(self, datei):
        datei = Path(datei)
        stamm = datei.stem.lower() + "."
        return [datei.parent / x for x, ist_datei in self.namen(datei.parent)
                if ist_datei and x.lower().startswith(stamm) and Path(x).suffix.lower() in BEGLEIT_ENDUNGEN
                and x != datei.name]


def umbenennen_ausfuehren(ordner, plan, untertitel=None, srt_endung=".en.srt", fortschritt=None, behalten=()):
    """plan: [(alte_datei: Path, ziel: str relativ zum Staffelordner, darf Unterordner enthalten)].
    Benennt über temporäre Namen um (damit getauschte Namen funktionieren), legt Zielordner an,
    entfernt danach leer gewordene CD-Ordner und schreibt rename_log.csv (relative Pfade).
    Untertitel neben einer Datei ("Name.en.srt") wandern mit. untertitel: {alte_datei: .srt im Zwischenspeicher}
    – wird nach dem Umbenennen als "Neuer Name.en.srt" neben die Folge gelegt (im Protokoll ohne alten Namen,
    "Rückgängig" löscht sie wieder). fortschritt(schritt, i, n) meldet den Stand ("pruefen"/"umbenennen")."""
    def melden(schritt, i, n):
        UMBENENN_STAND.update(schritt=schritt, i=i, n=n)
        if fortschritt:
            fortschritt(schritt, i, n)

    ordner = Path(ordner)
    sk = _pfad_schluessel
    oi = _OrdnerInhalt()
    melden("pruefen", 0, len(plan))
    untertitel = {sk(k): v for k, v in (untertitel or {}).items() if v}
    # Wert: Pfad oder (Pfad, Endung) – die Endung folgt der Sprache, die wirklich gelesen wurde
    untertitel = {k: (v if isinstance(v, (tuple, list)) else (v, srt_endung)) for k, v in untertitel.items()}
    neue_srt = [(Path(untertitel[sk(d)][0]), ordner / z, untertitel[sk(d)][1])
                for d, z in plan if sk(d) in untertitel]
    ziele = [(Path(d), ordner / z) for d, z in plan]
    ziele = [(d, z) for d, z in ziele if sk(d) != sk(z)]
    pfade = [relativ(ordner, z).lower() for _, z in ziele]
    if len(set(pfade)) != len(pfade):
        raise RuntimeError("Doppelte Ziele – zwei Dateien sollen denselben Namen bekommen.")
    quellen = {sk(d) for d, _ in ziele}
    blockierer = []
    for nr, (d, ziel) in enumerate(ziele, 1):
        if not oi.gibt_es(d):
            raise RuntimeError(f"Datei fehlt: {relativ(ordner, d)}")
        if oi.gibt_es(ziel) and sk(ziel) not in quellen:
            blockierer.append(ziel)
        melden("pruefen", nr, len(ziele))
    # Eine vorhandene Datei, die schon so heißt und nicht selbst umbenannt wird (z. B. eine ältere Sicherung
    # derselben Folge), kommt nach _aussortiert – im selben Durchgang, also mit „Rückgängig“ umkehrbar.
    belegt = set()
    for b in blockierer:
        rel = relativ(ordner, b)
        while rel.startswith("../"):
            rel = rel[3:]
        ziel = ordner / AUSSORTIERT_ORDNER / rel
        nr = 2
        while ziel.exists() or ziel.as_posix().lower() in belegt:
            ziel = ziel.with_name(f"{Path(rel).stem} ({nr}){Path(rel).suffix}")
            nr += 1
        belegt.add(ziel.as_posix().lower())
        info(f"  {relativ(ordner, b)} already has this name – moving it to {AUSSORTIERT_ORDNER}")
        ziele.insert(0, (b, ziel))
    # Untertitel-Dateien neben den Videos ziehen mit um
    quellen = {sk(d) for d, _ in ziele}
    begleiter = []
    for d, ziel in ziele:
        for b in oi.begleiter(d):
            if sk(b) not in quellen:
                begleiter.append((b, ziel.with_name(ziel.stem + b.name[len(d.stem):])))
    alle_quellen = quellen | {sk(b) for b, _ in begleiter}
    nur_begleiter = set()   # mitwandernde Untertitel: im Protokoll, aber nicht im Rückgabewert   # getauschte Folgen: Untertitel tauschen mit
    ziel_pfade = {sk(z) for _, z in ziele}
    for b, b_ziel in begleiter:
        if (oi.gibt_es(b_ziel) and sk(b_ziel) not in alle_quellen) or sk(b_ziel) in ziel_pfade:
            info(f"  {relativ(ordner, b)} stays – {b_ziel.name} already exists")
            continue
        ziele.append((b, b_ziel))
        ziel_pfade.add(sk(b_ziel))
        nur_begleiter.add(b)
    if not ziele and not neue_srt:
        UMBENENN_STAND.clear()
        return []
    log_datei = ordner / LOG_NAME
    neu_log = not log_datei.exists()
    erledigt = []
    with open(log_datei, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        if neu_log:
            w.writerow(["alt", "neu", "zeit"])
        zeit = time.strftime("%Y-%m-%d %H:%M:%S")  # gleiche Zeit für den ganzen Durchgang (für Rückgängig)
        zwischen = []
        gesamt = 2 * len(ziele)
        for i, (d, ziel) in enumerate(ziele):
            tmp = d.with_name(f"{TMP_PREFIX}{i}_{d.name}")
            d.rename(tmp)
            zwischen.append((d, tmp, ziel))
            melden("umbenennen", i + 1, gesamt)
        angelegt = set()
        for nr, (d, tmp, ziel) in enumerate(zwischen, len(ziele) + 1):
            if sk(ziel.parent) not in angelegt:
                ziel.parent.mkdir(parents=True, exist_ok=True)
                angelegt.add(sk(ziel.parent))
            tmp.rename(ziel)
            melden("umbenennen", nr, gesamt)
            alt_rel, neu_rel = relativ(ordner, d), relativ(ordner, ziel)
            w.writerow([alt_rel, neu_rel, zeit])
            info(f"  {alt_rel} -> {neu_rel}")
            if d not in nur_begleiter:
                erledigt.append((alt_rel, neu_rel))
        for quelle, ziel, endung in neue_srt:   # erkannte Untertitel als .srt neben die Folge legen
            srt = ziel.with_name(ziel.stem + endung)
            if srt.exists() or not quelle.exists() or not ziel.exists():
                continue
            try:
                shutil.copyfile(quelle, srt)
            except OSError as e:
                info(f"  {srt.name}: could not be saved ({e})")
                continue
            w.writerow(["", relativ(ordner, srt), zeit])
            info(f"  + {relativ(ordner, srt)}")
    melden("aufraeumen", 0, 0)
    leere_ordner_entfernen(ordner, [d.parent for d, _ in ziele], behalten)
    if blockierer:
        ignore_anlegen(ordner)
    UMBENENN_STAND.clear()
    return erledigt


def main_pruefen(cfg, ordner, args):
    """Kommandozeile: schon sortierte Serie prüfen."""
    t0 = time.time()
    tmdb = Tmdb(cfg.get("tmdb", "api_key", fallback="").strip(),
                cfg.get("allgemein", "titel_sprache", fallback="en-US"))
    if args.tmdb_id:
        tmdb_id, serienname = args.tmdb_id, tmdb.serie(args.tmdb_id)
    else:
        tmdb_id, serienname = tmdb.serie_suchen(args.serie or ordner.name)
    info(f"Series: {serienname} (TMDB {tmdb_id})")
    bericht = serie_pruefen(cfg, tmdb, tmdb_id, serienname, ordner,
                            staffeln=[args.staffel] if args.staffel is not None else None)
    pruef_bericht_ausgeben(ordner, bericht)
    pruefung_merken(ordner, serienname, tmdb_id, bericht)
    info(f"Duration: {time.time() - t0:.0f} s")
    plan = [(e["datei"], e["vorschlag"]) for st in bericht["staffeln"] for e in st["dateien"] if e["vorschlag"]]
    if not plan:
        return
    if not args.ausfuehren:
        info(f"\n{len(plan)} correction suggestions. To rename, run the same command with --ausfuehren.")
        return
    try:
        umbenennen_ausfuehren(ordner, plan)
    except RuntimeError as e:
        sys.exit(f"Aborted: {e}")
    info(f"\nCorrected. Undo:  python ripnamer.py \"{ordner}\" --rueckgaengig")


def main():
    protokoll_starten(" ".join(sys.argv))
    alte_daten_uebernehmen()
    ap = argparse.ArgumentParser(description="Serienfolgen anhand der Untertitel erkennen und umbenennen")
    ap.add_argument("ordner", help='Ordner mit den MKV-Dateien, z.B. "\\\\SERVER\\...\\Season 7"')
    ap.add_argument("--serie", help="Serienname (sonst aus dem übergeordneten Ordnernamen)")
    ap.add_argument("--staffel", type=int, help="Staffelnummer (sonst aus dem Ordnernamen)")
    ap.add_argument("--tmdb-id", type=int, help="TMDB-ID der Serie (statt Namenssuche)")
    ap.add_argument("--ausfuehren", action="store_true", help="wirklich umbenennen (sonst nur Vorschau)")
    ap.add_argument("--auch-unsichere", action="store_true", help="auch unsichere Treffer umbenennen")
    ap.add_argument("--rueckgaengig", action="store_true", help="letzte Umbenennung rückgängig machen")
    ap.add_argument("--pruefen", action="store_true",
                    help="schon sortierte Serie prüfen: ordner = Serienordner (mit Season 1, Season 2 …); "
                         "meldet nur, was nicht passt. Mit --ausfuehren werden falsche Namen korrigiert, "
                         "mit --staffel nur diese Staffel")
    args = ap.parse_args()

    ordner = Path(args.ordner)
    if not ordner.is_dir():
        log(f"Folder not found: {ordner}")
        sys.exit(f"Folder not found: {ordner}")
    if args.rueckgaengig:
        return rueckgaengig(ordner)

    cfg = lade_config()
    if args.pruefen:
        return main_pruefen(cfg, ordner, args)
    staffel = args.staffel or staffel_aus_ordner(ordner)
    if staffel is None:
        sys.exit("Season not recognisable – please give it with --staffel.")
    dateien = mkv_dateien(ordner)
    if not dateien:
        sys.exit("No MKV files in the folder.")

    uhr = Stoppuhr()
    uhr.schritt("tmdb")
    tmdb = Tmdb(cfg.get("tmdb", "api_key", fallback="").strip(),
                cfg.get("allgemein", "titel_sprache", fallback="en-US"))
    if args.tmdb_id:
        tmdb_id = args.tmdb_id
        serienname = tmdb.serie(tmdb_id)
    else:
        tmdb_id, serienname = tmdb.serie_suchen(args.serie or ordner.parent.name)
    episoden = tmdb.staffel(tmdb_id, staffel)
    jahr_holen(tmdb, tmdb_id, serienname)
    info(f"Series: {serienname} (TMDB {tmdb_id}), season {staffel}: {len(episoden)} episodes, "
         f"{len(dateien)} MKV files")

    uhr.schritt("untertitel")
    referenzen, cache = untertitel_besorgen(cfg, tmdb, tmdb_id, serienname, staffel, episoden)
    if not referenzen:
        sys.exit("No reference subtitles – check the API keys or put .srt files manually into\n"
                 f"  {cache.ordner}\\E01.srt, E02.srt ...")

    uhr.schritt("analysieren")
    ergebnisse = analysieren(cfg, dateien, episoden, referenzen, args.auch_unsichere,
                             laufzeit=getattr(tmdb, "laufzeit", None), phase=uhr.schritt)
    lang = [e for e in ergebnisse if e.get("dauer", 0) >= SPRACHE_MIN_MINUTEN]
    if erkennung_schwach(sum(1 for e in lang if e["status"] == "OK"), len(lang)):
        cfg2, hinweis = sprache_waehlen(cfg, [e["datei"] for e in lang])
        if cfg2 is not cfg:
            ref2, _ = untertitel_besorgen(cfg2, tmdb, tmdb_id, serienname, staffel, episoden)
            erg2 = analysieren(cfg2, dateien, episoden, ref2, args.auch_unsichere,
                               laufzeit=getattr(tmdb, "laufzeit", None)) if ref2 else None
            if erg2 and sum(e["status"] == "OK" for e in erg2) > sum(e["status"] == "OK" for e in ergebnisse):
                cfg, ergebnisse = cfg2, erg2
            else:
                info(f"⚠ Not better with {hinweis['nach']} either – keeping {hinweis['von']}.")
    uhr.schritt("specials")
    specials = specials_abgleichen(cfg, tmdb, tmdb_id, serienname, ergebnisse)
    uhr.schritt("discdb")
    discdb_abgleichen(cfg, tmdb_id, serienname, staffel, ergebnisse)
    if args.ausfuehren and srt_aktiv(cfg):
        srt_vorbereiten(cfg, ergebnisse, nur_vorhandene=True)   # nur schon ganz gelesene Dateien (kostet nichts)
    uhr.ende()
    info("Duration: " + " · ".join(f"{x['key']} {x['dauer']:.1f} s" for x in uhr.als_liste() if x["key"] != "analysieren")
         + f" · total {time.time() - uhr.schritte[0]['start']:.0f} s")

    in_staffelordner = cfg.get("allgemein", "folgen_in_staffelordner", fallback="ja").lower() in ("ja", "yes", "1", "true")
    extras = cfg.get("allgemein", "extras_verschieben", fallback="ja").lower() in ("ja", "yes", "1", "true")
    muster = cfg.get("allgemein", "extras_name", fallback=EXTRAS_MUSTER)
    nummern = extras_nummerieren(ordner, [e["datei"] for e in ergebnisse if ist_extra_vorschlag(e)], muster, staffel)
    plan = []
    info("\n" + "=" * 100)
    untertitel = {}
    for e in ergebnisse:
        d = e["datei"]
        name = relativ(ordner, d)
        if e.get("srt") and (e["ep"] is not None or e.get("special")):
            untertitel[d] = (e["srt"], e.get("srt_endung") or srt_endung(cfg))
        if e["ep"] is None:
            if e.get("special"):
                ziel = ziel_relativ(ordner, d, f"sp:{e['special']['nr']}", serienname, staffel, episoden,
                                    specials=specials)
                info(f"  SP {name:<40} -> {ziel}   ({e['special']['score']:.0%})")
                plan.append((d, ziel))
                continue
            if extras and ist_extra_vorschlag(e):
                ziel = ziel_relativ(ordner, d, "extras", serienname, staffel, episoden,
                                    extra_nr=nummern.get(d), extras_muster=muster)
                info(f"  EX {name:<40} -> {ziel}   ({e['hinweis']})")
                plan.append((d, ziel))
                continue
            if e["status"] == "??":
                grund = f"uncertain ({e['score']:.0%}, lead {e['abstand']:.0%}) – left as is"
            else:
                grund = e["hinweis"] or "no matching episode found – left as is"
            info(f"  ?  {name:<40} {grund}")
            continue
        neu = ziel_relativ(ordner, d, ergebnis_aktion(e), serienname, staffel, episoden, in_staffelordner)
        detail = ("(by elimination – no reference subtitles, please check briefly)" if e["status"] == "AU"
                  else f"({e['score']:.0%}, lead {e['abstand']:.0%})")
        info(f"  {e['status']} {name:<40} -> {neu}   {detail}")
        plan.append((d, neu))
    zugeordnet = {f for e in ergebnisse if e["ep"] for f in (e["doppel"] or [e["ep"]])}
    ohne = [f"E{x:02d}" for x in sorted(episoden) if x not in zugeordnet]
    if ohne:
        info(f"\n  Episodes without a file: {', '.join(ohne)}")
    info("=" * 100)

    if not args.ausfuehren:
        info("\nPreview only. To rename, run the same command with --ausfuehren.")
        return
    if not plan:
        info("Nothing to rename.")
        return
    try:
        umbenennen_ausfuehren(ordner, plan, untertitel=untertitel, srt_endung=srt_endung(cfg))
    except RuntimeError as e:
        sys.exit(f"Aborted: {e}")
    info(f"\nDone. Log: {ordner / LOG_NAME}\n"
         f"Undo:  python ripnamer.py \"{ordner}\" --rueckgaengig")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0):
            log(f"Exited: {e.code}")
        raise
    except KeyboardInterrupt:
        log("Cancelled")
        sys.exit("\nCancelled.")
    except requests.HTTPError as e:
        log(traceback.format_exc())
        sys.exit(f"Web error: {e}")
    except Exception:
        log(traceback.format_exc())
        raise
