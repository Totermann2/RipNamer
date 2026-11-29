#!/usr/bin/env python3
"""
RipNamer – Oberfläche
==============================

Startet einen kleinen Webserver nur für diesen PC (127.0.0.1:8765) und öffnet die Bedienoberfläche
(app.html) im Browser. Die eigentliche Arbeit erledigt series_renamer.py.

Start:  python app.py        (Windows: start.bat doppelklicken)
"""

import concurrent.futures
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

import series_renamer as su

PORT = 8765
HTML_DATEI = su.SKRIPT_ORDNER / "app.html"
MERKER_DATEI = su.DATEN_ORDNER / "ui_state.json"
ZAEHLER_DATEI = su.DATEN_ORDNER / "api_counter.json"


# --------------------------------------------------------------------------- #
#  API-Zähler: zählt jede Anfrage pro Dienst und Tag, merkt sich Limit-Angaben
# --------------------------------------------------------------------------- #

DIENSTE = {
    "api.themoviedb.org": "TMDB",
    "api.subdl.com": "SubDL", "dl.subdl.com": "SubDL",
    "api.gestdown.info": "Gestdown",
    "api.subsource.net": "SubSource",
    "opensubtitles.com": "OpenSubtitles", "opensubtitles.org": "OpenSubtitles",
}


class ApiZaehler:
    def __init__(self):
        self.lock = threading.Lock()
        self.daten = {}
        try:
            self.daten = json.loads(ZAEHLER_DATEI.read_text(encoding="utf-8"))
        except Exception:
            pass
        self.os_info = None  # Antwort von OpenSubtitles /infos/user

    def _heute(self):
        tag = datetime.date.today().isoformat()
        if self.daten.get("tag") != tag:
            self.daten = {"tag": tag, "dienste": {}}
        return self.daten["dienste"]

    def dienst_von(self, url):
        host = urllib.parse.urlparse(url).hostname or ""
        for teil, name in DIENSTE.items():
            if host == teil or host.endswith("." + teil) or host.endswith(teil):
                return name
        return None

    def zaehlen(self, methode, url, antwort):
        name = self.dienst_von(url)
        if not name:
            return
        pfad = urllib.parse.urlparse(url).path
        download = (pfad.endswith("/download") or "dl.subdl.com" in url
                    or ("opensubtitles" in url and "/download" in pfad))
        with self.lock:
            d = self._heute().setdefault(name, {"anfragen": 0, "downloads": 0})
            d["anfragen"] += 1
            if download and methode.upper() in ("GET", "POST"):
                d["downloads"] += 1
            if antwort is not None:
                for k, v in antwort.headers.items():
                    kl = k.lower()
                    if kl in ("x-ratelimit-remaining", "ratelimit-remaining", "x-ratelimit-remaining-day"):
                        d["rest_header"] = v
                    if kl in ("x-ratelimit-limit", "ratelimit-limit"):
                        d["limit_header"] = v
                if name == "OpenSubtitles" and pfad.endswith("/download") and antwort.ok:
                    try:
                        j = antwort.json()
                        d["os_rest"] = j.get("remaining")
                        d["os_reset"] = j.get("reset_time")
                    except Exception:
                        pass
                if antwort.status_code == 429:
                    d["zuletzt_limit"] = time.strftime("%H:%M")
            try:
                ZAEHLER_DATEI.write_text(json.dumps(self.daten), encoding="utf-8")
            except Exception:
                pass

    def stand(self):
        with self.lock:
            dienste = json.loads(json.dumps(self._heute()))
        if self.os_info:
            o = dienste.setdefault("OpenSubtitles", {"anfragen": 0, "downloads": 0})
            o["os_rest"] = self.os_info.get("remaining_downloads", o.get("os_rest"))
            o["os_limit"] = self.os_info.get("allowed_downloads")
            o["os_stufe"] = self.os_info.get("level")
        return dienste


ZAEHLER = ApiZaehler()
_original_request = requests.Session.request


def _gezaehlte_anfrage(self, method, url, *args, **kwargs):
    antwort = None
    try:
        antwort = _original_request(self, method, url, *args, **kwargs)
        return antwort
    finally:
        try:
            ZAEHLER.zaehlen(method, url, antwort)
        except Exception:
            pass


requests.Session.request = _gezaehlte_anfrage  # gilt auch für requests.get/post


# --------------------------------------------------------------------------- #
#  Sprache der Meldungen (die Oberfläche schickt "X-Sprache: de|en" mit jeder Anfrage)
# --------------------------------------------------------------------------- #

_SPRACHE = threading.local()


def L(de, en):
    """Gibt die Meldung in der Sprache der Oberfläche zurück."""
    return en if getattr(_SPRACHE, "wert", "de") == "en" else de


# --------------------------------------------------------------------------- #
#  Zustand
# --------------------------------------------------------------------------- #

class Zustand:
    def __init__(self):
        self.lock = threading.Lock()
        self.cfg = None
        self.tmdb = None
        self.scan = {"laeuft": False}
        self.ordner = None
        self.serie = None      # {id, name, imdb_id, ...}
        self.staffel = None
        self.episoden = {}     # {nr: {titel, imdb}}
        self.ergebnisse = []   # letzte Scan-Ergebnisse
        self.os_token = None

    def laden(self):
        self.cfg = su.lade_config(beenden=False)
        schluessel = self.cfg.get("tmdb", "api_key", fallback="").strip()
        self.tmdb = su.Tmdb(schluessel, self.cfg.get("allgemein", "titel_sprache", fallback="en-US")) \
            if schluessel else None
        self.os_token = None

    def tmdb_noetig(self):
        if not self.tmdb:
            raise RuntimeError(L("TMDB-Schlüssel fehlt – bitte unter „Einstellungen“ eintragen.",
                                 "TMDB key missing – please enter it under “Settings”."))
        return self.tmdb


Z = Zustand()


def merker_lesen():
    """Kleine Merkliste der Oberfläche (letzter Ordner, letzte Serie) in data/ui_state.json."""
    try:
        return json.loads(MERKER_DATEI.read_text(encoding="utf-8"))
    except Exception:
        return {}


def merker_schreiben(**werte):
    e = merker_lesen()
    e.update(werte)
    try:
        MERKER_DATEI.parent.mkdir(parents=True, exist_ok=True)
        MERKER_DATEI.write_text(json.dumps(e, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


# --------------------------------------------------------------------------- #
#  Aktionen
# --------------------------------------------------------------------------- #

BILD = "https://image.tmdb.org/t/p/w185"


def serie_suchen(q):
    q = q.strip()
    m = re.search(r"(tt\d{5,10})", q)
    if m:  # IMDb-ID oder IMDb-Link
        d = Z.tmdb_noetig()._get(f"/find/{m.group(1)}", external_source="imdb_id")
        treffer = d.get("tv_results", [])
    else:
        treffer = Z.tmdb_noetig()._get("/search/tv", query=q).get("results", [])
    return [{
        "id": t["id"], "name": t.get("name"), "original": t.get("original_name"),
        "jahr": (t.get("first_air_date") or "")[:4],
        "bild": BILD + t["poster_path"] if t.get("poster_path") else None,
        "inhalt": (t.get("overview") or "")[:220],
    } for t in treffer[:12]]


def serie_details(tmdb_id):
    d = Z.tmdb_noetig()._get(f"/tv/{tmdb_id}")
    imdb_id, _ = Z.tmdb_noetig().externe_ids(tmdb_id)
    Z.serie = {"id": tmdb_id, "name": d.get("name"), "imdb_id": imdb_id}
    return {
        "id": tmdb_id, "name": d.get("name"), "jahr": (d.get("first_air_date") or "")[:4],
        "bild": BILD + d["poster_path"] if d.get("poster_path") else None,
        "imdb": f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
        "staffeln": sorted(({"nr": s["season_number"], "name": s.get("name"),
                             "folgen": s.get("episode_count", 0)}
                            for s in d.get("seasons", []) if s.get("episode_count")),
                           key=lambda x: (x["nr"] == 0, x["nr"])),  # 1, 2, 3 …, Specials am Ende
    }


def staffel_details(tmdb_id, nr):
    d = Z.tmdb_noetig()._get(f"/tv/{tmdb_id}/season/{nr}")
    folgen = {e["episode_number"]: {"titel": e.get("name") or f"Episode {e['episode_number']}",
                                    "datum": e.get("air_date"), "imdb": None}
              for e in d.get("episodes", [])}

    def imdb_holen(ep):
        try:
            x = Z.tmdb_noetig()._get(f"/tv/{tmdb_id}/season/{nr}/episode/{ep}/external_ids")
            return ep, x.get("imdb_id")
        except Exception:
            return ep, None

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for ep, imdb in pool.map(imdb_holen, list(folgen)):
            folgen[ep]["imdb"] = f"https://www.imdb.com/title/{imdb}/" if imdb else None
    Z.staffel = nr
    Z.episoden = folgen
    Z.laufzeit = su.laufzeit_aus_tmdb(d.get("episodes", []))
    return {"nr": nr, "laufzeit": Z.laufzeit,
            "folgen": [{"nr": k, **v} for k, v in sorted(folgen.items())]}


def ordner_info(pfad):
    p = Path(pfad)
    if not p.is_dir():
        return {"ok": False, "fehler": L("Ordner nicht gefunden oder nicht erreichbar", "Folder not found or not reachable")}
    dateien = su.mkv_dateien(p)
    Z.ordner = p
    merker_schreiben(letzter_ordner=str(p))
    unter = {}
    for d in dateien:
        teil = d.parent.relative_to(p).as_posix()
        unter[teil] = unter.get(teil, 0) + 1
    return {"ok": True, "pfad": str(p), "anzahl": len(dateien),
            "dateien": [su.relativ(p, d) for d in dateien],
            "unterordner": [{"name": k if k != "." else "(Hauptordner)", "anzahl": v}
                            for k, v in sorted(unter.items(), key=lambda x: su.natuerlich(x[0]))],
            "extras_vorhanden": (p / su.EXTRAS_ORDNER).is_dir(),
            "staffel_vorschlag": su.staffel_aus_ordner(p),
            "serie_vorschlag": p.parent.name if su.staffel_aus_ordner(p) else p.name,
            "log_vorhanden": su.undo_log(p) is not None}


def ordner_dialog(titel=None, start=None):
    """Öffnet den Windows-Ordnerdialog (läuft auf diesem PC)."""
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    start = start or merker_lesen().get("letzter_ordner") or str(Path.home())
    pfad = filedialog.askdirectory(parent=root, initialdir=start,
                                   title=titel or L("Ordner mit den MKV-Dateien wählen", "Choose the folder with the MKV files"))
    root.destroy()
    return pfad or None


def scan_starten(tmdb_id, staffel, ordner):
    with Z.lock:
        if Z.scan.get("laeuft") or P.status.get("laeuft"):
            raise RuntimeError(L("Es läuft schon ein Scan oder eine Prüfung.", "A scan or check is already running."))
        Z.scan = {"laeuft": True, "schritt": L("Starte …", "Starting …"), "i": 0, "n": 0, "datei": "",
                  "zeilen": [], "fehler": None, "fertig": False, "start": time.time()}
    sprache = getattr(_SPRACHE, "wert", "de")
    threading.Thread(target=_scan, args=(tmdb_id, staffel, Path(ordner), sprache), daemon=True).start()


def _scan(tmdb_id, staffel, ordner, sprache="de"):
    _SPRACHE.wert = sprache
    original_info = su.info

    def info_mit_anzeige(text=""):
        original_info(text)
        with Z.lock:
            Z.scan["zeilen"] = (Z.scan["zeilen"] + [str(text)])[-300:]

    su.info = info_mit_anzeige
    uhr = su.Stoppuhr()
    with Z.lock:
        Z.scan["uhr"] = uhr
    try:
        su.protokoll_starten(f"Oberfläche: TMDB {tmdb_id}, Staffel {staffel}, {ordner}")
        uhr.schritt("tmdb")
        Z.laden()
        if not Z.serie or Z.serie["id"] != tmdb_id:
            serie_details(tmdb_id)
        if Z.staffel != staffel or not Z.episoden:
            staffel_details(tmdb_id, staffel)
        episoden = {k: v["titel"] for k, v in Z.episoden.items()}
        dateien = su.mkv_dateien(ordner)
        if not dateien:
            raise RuntimeError(L("Keine MKV-Dateien im Ordner.", "No MKV files in this folder."))
        Z.scan["schritt"] = L("Lade Vergleichs-Untertitel …", "Loading reference subtitles …")
        uhr.schritt("untertitel")
        referenzen, cache = su.untertitel_besorgen(Z.cfg, Z.tmdb_noetig(), tmdb_id, Z.serie["name"],
                                                    staffel, episoden)
        if not referenzen:
            raise RuntimeError(L("Keine Vergleichs-Untertitel gefunden (API-Schlüssel prüfen).",
                                 "No reference subtitles found (check your API keys)."))

        def fortschritt(i, n, name):
            with Z.lock:
                Z.scan.update(i=i, n=n, datei=name, schritt=L("Lese Untertitel aus den MKVs …", "Reading subtitles from the MKVs …"))

        ergebnisse = su.analysieren(Z.cfg, dateien, episoden, referenzen, fortschritt=fortschritt,
                                    laufzeit=getattr(Z, "laufzeit", None), phase=uhr.schritt)
        uhr.ende()
        Z.ergebnisse = ergebnisse
        Z.ordner = ordner
        with Z.lock:
            Z.scan.update(fertig=True, schritt=L("Fertig", "Done"), dauer=time.time() - Z.scan["start"],
                          referenzen=len(referenzen))
        os_kontingent_abfragen()
    except BaseException as e:  # auch sys.exit aus dem Programmkern abfangen
        su.log(traceback.format_exc())
        with Z.lock:
            Z.scan.update(fehler=str(e) or e.__class__.__name__, schritt=L("Fehler", "Error"))
    finally:
        uhr.ende()
        su.info = original_info
        with Z.lock:
            Z.scan["laeuft"] = False


def extras_info():
    """Für die Vorschau der Extras-Namen in der Oberfläche."""
    cfg = Z.cfg or su.lade_config(beenden=False)
    muster = cfg.get("allgemein", "extras_name", fallback=su.EXTRAS_MUSTER) or su.EXTRAS_MUSTER
    return {"extras_muster": muster,
            "extras_start": su.extras_startnummer(Z.ordner, muster, Z.staffel) if Z.ordner else 1}


def ergebnisse_json():
    if not Z.ergebnisse:
        return []
    aus = []
    for e in Z.ergebnisse:
        aus.append({
            "datei": su.relativ(Z.ordner, e["datei"]), "ep": e["ep"], "vorschlag": e["vorschlag"],
            "extra_vorschlag": su.ist_extra_vorschlag(e),
            "hinweis_art": ("playall" if "Alle abspielen" in e["hinweis"] else
                            "kurz" if e["hinweis"].startswith("übersprungen") else
                            "keine_untertitel" if "gar keine Untertitel" in e["hinweis"] else
                            "fehler" if e["hinweis"] else ""),
            "status": e["status"], "score": round(e["score"], 4), "abstand": round(e["abstand"], 4),
            "quelle": e["quelle"], "hinweis": e["hinweis"], "dauer": round(e["dauer"], 1), "zeit": e.get("zeit", 0),
            "top": [[ep, round(v, 4)] for ep, v in e["top"]],
        })
    return aus


def _datei_im_ordner(name):
    """Nur Dateien aus dem gewählten Ordner zulassen."""
    if not Z.ordner:
        raise RuntimeError(L("Kein Ordner gewählt.", "No folder selected."))
    p = Z.ordner / name
    basis = Z.ordner.resolve()
    if basis not in p.resolve().parents or not p.is_file():
        raise RuntimeError(L("Datei nicht gefunden: ", "File not found: ") + name)
    return p


def abspielen(name):
    _starte_player(_datei_im_ordner(name))


def _starte_player(p):
    player = Z.cfg.get("allgemein", "player", fallback="").strip() if Z.cfg else ""
    if player:
        subprocess.Popen([player, str(p)])
    elif sys.platform == "win32":
        os.startfile(str(p))  # Standardprogramm (bei dir VLC)
    else:
        subprocess.Popen(["xdg-open", str(p)])


def umbenennen(zuordnung, in_staffelordner=True):
    """zuordnung: [{datei, ep}] – ep: Folgennummer, 'extras' oder leer (nicht anfassen)."""
    if not Z.serie or not Z.episoden or Z.staffel is None:
        raise RuntimeError(L("Erst Serie, Staffel und Scan.", "Choose series and season and scan first."))
    eps = [z["ep"] for z in zuordnung if z.get("ep") and z["ep"] != "extras"]
    if len(eps) != len(set(eps)):
        raise RuntimeError(L("Eine Folge ist mehreren Dateien zugeordnet – bitte korrigieren.",
                             "An episode is assigned to more than one file – please fix that."))
    titel = {k: v["titel"] for k, v in Z.episoden.items()}
    muster = extras_info()["extras_muster"]
    extras = [_datei_im_ordner(z["datei"]) for z in zuordnung if z.get("ep") == "extras"]
    nummern = su.extras_nummerieren(Z.ordner, extras, muster, Z.staffel)
    plan = []
    for z in zuordnung:
        aktion = z.get("ep")
        if not aktion:
            continue
        if aktion != "extras" and int(aktion) not in Z.episoden:
            raise RuntimeError(L("Unbekannte Folge ", "Unknown episode ") + f"E{int(aktion):02d}")
        d = _datei_im_ordner(z["datei"])
        plan.append((d, su.ziel_relativ(Z.ordner, d, aktion, Z.serie["name"], Z.staffel, titel,
                                        in_staffelordner, extra_nr=nummern.get(d), extras_muster=muster)))
    su.protokoll_starten(f"Oberfläche: umbenennen in {Z.ordner}")
    erledigt = su.umbenennen_ausfuehren(Z.ordner, plan)
    _namen_umstellen(dict(erledigt))
    return erledigt


def _namen_umstellen(zuordnung_alt_neu):
    for e in Z.ergebnisse:
        rel = su.relativ(Z.ordner, e["datei"])
        if rel in zuordnung_alt_neu:
            e["datei"] = Z.ordner / zuordnung_alt_neu[rel]


def rueckgaengig():
    if not Z.ordner:
        raise RuntimeError(L("Kein Ordner gewählt.", "No folder selected."))
    log = su.undo_log(Z.ordner)
    if not log:
        raise RuntimeError(L("Keine Umbenennung zum Rückgängigmachen gefunden.", "Nothing to undo in this folder."))
    import csv
    with open(log, newline="", encoding="utf-8") as f:
        zeilen = list(csv.DictReader(f, delimiter=";"))
    su.rueckgaengig(Z.ordner)
    _namen_umstellen({z["neu"]: z["alt"] for z in zeilen})
    return len(zeilen)


def os_kontingent_abfragen():
    """Fragt bei OpenSubtitles ab, wie viele Downloads heute noch übrig sind (kostet keinen Download)."""
    cfg = Z.cfg or su.lade_config(beenden=False)
    key = cfg.get("opensubtitles", "api_key", fallback="").strip()
    user = cfg.get("opensubtitles", "username", fallback="").strip()
    pw = cfg.get("opensubtitles", "password", fallback="").strip()
    if not (key and user and pw):
        return None
    s = requests.Session()
    s.headers.update({"Api-Key": key, "User-Agent": su.USER_AGENT, "Accept": "application/json"})
    try:
        if not Z.os_token:
            r = s.post(su.OpenSubtitles.BASIS + "/login", json={"username": user, "password": pw},
                       timeout=20)
            if not r.ok:
                return None
            Z.os_token = r.json().get("token")
        s.headers["Authorization"] = f"Bearer {Z.os_token}"
        r = s.get(su.OpenSubtitles.BASIS + "/infos/user", timeout=20)
        if r.status_code == 401:
            Z.os_token = None
            return None
        if r.ok:
            ZAEHLER.os_info = r.json().get("data", {})
            return ZAEHLER.os_info
    except Exception:
        return None


# --------------------------------------------------------------------------- #
#  Prüfen: schon sortierte Serien kontrollieren
# --------------------------------------------------------------------------- #

class Pruefzustand:
    def __init__(self):
        self.status = {"laeuft": False}
        self.ordner = None      # Serienordner
        self.serie = None       # {id, name, imdb}
        self.bericht = None
        self.abbruch = False


P = Pruefzustand()


def pruef_ordner_info(pfad):
    """Serienordner einlesen: welche Staffeln mit wie vielen Folgen-Dateien."""
    p = Path(pfad)
    if not p.is_dir():
        return {"ok": False, "fehler": L("Ordner nicht gefunden oder nicht erreichbar", "Folder not found or not reachable")}
    gruppen, ohne = su.serie_dateien(p)
    if not gruppen and su.staffel_aus_ordner(p) is not None and p.parent != p:
        hinweis = "staffelordner"   # vermutlich einen Staffelordner statt des Serienordners gewählt
    else:
        hinweis = None
    P.ordner = p
    merker_schreiben(letzter_pruef_ordner=str(p))
    name = p.name
    if su.staffel_aus_ordner(p) is not None and gruppen and len(gruppen) == 1:
        name = p.parent.name    # nur ein Staffelordner gewählt -> Serienname vom Elternordner
    return {"ok": True, "pfad": str(p),
            "staffeln": [{"nr": s, "anzahl": len(v)} for s, v in sorted(gruppen.items(), key=lambda x: (x[0] == 0, x[0]))],
            "anzahl": sum(len(v) for v in gruppen.values()),
            "ohne_nummer": [su.relativ(p, d) for d in ohne][:200], "ohne_anzahl": len(ohne),
            "letzte_serie": (lambda v: {"id": v["tmdb_id"], "name": v["serie"]} if v and v.get("tmdb_id") else None)(
                su.verlauf_lesen().get(su._ausnahmen_schluessel(p))),
            "serie_vorschlag": re.sub(r"\s*[\(\[]\d{4}[\)\]]\s*$", "", name), "hinweis": hinweis,
            "log_vorhanden": su.undo_log(p) is not None}


def pruefung_starten(tmdb_id, ordner, staffeln):
    with Z.lock:
        if Z.scan.get("laeuft") or P.status.get("laeuft"):
            raise RuntimeError(L("Es läuft schon ein Scan oder eine Prüfung.", "A scan or check is already running."))
        P.status = {"laeuft": True, "schritt": L("Starte …", "Starting …"), "i": 0, "n": 0, "datei": "",
                    "zeilen": [], "fehler": None, "fertig": False, "start": time.time()}
        P.abbruch = False
    sprache = getattr(_SPRACHE, "wert", "de")
    threading.Thread(target=_pruefung, args=(tmdb_id, Path(ordner), staffeln, sprache), daemon=True).start()


def _pruefung(tmdb_id, ordner, staffeln, sprache="de"):
    _SPRACHE.wert = sprache
    original_info = su.info

    def info_mit_anzeige(text=""):
        original_info(text)
        with Z.lock:
            P.status["zeilen"] = (P.status["zeilen"] + [str(text)])[-300:]

    su.info = info_mit_anzeige
    try:
        su.protokoll_starten(f"Oberfläche: Prüfen TMDB {tmdb_id}, {ordner}, Staffeln {staffeln}")
        Z.laden()
        tmdb = Z.tmdb_noetig()
        d = tmdb._get(f"/tv/{tmdb_id}")
        imdb_id, _ = tmdb.externe_ids(tmdb_id)
        P.serie = {"id": tmdb_id, "name": d.get("name"),
                   "imdb": f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None}

        def fortschritt(i, n, name):
            with Z.lock:
                P.status.update(i=i, n=n, datei=name, schritt=L("Prüfe …", "Checking …"))

        bericht = su.serie_pruefen(Z.cfg, tmdb, tmdb_id, P.serie["name"], ordner, staffeln=staffeln,
                                   fortschritt=fortschritt, abbrechen=lambda: P.abbruch)
        P.bericht, P.ordner = bericht, ordner
        try:
            su.pruefung_merken(ordner, P.serie["name"], tmdb_id, bericht)   # Bibliothek + fehlende Folgen
        except Exception:
            su.log(traceback.format_exc())
        with Z.lock:
            P.status.update(fertig=True, schritt=L("Abgebrochen", "Cancelled") if bericht["abgebrochen"]
                            else L("Fertig", "Done"), dauer=time.time() - P.status["start"])
        os_kontingent_abfragen()
    except BaseException as e:  # auch sys.exit aus dem Programmkern abfangen
        su.log(traceback.format_exc())
        with Z.lock:
            P.status.update(fehler=str(e) or e.__class__.__name__, schritt=L("Fehler", "Error"))
    finally:
        su.info = original_info
        with Z.lock:
            P.status["laeuft"] = False


def pruef_bericht_json():
    b = P.bericht
    if not b:
        return None
    rel = lambda d: su.relativ(P.ordner, d)
    staffeln = []
    for st in b["staffeln"]:
        titel = st["titel"]
        dateien = []
        for e in st["dateien"]:
            dateien.append({
                "datei": rel(e["datei"]), "staffel": e["staffel"], "name_folgen": e["name_folgen"],
                "name_titel": [titel.get(f) for f in e["name_folgen"]],
                "status": e["status"], "ist": e["ist"], "ist_titel": titel.get(e["ist"]) if e["ist"] else None,
                "score_name": round(e["score_name"], 4), "score_ist": round(e["score_ist"], 4),
                "abstand": round(e["abstand"], 4), "top": [[ep, round(v, 4), titel.get(ep)] for ep, v in e["top"]],
                "quelle": e["quelle"], "hinweis": e["hinweis"], "dauer": round(e["dauer"], 1), "zeit": e["zeit"],
                "laenge": e["laenge"], "titel_abweichung": e["titel_abweichung"],
                "nicht_bei_tmdb": e["nicht_bei_tmdb"], "ohne_vergleich": e["ohne_vergleich"],
                "keine_untertitel": e["keine_untertitel"], "doppelt_mit": e["doppelt_mit"],
                "vertauscht_mit": e["vertauscht_mit"], "inhalt_schon_da": e["inhalt_schon_da"],
                "vorschlag": e["vorschlag"], "korrigiert": e.get("korrigiert", False),
                "zaehlung": e.get("zaehlung"), "ausnahme": e.get("ausnahme", False),
                "status_vorher": e.get("status_vorher"), "aussortiert": e.get("aussortiert", False),
                "geloescht": e.get("geloescht", False),
            })
        staffeln.append({"staffel": st["staffel"], "folgen": st["folgen"], "referenzen": st["referenzen"],
                         "extra_referenzen": st.get("extra_referenzen", []),
                         "in_doppel": [[f, titel.get(f), d] for f, d in sorted(st.get("in_doppel", {}).items())],
                         "fehler": st["fehler"], "fehlend": [[f, titel.get(f)] for f in st["fehlend"]],
                         "dateien": dateien})
    return {"serie": P.serie, "ordner": str(P.ordner), "abgebrochen": b["abgebrochen"], "staffeln": staffeln,
            "ohne_nummer": [rel(d) for d in b["ohne_nummer"]][:200], "ohne_anzahl": len(b["ohne_nummer"]),
            "log_vorhanden": su.undo_log(P.ordner) is not None}


def _pruef_eintraege():
    return [e for st in (P.bericht or {}).get("staffeln", []) for e in st["dateien"]]


def pruef_korrigieren(dateien):
    """Benennt die ausgewählten Dateien nach dem Vorschlag der Prüfung um (rückgängig machbar)."""
    if not P.bericht:
        raise RuntimeError(L("Erst prüfen.", "Run a check first."))
    if P.status.get("laeuft") or Z.scan.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Prüfung fertig ist.", "Please wait until the check has finished."))
    auswahl = set(dateien or [])
    plan, eintraege = [], []
    for e in _pruef_eintraege():
        if su.relativ(P.ordner, e["datei"]) in auswahl and e["vorschlag"] and not e.get("korrigiert"):
            plan.append((e["datei"], e["vorschlag"]))
            eintraege.append(e)
    if not plan:
        raise RuntimeError(L("Nichts ausgewählt.", "Nothing selected."))
    su.protokoll_starten(f"Oberfläche: Prüfen – korrigieren in {P.ordner}")
    erledigt = su.umbenennen_ausfuehren(P.ordner, plan)
    neu = dict(erledigt)
    for e in eintraege:
        alt = su.relativ(P.ordner, e["datei"])
        if alt in neu:
            e["vor_korrektur"] = {k: v for k, v in e.items() if k != "vor_korrektur"}
            e.update(datei=P.ordner / neu[alt], korrigiert=True, name_folgen=[e["ist"]], status="ok",
                     vorschlag=None, titel_abweichung=False)
    return erledigt


def pruef_rueckgaengig():
    if not P.ordner:
        raise RuntimeError(L("Kein Ordner gewählt.", "No folder selected."))
    log = su.undo_log(P.ordner)
    if not log:
        raise RuntimeError(L("Keine Umbenennung zum Rückgängigmachen gefunden.", "Nothing to undo in this folder."))
    import csv
    with open(log, newline="", encoding="utf-8") as f:
        zeilen = list(csv.DictReader(f, delimiter=";"))
    su.rueckgaengig(P.ordner)
    zurueck = {z["neu"]: z["alt"] for z in zeilen}
    # Einträge mit gespeichertem Zustand vor der Korrektur wiederherstellen
    for st in (P.bericht or {}).get("staffeln", []):
        for i, e in enumerate(st["dateien"]):
            if e.get("vor_korrektur") and su.relativ(P.ordner, e["datei"]) in zurueck:
                st["dateien"][i] = e["vor_korrektur"]
    return len(zeilen)


def pruef_ausfuehren(korrigieren, aussortieren):
    """„Fertig“: alle angehakten Korrekturen und Aussortierungen in einem Durchgang (ein Rückgängig)."""
    if not P.bericht:
        raise RuntimeError(L("Erst prüfen.", "Run a check first."))
    if P.status.get("laeuft") or Z.scan.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Prüfung fertig ist.", "Please wait until the check has finished."))
    korr, weg = set(korrigieren or []), set(aussortieren or [])
    plan, art = [], {}
    for e in _pruef_eintraege():
        rel = su.relativ(P.ordner, e["datei"])
        if e.get("korrigiert") or e.get("aussortiert"):
            continue
        if rel in weg:
            plan.append((e["datei"], f"{su.AUSSORTIERT_ORDNER}/{rel}"))
            art[rel] = (e, "weg")
        elif rel in korr and e["vorschlag"]:
            plan.append((e["datei"], e["vorschlag"]))
            art[rel] = (e, "korr")
    if not plan:
        raise RuntimeError(L("Nichts angehakt.", "Nothing ticked."))
    su.protokoll_starten(f"Oberfläche: Prüfen – Fertig in {P.ordner}")
    neu = dict(su.umbenennen_ausfuehren(P.ordner, plan))
    su.ignore_anlegen(P.ordner)
    n_korr = n_weg = 0
    for rel, (e, was) in art.items():
        if rel not in neu:
            continue
        e["vor_korrektur"] = {k: v for k, v in e.items() if k != "vor_korrektur"}
        if was == "weg":
            e.update(datei=P.ordner / neu[rel], aussortiert=True, vorschlag=None)
            n_weg += 1
        else:
            e.update(datei=P.ordner / neu[rel], korrigiert=True, name_folgen=[e["ist"]], status="ok",
                     vorschlag=None, titel_abweichung=False)
            n_korr += 1
    return n_korr, n_weg


def pruef_aussortiert_liste():
    if not P.ordner:
        return {"dateien": [], "bytes": 0}
    liste = su.aussortierte_dateien(P.ordner)
    return {"dateien": [{"datei": r, "bytes": b} for r, b in liste], "bytes": sum(b for _, b in liste)}


def pruef_aussortiert_loeschen(dateien):
    """Löscht die (vorher angezeigten) Dateien in _aussortiert endgültig."""
    if not P.ordner:
        raise RuntimeError(L("Kein Ordner gewählt.", "No folder selected."))
    if P.status.get("laeuft") or Z.scan.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Prüfung fertig ist.", "Please wait until the check has finished."))
    su.protokoll_starten(f"Oberfläche: Prüfen – aussortierte Dateien löschen in {P.ordner}")
    n, b = su.aussortierte_loeschen(P.ordner, dateien or [])
    weg = set(dateien or [])
    for e in _pruef_eintraege():
        if e.get("aussortiert") and su.relativ(P.ordner, e["datei"]) in weg and not e["datei"].exists():
            e.update(geloescht=True, vor_korrektur=None)
    return n, b


def pruef_aussortieren(dateien):
    """Doppelte Dateien nach <Serienordner>/_aussortiert/ verschieben (rückgängig machbar)."""
    if not P.bericht:
        raise RuntimeError(L("Erst prüfen.", "Run a check first."))
    if P.status.get("laeuft") or Z.scan.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Prüfung fertig ist.", "Please wait until the check has finished."))
    auswahl = set(dateien or [])
    eintraege = [e for e in _pruef_eintraege() if su.relativ(P.ordner, e["datei"]) in auswahl
                 and not e.get("aussortiert") and not e.get("korrigiert")]
    if not eintraege:
        raise RuntimeError(L("Nichts ausgewählt.", "Nothing selected."))
    su.protokoll_starten(f"Oberfläche: Prüfen – aussortieren in {P.ordner}")
    neu = dict(su.aussortieren(P.ordner, [e["datei"] for e in eintraege]))
    for e in eintraege:
        alt = su.relativ(P.ordner, e["datei"])
        if alt in neu:
            e["vor_korrektur"] = {k: v for k, v in e.items() if k != "vor_korrektur"}
            e.update(datei=P.ordner / neu[alt], aussortiert=True, vorschlag=None)
    return len(neu)


def pruef_ausnahme(name, an=True):
    """„Passt so“: Datei als korrekt merken (data/check_exceptions.json) bzw. wieder aufheben."""
    if not P.bericht:
        raise RuntimeError(L("Erst prüfen.", "Run a check first."))
    for e in _pruef_eintraege():
        if su.relativ(P.ordner, e["datei"]) != name:
            continue
        su.ausnahme_setzen(P.ordner, name, e["datei"], an)
        if an and not e.get("ausnahme"):
            e.update(ausnahme=True, status_vorher=e["status"], status="ok")
        elif not an and e.get("ausnahme"):
            e.update(ausnahme=False, status=e.get("status_vorher") or "unsicher", status_vorher=None)
        return
    raise RuntimeError(L("Datei nicht gefunden: ", "File not found: ") + name)


# --------------------------------------------------------------------------- #
#  Bibliothek
# --------------------------------------------------------------------------- #

def bibliothek_wurzeln():
    return [w for w in merker_lesen().get("bibliothek", []) if w]


def bibliothek_json():
    wurzeln = bibliothek_wurzeln()
    verlauf = su.verlauf_lesen()
    serien = su.bibliothek_scannen(wurzeln)
    for s in serien:
        s["pruefung"] = verlauf.get(su._ausnahmen_schluessel(s["pfad"]))
    return {"wurzeln": wurzeln, "serien": serien}


def bibliothek_wurzel(pfad, entfernen=False):
    wurzeln = bibliothek_wurzeln()
    if entfernen:
        wurzeln = [w for w in wurzeln if w != pfad]
    else:
        if not Path(pfad).is_dir():
            raise RuntimeError(L("Ordner nicht gefunden oder nicht erreichbar", "Folder not found or not reachable"))
        if pfad not in wurzeln:
            wurzeln.append(pfad)
    merker_schreiben(bibliothek=wurzeln)
    return wurzeln


def ordner_oeffnen(pfad):
    """Öffnet einen Ordner im Explorer – nur innerhalb der Bibliothek oder des geprüften Ordners."""
    p = Path(pfad)
    erlaubt = [Path(w).resolve() for w in bibliothek_wurzeln()] + ([P.ordner.resolve()] if P.ordner else []) \
        + ([Z.ordner.resolve()] if Z.ordner else [])
    r = p.resolve()
    if not p.is_dir() or not any(r == w or w in r.parents for w in erlaubt):
        raise RuntimeError(L("Ordner nicht gefunden: ", "Folder not found: ") + str(pfad))
    if sys.platform == "win32":
        os.startfile(str(p))
    else:
        subprocess.Popen(["xdg-open", str(p)])


def pruef_abspielen(name):
    if not P.ordner:
        raise RuntimeError(L("Kein Ordner gewählt.", "No folder selected."))
    p = P.ordner / name
    if P.ordner.resolve() not in p.resolve().parents or not p.is_file():
        raise RuntimeError(L("Datei nicht gefunden: ", "File not found: ") + name)
    _starte_player(p)


# --------------------------------------------------------------------------- #
#  Einstellungen, Verbindungstests, Setup-Prüfung
# --------------------------------------------------------------------------- #

VORLAGE_STANDARD = {}


def vorlage_felder():
    """[(abschnitt, feld, kommentar)] in der Reihenfolge der config-Vorlage.
    Merkt sich nebenbei die Standardwerte der Vorlage (für Felder, die in einer älteren config.ini fehlen)."""
    felder, abschnitt, kommentar = [], None, []
    for zeile in su.CONFIG_VORLAGE.splitlines():
        m_ab = re.match(r"^\[(\w+)\]", zeile)
        m_feld = re.match(r"^(\w+)\s*=", zeile)
        if m_ab:
            abschnitt, kommentar = m_ab.group(1), []
        elif zeile.startswith("#"):
            kommentar.append(zeile.lstrip("# ").strip())
        elif m_feld and abschnitt:
            felder.append((abschnitt, m_feld.group(1), " ".join(kommentar)))
            VORLAGE_STANDARD[(abschnitt, m_feld.group(1))] = zeile.split("=", 1)[1].strip()
            kommentar = []
    return felder


def einstellungen_lesen_fuer_anzeige():
    roh = su.configparser.ConfigParser(interpolation=None)
    if su.CONFIG_DATEI.exists():
        roh.read(su.CONFIG_DATEI, encoding="utf-8")
    cfg = su.lade_config(beenden=False)
    aus = {}
    for abschnitt, feld, kommentar in vorlage_felder():
        wert = cfg.get(abschnitt, feld, fallback=VORLAGE_STANDARD.get((abschnitt, feld), ""))
        eintrag = {"kommentar": kommentar}
        if (abschnitt, feld) in su.GEHEIME_FELDER:
            eintrag.update(geheim=True, gesetzt=bool(wert),
                           ende=(wert[-4:] if feld != "password" and len(wert) > 8 else ""),
                           verschluesselt=roh.get(abschnitt, feld, fallback="").startswith(su.DPAPI_PREFIX),
                           anzeige=wert if feld == "username" else None)
        else:
            eintrag["wert"] = wert
        aus.setdefault(abschnitt, {})[feld] = eintrag
    return {"felder": aus, "windows": sys.platform == "win32", "datei": str(su.CONFIG_DATEI),
            "nicht_entschluesselbar": sorted(su.NICHT_ENTSCHLUESSELBAR)}


def einstellungen_speichern(werte):
    erlaubt = {(a, f) for a, f, _ in vorlage_felder()}
    sauber = {}
    for abschnitt, felder in (werte or {}).items():
        for feld, wert in felder.items():
            if (abschnitt, feld) in erlaubt and wert is not None:
                sauber.setdefault(abschnitt, {})[feld] = str(wert).replace("\n", " ").strip()
    alt = su.lade_config(beenden=False)
    verschl = sauber.get("allgemein", {}).get("verschluesseln",
                                               alt.get("allgemein", "verschluesseln", fallback="ja"))
    su.config_schreiben(sauber, verschluesseln=str(verschl).lower() in ("ja", "yes", "1", "true"))
    Z.laden()
    threading.Thread(target=os_kontingent_abfragen, daemon=True).start()
    return einstellungen_lesen_fuer_anzeige()


def verbindung_testen(dienst, werte):
    """Testet einen Dienst mit den eingegebenen (noch ungespeicherten) oder gespeicherten Werten.
    Lädt dabei nie einen Untertitel herunter – verbraucht also kein Download-Kontingent."""
    cfg = su.lade_config(beenden=False)

    def w(abschnitt, feld):
        v = (werte or {}).get(abschnitt, {}).get(feld)
        return (v if v not in (None, "") else cfg.get(abschnitt, feld, fallback="")).strip()

    try:
        if dienst == "tmdb":
            if not w("tmdb", "api_key"):
                return False, L("Kein Schlüssel eingetragen.", "No key entered.")
            t = su.Tmdb(w("tmdb", "api_key"), "en-US")
            d = t._get("/tv/1418")
            return True, L("Verbindung ok – Testabfrage: ", "Connection ok – test query: ") + f"“{d.get('name')}”"
        if dienst == "subdl":
            if not w("subdl", "api_key"):
                return False, L("Kein Schlüssel eingetragen.", "No key entered.")
            r = requests.get("https://api.subdl.com/api/v1/subtitles", timeout=20,
                             params={"api_key": w("subdl", "api_key"), "film_name": "Inception",
                                     "type": "movie", "languages": "EN"})
            j = r.json()
            return (True, L("Schlüssel ok – Suche funktioniert", "Key ok – search works")) if j.get("status") else \
                (False, L("SubDL meldet: ", "SubDL says: ") + str(j.get('error') or r.status_code))
        if dienst == "subsource":
            if not w("subsource", "api_key"):
                return False, L("Kein Schlüssel eingetragen.", "No key entered.")
            r = requests.get("https://api.subsource.net/api/v1/movies/search", timeout=20,
                             headers={"User-Agent": su.USER_AGENT},
                             params={"api_key": w("subsource", "api_key"), "searchType": "text",
                                     "q": "inception"})
            if r.status_code in (401, 403):
                return False, L("Schlüssel ungültig (SubSource lehnt ab)", "Invalid key (rejected by SubSource)")
            if not r.ok:
                return False, L("SubSource antwortet mit Fehler ", "SubSource returned error ") + str(r.status_code)
            return True, L("Schlüssel ok – Suche funktioniert", "Key ok – search works")
        if dienst == "opensubtitles":
            key = w("opensubtitles", "api_key")
            if not key:
                return False, L("Kein API-Key eingetragen.", "No API key entered.")
            sess = requests.Session()
            sess.headers.update({"Api-Key": key, "User-Agent": su.USER_AGENT, "Accept": "application/json"})
            user, pw = w("opensubtitles", "username"), w("opensubtitles", "password")
            if not (user and pw):
                r = sess.get(su.OpenSubtitles.BASIS + "/infos/formats", timeout=20)
                return (True, L("API-Key ok – ohne Login nur 5 Downloads am Tag", "API key ok – without login only 5 downloads per day")) if r.ok else \
                    (False, L("API-Key abgelehnt", "API key rejected") + f" ({r.status_code})")
            r = sess.post(su.OpenSubtitles.BASIS + "/login", json={"username": user, "password": pw}, timeout=20)
            if r.status_code == 401:
                return False, L("Benutzername oder Passwort falsch", "Wrong username or password")
            if r.status_code == 403:
                return False, L("API-Key abgelehnt", "API key rejected")
            if not r.ok:
                return False, L("Login fehlgeschlagen", "Login failed") + f" ({r.status_code}): {r.text[:120]}"
            sess.headers["Authorization"] = f"Bearer {r.json().get('token')}"
            info_r = sess.get(su.OpenSubtitles.BASIS + "/infos/user", timeout=20)
            d = info_r.json().get("data", {}) if info_r.ok else {}
            if d:
                ZAEHLER.os_info = d
            rest, erlaubt = d.get("remaining_downloads", "?"), d.get("allowed_downloads", "?")
            return True, L(f"Login ok – {rest} von {erlaubt} Downloads heute übrig",
                           f"Login ok – {rest} of {erlaubt} downloads left today")
        if dienst == "gestdown":
            r = requests.get("https://api.gestdown.info/shows/external/tvdb/80379", timeout=20,
                             headers={"User-Agent": su.USER_AGENT})
            return (True, L("Gestdown erreichbar (braucht keinen Schlüssel)", "Gestdown reachable (no key needed)")) if r.ok else \
                (False, L("Gestdown antwortet mit Fehler ", "Gestdown returned error ") + str(r.status_code))
        return False, L("Unbekannter Dienst", "Unknown service")
    except Exception as e:
        return False, L("Keine Verbindung: ", "No connection: ") + str(e)


def _version(befehl):
    try:
        r = subprocess.run(befehl, capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=15)
        return (r.stdout or r.stderr).strip().splitlines()[0][:80]
    except Exception:
        return None


def setup_pruefen():
    cfg = su.lade_config(beenden=False)
    a = lambda feld: cfg.get("allgemein", feld, fallback="").strip()
    nicht_gefunden = L("nicht gefunden", "not found")
    punkte = []

    def punkt(name, ok, details, link, befehl, wofuer, pflicht=True):
        punkte.append({"name": name, "ok": bool(ok), "details": details, "link": link, "befehl": befehl,
                       "wofuer": wofuer, "pflicht": pflicht})

    v = sys.version_info
    punkt("Python", v >= (3, 9), f"Version {v.major}.{v.minor}.{v.micro}",
          "https://www.python.org/downloads/", None, L("Führt das Programm aus", "Runs the program"))
    try:
        import PIL
        pakete, ok = f"requests {requests.__version__}, Pillow {PIL.__version__}", True
    except Exception:
        pakete, ok = L("fehlt", "missing"), False
    punkt(L("Python-Pakete", "Python packages"), ok, pakete, "https://pypi.org/project/requests/",
          "pip install -r requirements.txt", L("Internetzugriff und Bildbearbeitung", "Web access and image handling"))

    mkv = su.finde_programm_optional("mkvmerge", a("mkvtoolnix_ordner"))
    punkt("MKVToolNix", mkv, (_version([mkv, "--version"]) or mkv) if mkv else nicht_gefunden,
          "https://mkvtoolnix.download/downloads.html", "winget install MoritzBunkus.MKVToolNix",
          L("Liest Spuren und Untertitel aus den MKVs", "Reads tracks and subtitles from the MKVs"))

    tess = su.finde_programm_optional("tesseract", a("tesseract"))
    wofuer = L("Texterkennung der Bild-Untertitel", "Text recognition (OCR) of image subtitles")
    if tess:
        r = subprocess.run([tess, "--list-langs"], capture_output=True, text=True, errors="ignore")
        sp = su.SPRACHE_3.get(a("sprache") or "en", "eng")
        hat = sp in (r.stdout or "").split()
        punkt("Tesseract-OCR", hat, f"{_version([tess, '--version'])} · "
              + (L(f"Sprache „{sp}“ vorhanden", f"language “{sp}” installed") if hat else
                 L(f"Sprache „{sp}“ FEHLT – beim Installieren mit auswählen",
                   f"language “{sp}” MISSING – select it during installation")),
              "https://github.com/UB-Mannheim/tesseract/wiki", None, wofuer)
    else:
        punkt("Tesseract-OCR", False, nicht_gefunden, "https://github.com/UB-Mannheim/tesseract/wiki", None, wofuer)

    ff = su.finde_programm_optional("ffmpeg", a("ffmpeg"))
    punkt("ffmpeg", ff, (_version([ff, "-version"]) or ff) if ff else
          L("nicht gefunden – ohne ffmpeg wird immer die ganze Datei gelesen",
            "not found – without ffmpeg the whole file is always read"),
          "https://www.gyan.dev/ffmpeg/builds/", "winget install Gyan.FFmpeg",
          L("Schnell-Modus: liest nur die ersten Minuten", "Quick mode: reads only the first minutes"), pflicht=False)

    vlc = a("player") or next((str(p) for p in [Path(r"C:\Program Files\VideoLAN\VLC\vlc.exe"),
                                                 Path(r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe")]
                               if p.exists()), "")
    punkt(L("Video-Player (VLC)", "Video player (VLC)"), True,
          vlc or L("Standardprogramm für .mkv wird benutzt", "default app for .mkv is used"),
          "https://www.videolan.org/vlc/", "winget install VideoLAN.VLC",
          L("Für „▶ Abspielen“", "For “▶ Play”"), pflicht=False)
    return punkte


# --------------------------------------------------------------------------- #
#  Webserver
# --------------------------------------------------------------------------- #

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keine Zugriffsmeldungen im Fenster
        pass

    def _antwort(self, daten, status=200):
        roh = json.dumps(daten, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(roh)))
        self.end_headers()
        self.wfile.write(roh)

    def _fehler(self, e, status=400):
        self._antwort({"fehler": str(e)}, status)

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _sprache_setzen(self):
        _SPRACHE.wert = "en" if (self.headers.get("X-Sprache") or "").lower() == "en" else "de"

    def do_GET(self):
        self._sprache_setzen()
        if not self._host_ok():
            return self._fehler("nicht erlaubt", 403)
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                roh = HTML_DATEI.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(roh)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(roh)
            elif url.path.startswith("/assets/"):
                # Logo/Icons – nur einfache Dateinamen aus dem Ordner assets/
                name = url.path[len("/assets/"):]
                typen = {".png": "image/png", ".ico": "image/x-icon"}
                datei = su.SKRIPT_ORDNER / "assets" / name
                endung = datei.suffix.lower()
                if (not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or endung not in typen
                        or not datei.is_file()):
                    return self._fehler("nicht gefunden", 404)
                roh = datei.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", typen[endung])
                self.send_header("Content-Length", str(len(roh)))
                self.send_header("Cache-Control", "max-age=86400")
                self.end_headers()
                self.wfile.write(roh)
            elif url.path == "/api/start":
                e = merker_lesen()
                self._antwort({"letzter_ordner": e.get("letzter_ordner"),
                               "letzte_serie": e.get("letzte_serie"),
                               "version": su.VERSION,
                               "letzter_pruef_ordner": e.get("letzter_pruef_ordner"),
                               "letzte_pruef_serie": e.get("letzte_pruef_serie"),
                               "tmdb_fehlt": Z.tmdb is None,
                               "nicht_entschluesselbar": sorted(su.NICHT_ENTSCHLUESSELBAR)})
            elif url.path == "/api/suche":
                self._antwort(serie_suchen(q.get("q", "")))
            elif url.path == "/api/serie":
                d = serie_details(int(q["id"]))
                merker_schreiben(letzte_serie={"id": d["id"], "name": d["name"]})
                self._antwort(d)
            elif url.path == "/api/staffel":
                self._antwort(staffel_details(int(q["id"]), int(q["nr"])))
            elif url.path == "/api/ordner":
                self._antwort(ordner_info(q.get("pfad", "")))
            elif url.path == "/api/status":
                with Z.lock:
                    s = dict(Z.scan)
                uhr = s.pop("uhr", None)
                s["schritte"] = uhr.als_liste() if uhr else []
                s["jetzt"] = time.time()
                s["zeilen"] = s.get("zeilen", [])[-60:]
                if s.get("fertig"):
                    s.update(extras_info())
                if s.get("start"):
                    s["laufzeit"] = round(time.time() - s["start"], 1)
                s["ergebnisse"] = ergebnisse_json() if s.get("fertig") else []
                self._antwort(s)
            elif url.path == "/api/pruef_ordner":
                self._antwort(pruef_ordner_info(q.get("pfad", "")))
            elif url.path == "/api/bibliothek":
                self._antwort(bibliothek_json())
            elif url.path == "/api/bibliothek_tmdb":
                v = su.verlauf_lesen().get(su._ausnahmen_schluessel(q["pfad"])) or {}
                self._antwort(su.bibliothek_tmdb(Z.tmdb_noetig(), q["pfad"], q.get("name", ""), v.get("tmdb_id")))
            elif url.path == "/api/fehlend":
                self._antwort(su.fehlend_lesen())
            elif url.path == "/api/pruef_aussortiert":
                self._antwort(pruef_aussortiert_liste())
            elif url.path == "/api/pruef_status":
                with Z.lock:
                    s = {k: v for k, v in P.status.items()}
                s["zeilen"] = s.get("zeilen", [])[-60:]
                s["jetzt"] = time.time()
                if s.get("start"):
                    s["laufzeit"] = round((s.get("dauer") if not s.get("laeuft") and s.get("dauer") else
                                           time.time() - s["start"]), 1)
                s["bericht"] = pruef_bericht_json() if s.get("fertig") else None
                self._antwort(s)
            elif url.path == "/api/einstellungen":
                self._antwort(einstellungen_lesen_fuer_anzeige())
            elif url.path == "/api/setup":
                self._antwort(setup_pruefen())
            elif url.path == "/api/kontingent":
                if q.get("neu"):
                    os_kontingent_abfragen()
                self._antwort(ZAEHLER.stand())
            else:
                self._fehler(L("Diese Funktion kennt das laufende Programm nicht – bitte das schwarze Fenster schließen und start.bat neu starten.", "The running program does not know this function – please close the black window and run start.bat again."), 404)
        except Exception as e:
            su.log(traceback.format_exc())
            self._fehler(e)

    def do_POST(self):
        self._sprache_setzen()
        if not self._host_ok():
            return self._fehler("nicht erlaubt", 403)
        laenge = int(self.headers.get("Content-Length") or 0)
        try:
            daten = json.loads(self.rfile.read(laenge) or b"{}")
        except Exception:
            daten = {}
        try:
            if self.path == "/api/ordner_dialog":
                pfad = ordner_dialog()
                self._antwort(ordner_info(pfad) if pfad else {"ok": False, "abgebrochen": True})
            elif self.path == "/api/scan":
                scan_starten(int(daten["id"]), int(daten["staffel"]), daten["ordner"])
                self._antwort({"ok": True})
            elif self.path == "/api/abspielen":
                abspielen(daten["datei"])
                self._antwort({"ok": True})
            elif self.path == "/api/umbenennen":
                t0 = time.time()
                erledigt = umbenennen(daten["zuordnung"], daten.get("in_staffelordner", True))
                self._antwort({"ok": True, "anzahl": len(erledigt), "dauer": round(time.time() - t0, 2),
                               "ergebnisse": ergebnisse_json(), **extras_info()})
            elif self.path == "/api/rueckgaengig":
                t0 = time.time()
                n = rueckgaengig()
                self._antwort({"ok": True, "anzahl": n, "dauer": round(time.time() - t0, 2),
                               "ergebnisse": ergebnisse_json(), **extras_info()})
            elif self.path == "/api/pruef_ordner_dialog":
                pfad = ordner_dialog(L("Serienordner wählen (mit Season 1, Season 2 …)",
                                       "Choose the series folder (containing Season 1, Season 2 …)"),
                                     merker_lesen().get("letzter_pruef_ordner"))
                self._antwort(pruef_ordner_info(pfad) if pfad else {"ok": False, "abgebrochen": True})
            elif self.path == "/api/pruefen":
                staffeln = daten.get("staffeln")
                merker_schreiben(letzte_pruef_serie={"id": int(daten["id"]), "name": daten.get("name")})
                pruefung_starten(int(daten["id"]), daten["ordner"],
                                 [int(x) for x in staffeln] if staffeln is not None else None)
                self._antwort({"ok": True})
            elif self.path == "/api/pruef_abbrechen":
                P.abbruch = True
                self._antwort({"ok": True})
            elif self.path == "/api/pruef_korrigieren":
                t0 = time.time()
                erledigt = pruef_korrigieren(daten.get("dateien"))
                self._antwort({"ok": True, "anzahl": len(erledigt), "dauer": round(time.time() - t0, 2),
                               "bericht": pruef_bericht_json()})
            elif self.path == "/api/pruef_rueckgaengig":
                n = pruef_rueckgaengig()
                self._antwort({"ok": True, "anzahl": n, "bericht": pruef_bericht_json()})
            elif self.path == "/api/bibliothek_wurzel":
                self._antwort({"wurzeln": bibliothek_wurzel(daten["pfad"], bool(daten.get("entfernen")))})
            elif self.path == "/api/bibliothek_dialog":
                pfad = ordner_dialog(L("Stammordner der Serien wählen (z. B. …\\Media\\Shows)",
                                       "Choose the folder that holds your series (e.g. …\\Media\\Shows)"))
                self._antwort({"wurzeln": bibliothek_wurzel(pfad)} if pfad else {"abgebrochen": True})
            elif self.path == "/api/oeffnen":
                ordner_oeffnen(daten["pfad"])
                self._antwort({"ok": True})
            elif self.path == "/api/fehlend_aendern":
                self._antwort(su.fehlend_aendern(daten["id"], daten.get("erledigt"), daten.get("notiz"),
                                                 bool(daten.get("entfernen"))))
            elif self.path == "/api/pruef_aussortiert_loeschen":
                n, b = pruef_aussortiert_loeschen(daten.get("dateien"))
                self._antwort({"ok": True, "anzahl": n, "bytes": b, "bericht": pruef_bericht_json(),
                               **pruef_aussortiert_liste()})
            elif self.path == "/api/pruef_ausfuehren":
                k, w = pruef_ausfuehren(daten.get("korrigieren"), daten.get("aussortieren"))
                self._antwort({"ok": True, "korrigiert": k, "aussortiert": w, "bericht": pruef_bericht_json()})
            elif self.path == "/api/pruef_aussortieren":
                n = pruef_aussortieren(daten.get("dateien"))
                self._antwort({"ok": True, "anzahl": n, "bericht": pruef_bericht_json()})
            elif self.path == "/api/pruef_ausnahme":
                pruef_ausnahme(daten["datei"], bool(daten.get("an", True)))
                self._antwort({"ok": True, "bericht": pruef_bericht_json()})
            elif self.path == "/api/pruef_abspielen":
                pruef_abspielen(daten["datei"])
                self._antwort({"ok": True})
            elif self.path == "/api/einstellungen":
                self._antwort(einstellungen_speichern(daten.get("werte")))
            elif self.path == "/api/testen":
                ok, meldung = verbindung_testen(daten.get("dienst"), daten.get("werte"))
                self._antwort({"ok": ok, "meldung": meldung})
            elif self.path == "/api/beenden":
                self._antwort({"ok": True})
                threading.Thread(target=lambda: (time.sleep(0.5), os._exit(0)), daemon=True).start()
            else:
                self._fehler(L("Diese Funktion kennt das laufende Programm nicht – bitte das schwarze Fenster schließen und start.bat neu starten.", "The running program does not know this function – please close the black window and run start.bat again."), 404)
        except Exception as e:
            su.log(traceback.format_exc())
            self._fehler(e)


def main():
    su.protokoll_starten("Oberfläche gestartet")
    su.alte_daten_uebernehmen()
    ZAEHLER.__init__()  # Zähler ggf. aus den übernommenen Daten neu laden
    Z.laden()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print(f"Oberfläche läuft: {url}")
    print("Dieses Fenster offen lassen. Zum Beenden: Fenster schließen oder in der Oberfläche 'Beenden'.")
    threading.Thread(target=os_kontingent_abfragen, daemon=True).start()
    if "--ohne-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
