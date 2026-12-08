#!/usr/bin/env python3
"""
RipNamer – Oberfläche
==============================

Startet einen kleinen Webserver nur für diesen PC (127.0.0.1:8765) und öffnet die Bedienoberfläche
(app.html) im Browser. Die eigentliche Arbeit erledigt ripnamer.py.

Start:  python app.py        (Windows: RipNamer.bat doppelklicken)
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
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import requests

import ripnamer as su

PORT = 8765
HTML_DATEI = su.RESSOURCEN_ORDNER / "app.html"     # bei der EXE: in der EXE eingepackt
WS_DATEI = su.DATEN_ORDNER / "queue.json"         # Warteschlange (ohne Ergebnisse)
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
        self.specials = {}     # {nr: titel} der Specials (Staffel 0) zum letzten Scan
        self.specials_bericht = None   # Extras mit/ohne Untertitel, Specials-Vergleich (für die Anzeige)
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
    su.jahr_merken(d.get("name"), d.get("first_air_date"))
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
        if Z.scan.get("laeuft") or P.status.get("laeuft") or SRT.status.get("laeuft") or F.status.get("laeuft"):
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
        su.protokoll_starten(f"UI: scan TMDB {tmdb_id}, season {staffel}, {ordner}")
        uhr.schritt("tmdb")
        Z.laden()
        if not Z.serie or Z.serie["id"] != tmdb_id:
            serie_details(tmdb_id)
        if Z.staffel != staffel or not Z.episoden:
            staffel_details(tmdb_id, staffel)
        episoden = {k: v["titel"] for k, v in Z.episoden.items()}

        def fortschritt(i, n, name, text=None):
            with Z.lock:
                Z.scan.update(i=i, n=n, datei=name, schritt=text or L("Lese Untertitel aus den MKVs …", "Reading subtitles from the MKVs …"))

        ergebnisse, specials, n_ref, sp_bericht = _erkennen(tmdb_id, Z.serie["name"], staffel, episoden, ordner,
                                                getattr(Z, "laufzeit", None), fortschritt, uhr.schritt)
        uhr.ende()
        Z.ergebnisse = ergebnisse
        Z.specials = specials
        Z.specials_bericht = sp_bericht
        Z.ordner = ordner
        with Z.lock:
            Z.scan.update(fertig=True, schritt=L("Fertig", "Done"), dauer=time.time() - Z.scan["start"],
                          referenzen=n_ref)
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


def _erkennen(tmdb_id, serienname, staffel, episoden, ordner, laufzeit, fortschritt, phase):
    """Gemeinsamer Teil von Scan und Warteschlange: Untertitel laden, MKVs lesen, zuordnen, Specials suchen.
    Gibt (ergebnisse, specials {nr: titel}, anzahl_vergleichs_untertitel, specials_bericht) zurück."""
    dateien = su.mkv_dateien(ordner)
    if not dateien:
        raise RuntimeError(L("Keine MKV-Dateien im Ordner.", "No MKV files in this folder."))
    su.jahr_holen(Z.tmdb_noetig(), tmdb_id, serienname)
    fortschritt(0, 0, "", L("Lade Vergleichs-Untertitel …", "Loading reference subtitles …"))
    phase("untertitel")
    cfg, sprache_hinweis = Z.cfg, None
    referenzen, ut_cache = su.untertitel_besorgen(cfg, Z.tmdb_noetig(), tmdb_id, serienname, staffel, episoden)
    if not referenzen:
        raise RuntimeError(L("Keine Vergleichs-Untertitel gefunden (API-Schlüssel prüfen).",
                             "No reference subtitles found (check your API keys)."))
    ergebnisse = su.analysieren(cfg, dateien, episoden, referenzen, fortschritt=fortschritt,
                                laufzeit=laufzeit, phase=phase)
    # Kaum etwas erkannt? Vielleicht hat die Spur nur Einblendungen (Ort/Uhrzeit) und eine andere Sprache
    # hat viel mehr Untertitel -> noch einmal mit dieser Sprache; das bessere Ergebnis zählt
    lang = [e for e in ergebnisse if e.get("dauer", 0) >= su.SPRACHE_MIN_MINUTEN]
    if su.erkennung_schwach(sum(1 for e in lang if e["status"] == "OK"), len(lang)):
        cfg2, sprache_hinweis = su.sprache_waehlen(Z.cfg, [e["datei"] for e in lang])
        if cfg2 is not Z.cfg:
            fortschritt(0, 0, "", L("Zweiter Versuch mit anderer Untertitel-Sprache …",
                                    "Second try with another subtitle language …"))
            ref2, cache2 = su.untertitel_besorgen(cfg2, Z.tmdb_noetig(), tmdb_id, serienname, staffel, episoden)
            erg2 = su.analysieren(cfg2, dateien, episoden, ref2, fortschritt=fortschritt,
                                  laufzeit=laufzeit, phase=phase) if ref2 else None
            gut = lambda erg: sum(1 for e in erg if e["status"] == "OK")
            if erg2 and gut(erg2) > gut(ergebnisse):
                cfg, referenzen, ut_cache, ergebnisse = cfg2, ref2, cache2, erg2
            else:
                su.info(f"⚠ Not better with {sprache_hinweis['nach']} either – keeping {sprache_hinweis['von']}.")
                sprache_hinweis = {**sprache_hinweis, "art": "nicht_besser"}
    for e in ergebnisse:   # für „Text zeigen“: in welcher Sprache gelesen wurde
        e["sprache"] = cfg.get("allgemein", "sprache", fallback="en")
    phase("specials")
    bericht = {"sprach_warnung": sprache_hinweis}
    specials = su.specials_abgleichen(
        cfg, Z.tmdb_noetig(), tmdb_id, serienname, ergebnisse,
        fortschritt=lambda i, n, name: fortschritt(i, n, name, L("Vergleiche Extras mit den Specials …",
                                                                 "Comparing extras with the specials …")),
        bericht=bericht)
    bericht["ref_hinweise"] = getattr(ut_cache, "hinweise", [])
    phase("discdb")
    fortschritt(0, 0, "", L("Vergleiche mit TheDiscDB …", "Checking TheDiscDB …"))
    bericht["discdb"] = su.discdb_abgleichen(Z.cfg, tmdb_id, serienname, staffel, ergebnisse)
    if su.srt_aktiv(cfg):
        # nur .srt von Dateien, die ohnehin ganz gelesen wurden – der Rest auf Knopfdruck („.srt erstellen“)
        bericht["srt"] = su.srt_vorbereiten(cfg, ergebnisse, nur_vorhandene=True)
    return ergebnisse, specials, len(referenzen), bericht


def extras_info():
    """Für die Vorschau der Extras-Namen in der Oberfläche."""
    cfg = Z.cfg or su.lade_config(beenden=False)
    muster = cfg.get("allgemein", "extras_name", fallback=su.EXTRAS_MUSTER) or su.EXTRAS_MUSTER
    return {"extras_muster": muster,
            "extras_start": su.extras_startnummer(Z.ordner, muster, Z.staffel) if Z.ordner else 1,
            "specials_ordner": su.specials_ordner_relativ(Z.ordner) if Z.ordner else "",
            "specials_bericht": Z.specials_bericht}


def ergebnisse_json():
    if not Z.ergebnisse:
        return []
    aus = []
    for e in Z.ergebnisse:
        aus.append({
            "datei": su.relativ(Z.ordner, e["datei"]), "ep": e["ep"], "vorschlag": e["vorschlag"],
            "doppel": e.get("doppel"), "aktion": su.ergebnis_aktion(e),
            "special": ({**e["special"], "score": round(e["special"]["score"], 4)} if e.get("special") else None),
            "extra_vorschlag": su.ist_extra_vorschlag(e),
            "hinweis_art": ("playall" if "Alle abspielen" in e["hinweis"] else
                            "kurz" if e["hinweis"].startswith("übersprungen") else
                            "keine_untertitel" if "gar keine Untertitel" in e["hinweis"] else
                            "kein_treffer" if e["hinweis"].startswith("kein Treffer") else
                            "fehler" if e["hinweis"] else ""),
            "status": e["status"], "score": round(e["score"], 4), "abstand": round(e["abstand"], 4),
            "quelle": e["quelle"], "hinweis": e["hinweis"], "dauer": round(e["dauer"], 1), "zeit": e.get("zeit", 0),
            "top": [[ep, round(v, 4)] for ep, v in e["top"]],
            "discdb": e.get("discdb"), "srt": bool(e.get("srt") or e.get("srt_neben")), "sprache": e.get("sprache"),
        })
    return aus


def _datei_im_ordner(name):
    """Nur Dateien aus dem gewählten Ordner zulassen."""
    if not Z.ordner:
        raise RuntimeError(L("Kein Ordner gewählt.", "No folder selected."))
    p = Z.ordner / name
    erlaubt = [Z.ordner.resolve(), (Z.ordner / ".." / su.SPECIALS_ORDNER).resolve(), (Z.ordner / su.SPECIALS_ORDNER).resolve()]
    if not any(b in p.resolve().parents for b in erlaubt) or not p.is_file():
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


def _plan_pruefen(zuordnung, episoden):
    """Prüft die Auswahl: jede Folge (auch die Hälften von Doppelfolgen) und jedes Special nur einmal."""
    vergeben = []
    for z in zuordnung:
        aktion = z.get("ep")
        if not aktion or aktion == "extras":
            continue
        sp = su.special_nummer(aktion)
        if sp is not None:
            vergeben.append(("sp", sp))
            continue
        folgen = su.aktion_folgen(aktion)
        if not folgen or any(f not in episoden for f in folgen):
            raise RuntimeError(L("Unbekannte Folge ", "Unknown episode ") + str(aktion))
        vergeben += folgen
    if len(vergeben) != len(set(vergeben)):
        raise RuntimeError(L("Eine Folge ist mehreren Dateien zugeordnet – bitte korrigieren.",
                             "An episode is assigned to more than one file – please fix that."))


def _plan_bauen(ordner, zuordnung, serienname, staffel, titel, specials, in_staffelordner, muster, datei_von):
    extras = [datei_von(z["datei"]) for z in zuordnung if z.get("ep") == "extras"]
    nummern = su.extras_nummerieren(ordner, extras, muster, staffel)
    plan = []
    for z in zuordnung:
        aktion = z.get("ep")
        if not aktion:
            continue
        d = datei_von(z["datei"])
        plan.append((d, su.ziel_relativ(ordner, d, aktion, serienname, staffel, titel, in_staffelordner,
                                        extra_nr=nummern.get(d), extras_muster=muster, specials=specials)))
    return plan


def umbenennen(zuordnung, in_staffelordner=True):
    """zuordnung: [{datei, ep}] – ep: Folgennummer, Doppelfolge "23-24", Special "sp:5", 'extras'
    oder leer (nicht anfassen)."""
    if not Z.serie or not Z.episoden or Z.staffel is None:
        raise RuntimeError(L("Erst Serie, Staffel und Scan.", "Choose series and season and scan first."))
    if SRT.status.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die .srt fertig sind.", "Please wait until the .srt files are done."))
    _plan_pruefen(zuordnung, Z.episoden)
    titel = {k: v["titel"] for k, v in Z.episoden.items()}
    plan = _plan_bauen(Z.ordner, zuordnung, Z.serie["name"], Z.staffel, titel, Z.specials, in_staffelordner,
                       extras_info()["extras_muster"], _datei_im_ordner)
    su.protokoll_starten(f"UI: rename in {Z.ordner}")
    erledigt = su.umbenennen_ausfuehren(Z.ordner, plan, untertitel=_srt_quellen(Z.ordner, Z.ergebnisse, zuordnung),
                                        srt_endung=su.srt_endung(Z.cfg))
    _namen_umstellen(dict(erledigt))
    return erledigt


def _srt_quellen(ordner, ergebnisse, zuordnung):
    """{Datei: vorbereitete .srt} für alle Dateien, die eine Folge oder ein Special werden."""
    if not su.srt_aktiv(Z.cfg):
        return {}
    wahl = {z["datei"]: z.get("ep") for z in zuordnung}
    return {e["datei"]: (e["srt"], e.get("srt_endung") or su.srt_endung(Z.cfg)) for e in ergebnisse or []
            if e.get("srt") and wahl.get(su.relativ(ordner, e["datei"])) not in (None, "", "extras")}


# --------------------------------------------------------------------------- #
#  .srt auf Knopfdruck (liest die ganze Spur – dauert bei Blu-rays übers Netz)
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
#  Filme (BETA – work in progress, ungetestet)
# --------------------------------------------------------------------------- #

class FilmZustand:
    def __init__(self):
        self.status = {"laeuft": False}
        self.ordner = None      # Quellordner (Disc)
        self.film = None
        self.ergebnis = None
        self.wurzel = None      # Ordner mit dem Umbenennen-Protokoll (für Rückgängig)
        self.abbruch = False


F = FilmZustand()


def film_suchen(q):
    q = q.strip()
    m = re.search(r"(tt\d{5,10})", q)
    if m:
        treffer = Z.tmdb_noetig()._get(f"/find/{m.group(1)}", external_source="imdb_id").get("movie_results", [])
    else:
        treffer = Z.tmdb_noetig()._get("/search/movie", query=q).get("results", [])
    return [{"id": t["id"], "name": t.get("title"), "original": t.get("original_title"),
             "jahr": (t.get("release_date") or "")[:4],
             "bild": BILD + t["poster_path"] if t.get("poster_path") else None,
             "inhalt": (t.get("overview") or "")[:220]} for t in treffer[:12]]


def film_ordner_info(pfad):
    p = Path(pfad)
    if not p.is_dir():
        return {"ok": False, "fehler": L("Ordner nicht gefunden oder nicht erreichbar", "Folder not found or not reachable")}
    F.ordner = p
    merker_schreiben(letzter_film_ordner=str(p))
    ziel = merker_lesen().get("letzter_film_ziel") or str(p.parent)
    return {"ok": True, "pfad": str(p), "anzahl": len(su.mkv_dateien(p, tiefe=3)), "ziel": ziel}


def film_analyse_starten(tmdb_id, ordner):
    with Z.lock:
        if Z.scan.get("laeuft") or P.status.get("laeuft") or SRT.status.get("laeuft") or F.status.get("laeuft"):
            raise RuntimeError(L("Es läuft schon ein Scan oder eine Prüfung.", "A scan or check is already running."))
        F.status = {"laeuft": True, "i": 0, "n": 0, "datei": "", "zeilen": [], "fehler": None, "fertig": False,
                    "start": time.time()}
        F.abbruch, F.ergebnis = False, None
    sprache = getattr(_SPRACHE, "wert", "de")
    threading.Thread(target=_film_analyse, args=(tmdb_id, Path(ordner), sprache), daemon=True).start()


def _film_analyse(tmdb_id, ordner, sprache="de"):
    _SPRACHE.wert = sprache
    original_info = su.info

    def info_mit_anzeige(text=""):
        original_info(text)
        with Z.lock:
            F.status["zeilen"] = (F.status["zeilen"] + [str(text)])[-200:]

    su.info = info_mit_anzeige
    try:
        su.protokoll_starten(f"UI: movie (BETA) TMDB {tmdb_id}, {ordner}")
        Z.laden()

        def fortschritt(i, n, name):
            with Z.lock:
                F.status.update(i=i, n=n, datei=name)

        F.ordner = ordner
        F.ergebnis = su.film_analysieren(Z.cfg, Z.tmdb_noetig(), tmdb_id, ordner, fortschritt=fortschritt,
                                         abbrechen=lambda: F.abbruch)
        F.film = F.ergebnis["film"]
        with Z.lock:
            F.status.update(fertig=True, dauer=round(time.time() - F.status["start"], 1))
    except BaseException as e:
        su.log(traceback.format_exc())
        with Z.lock:
            F.status.update(fehler=str(e) or e.__class__.__name__)
    finally:
        su.info = original_info
        with Z.lock:
            F.status["laeuft"] = False


def film_json():
    if not F.ergebnis:
        return None
    return {"film": F.ergebnis["film"], "hinweise": F.ergebnis["hinweise"], "ordner": str(F.ordner),
            "dateien": [{"datei": su.relativ(F.ordner, e["datei"]), "dauer": e["dauer"], "rolle": e["rolle"],
                         "score": e["score"], "hinweis": e["hinweis"]} for e in F.ergebnis["dateien"]],
            "editionen": list(su.FILM_EDITIONEN)}


def _film_plan(daten):
    if not F.ergebnis or not F.ordner:
        raise RuntimeError(L("Erst analysieren.", "Analyse first."))
    zuordnung = {}
    for z in daten.get("zuordnung") or []:
        d = (F.ordner / z["datei"]).resolve()
        if F.ordner.resolve() not in d.parents:
            raise RuntimeError(L("Ungültige Datei.", "Invalid file."))
        zuordnung[F.ordner / z["datei"]] = z.get("rolle") or None
    ziel = (daten.get("ziel") or "").strip() or str(F.ordner.parent)
    film = dict(F.film)
    if daten.get("titel"):
        film["titel"] = daten["titel"]
    return su.film_plan(F.ordner, ziel, film, zuordnung, (daten.get("edition") or "").strip() or None), ziel


def film_vorschau(daten):
    (wurzel, plan), _ = _film_plan(daten)
    return [{"alt": su.relativ(wurzel, d), "neu": z} for d, z in plan]


def film_umbenennen(daten):
    if F.status.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Analyse fertig ist.", "Please wait until the analysis is done."))
    (wurzel, plan), ziel = _film_plan(daten)
    if not Path(ziel).is_dir():
        raise RuntimeError(L("Zielordner nicht gefunden.", "Target folder not found."))
    su.protokoll_starten(f"UI: movie (BETA) rename in {wurzel}")
    # nie den Eingangsordner (z. B. „Nicht Sortiert“) oder den Filme-Ordner selbst als „leer“ entfernen
    F.behalten = {Path(ziel), F.ordner.parent}
    erledigt = su.umbenennen_ausfuehren(wurzel, plan, behalten=F.behalten)
    F.wurzel = wurzel
    merker_schreiben(letzter_film_ziel=ziel)
    return erledigt


def film_rueckgaengig():
    if not F.wurzel or not su.undo_log(F.wurzel):
        raise RuntimeError(L("Nichts zum Rückgängigmachen.", "Nothing to undo."))
    import csv
    with open(su.undo_log(F.wurzel), newline="", encoding="utf-8") as f:
        n = len(list(csv.DictReader(f, delimiter=";")))
    su.rueckgaengig(F.wurzel, behalten=getattr(F, "behalten", ()))
    return n


UMBENENN_SPERRE = threading.Lock()
UMBENENN_PFADE = {"/api/umbenennen", "/api/rueckgaengig", "/api/pruef_korrigieren", "/api/pruef_rueckgaengig",
                  "/api/pruef_ausfuehren", "/api/pruef_aussortieren", "/api/pruef_aussortiert_loeschen",
                  "/api/film_umbenennen", "/api/film_rueckgaengig"}


class SrtAuftrag:
    def __init__(self):
        self.status = {"laeuft": False}
        self.abbruch = False


SRT = SrtAuftrag()


def _srt_kandidaten(art):
    """[(Datei, Sprache, Eintrag)] der Dateien, die eine Folge oder ein Special sind."""
    if art == "pruefen":
        return [(e["datei"], e.get("sprache"), e) for e in _pruef_eintraege()
                if e.get("name_folgen") and not e.get("aussortiert") and not e.get("geloescht")
                and Path(e["datei"]).exists()]
    return [(e["datei"], e.get("sprache"), e) for e in Z.ergebnisse or []
            if su.ergebnis_aktion(e) not in (None, "extras") or e.get("vorschlag")]


def srt_starten(art):
    with Z.lock:
        if Z.scan.get("laeuft") or P.status.get("laeuft") or SRT.status.get("laeuft"):
            raise RuntimeError(L("Es läuft schon ein Scan oder eine Prüfung.", "A scan or check is already running."))
        kandidaten = _srt_kandidaten(art)
        if not kandidaten:
            raise RuntimeError(L("Keine erkannten Folgen.", "No recognised episodes."))
        SRT.status = {"laeuft": True, "art": art, "i": 0, "n": len(kandidaten), "datei": "", "fertig": False,
                      "fehler": None, "start": time.time()}
        SRT.abbruch = False
    sprache = getattr(_SPRACHE, "wert", "de")
    threading.Thread(target=_srt_lauf, args=(art, kandidaten, sprache), daemon=True).start()


def _srt_lauf(art, kandidaten, sprache="de"):
    _SPRACHE.wert = sprache
    try:
        su.protokoll_starten(f"UI: create .srt ({art}, {len(kandidaten)} files)")
        cfg = Z.cfg or su.lade_config(beenden=False)
        neu = schon = fehl = 0
        gruppen = {}
        for d, sp, e in kandidaten:
            gruppen.setdefault(sp or "", []).append((d, e))
        erledigt = 0
        for sp, liste in gruppen.items():
            def fortschritt(i, n, name, basis=erledigt):
                with Z.lock:
                    SRT.status.update(i=basis + i, datei=name)
            a, b, c = su.srt_neben_folgen(cfg, [d for d, _ in liste], fortschritt=fortschritt,
                                           abbrechen=lambda: SRT.abbruch, sprache=sp or None)
            neu, schon, fehl = neu + a, schon + b, fehl + c
            erledigt += len(liste)
            for d, e in liste:
                if any(x.suffix.lower() == ".srt" for x in su.begleitdateien(d)):
                    e["srt_neben"] = True
        with Z.lock:
            SRT.status.update(fertig=True, i=len(kandidaten), neu=neu, schon=schon, fehl=fehl,
                              abgebrochen=SRT.abbruch, dauer=round(time.time() - SRT.status["start"], 1))
    except BaseException as e:
        su.log(traceback.format_exc())
        with Z.lock:
            SRT.status.update(fehler=str(e) or e.__class__.__name__)
    finally:
        with Z.lock:
            SRT.status["laeuft"] = False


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


# --------------------------------------------------------------------------- #
#  Warteschlange: mehrere Staffeln nacheinander erkennen (z. B. über Nacht)
# --------------------------------------------------------------------------- #

class Warteschlange:
    def __init__(self):
        self.liste = []          # [{id, tmdb_id, serie, staffel, ordner, status, zusammenfassung, fehler, …}]
        self.laeuft = False
        self.anhalten = False
        self.auto = False        # sichere Treffer gleich umbenennen
        self.ergebnisse = {}     # id -> {ergebnisse, specials, dauer} (nur im Speicher)


W = Warteschlange()


def ws_laden():
    try:
        d = json.loads(WS_DATEI.read_text(encoding="utf-8"))
    except Exception:
        return
    W.liste = d.get("liste", [])
    W.auto = bool(d.get("auto"))
    for x in W.liste:
        if x.get("status") == "laeuft":
            x["status"] = "wartet"


def ws_speichern():
    try:
        WS_DATEI.parent.mkdir(parents=True, exist_ok=True)
        WS_DATEI.write_text(json.dumps({"liste": W.liste, "auto": W.auto}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
    except Exception:
        su.log(traceback.format_exc())


def ws_json():
    with Z.lock:
        s = dict(Z.scan) if Z.scan.get("warteschlange") else {}
    return {"liste": [{**x, "ergebnis_da": x["id"] in W.ergebnisse} for x in W.liste],
            "laeuft": W.laeuft, "anhalten": W.anhalten, "auto": W.auto,
            "aktuell": {k: s.get(k) for k in ("i", "n", "datei", "schritt")} if s else None}


def ws_hinzufuegen(tmdb_id, serie, staffel, ordner):
    p = Path(ordner)
    if not p.is_dir():
        raise RuntimeError(L("Ordner nicht gefunden oder nicht erreichbar", "Folder not found or not reachable"))
    for x in W.liste:
        if x["ordner"] == str(p) and x["staffel"] == staffel and x["status"] in ("wartet", "laeuft"):
            raise RuntimeError(L("Dieser Ordner steht schon in der Warteschlange.", "This folder is already queued."))
    W.liste.append({"id": uuid.uuid4().hex[:8], "tmdb_id": tmdb_id, "serie": serie, "staffel": staffel,
                    "ordner": str(p), "dateien": len(su.mkv_dateien(p)), "status": "wartet",
                    "zusammenfassung": None, "fehler": None, "hinzugefuegt": time.strftime("%Y-%m-%d %H:%M")})
    ws_speichern()


def ws_entfernen(wid=None, erledigte=False):
    if erledigte:
        W.liste = [x for x in W.liste if x["status"] in ("wartet", "laeuft")]
    else:
        x = next((x for x in W.liste if x["id"] == wid), None)
        if x and x["status"] == "laeuft":
            raise RuntimeError(L("Wird gerade bearbeitet.", "Currently being processed."))
        W.liste = [x for x in W.liste if x["id"] != wid]
    W.ergebnisse = {k: v for k, v in W.ergebnisse.items() if any(x["id"] == k for x in W.liste)}
    ws_speichern()


def ws_starten(auto):
    with Z.lock:
        if Z.scan.get("laeuft") or P.status.get("laeuft") or W.laeuft:
            raise RuntimeError(L("Es läuft schon ein Scan oder eine Prüfung.", "A scan or check is already running."))
        if not any(x["status"] == "wartet" for x in W.liste):
            raise RuntimeError(L("Nichts in der Warteschlange.", "Nothing queued."))
        W.laeuft, W.anhalten, W.auto = True, False, bool(auto)
        Z.scan = {"laeuft": True, "warteschlange": True, "schritt": L("Starte …", "Starting …"), "i": 0, "n": 0,
                  "datei": "", "zeilen": [], "fehler": None, "fertig": False, "start": time.time()}
    ws_speichern()
    sprache = getattr(_SPRACHE, "wert", "de")
    threading.Thread(target=_ws_lauf, args=(sprache,), daemon=True).start()


def _ws_zusammenfassung(ergebnisse, episoden, umbenannt=0):
    vergeben = {f for e in ergebnisse if e["ep"] for f in (e.get("doppel") or [e["ep"]])}
    return {"sicher": sum(1 for e in ergebnisse if e["status"] == "OK"),
            "pruefen": sum(1 for e in ergebnisse if e["status"] in ("??", "AU")),
            "doppel": sum(1 for e in ergebnisse if e.get("doppel")),
            "extras": sum(1 for e in ergebnisse if su.ist_extra_vorschlag(e) and not e.get("special")),
            "specials": sum(1 for e in ergebnisse if e.get("special")),
            "liegen": sum(1 for e in ergebnisse if su.ergebnis_aktion(e) is None),
            "fehlen": [f for f in sorted(episoden) if f not in vergeben],
            "umbenannt": umbenannt}


def _ws_auto_umbenennen(x, ergebnisse, serienname, titel, specials):
    """Nur sichere Treffer: Folgen/Doppelfolgen mit Status OK, Specials, eindeutige Extras."""
    ordner = Path(x["ordner"])
    zuordnung = []
    for e in ergebnisse:
        aktion = su.ergebnis_aktion(e)
        if aktion is None or (e["ep"] and e["status"] != "OK"):
            continue
        zuordnung.append({"datei": su.relativ(ordner, e["datei"]), "ep": aktion})
    if not zuordnung:
        return 0
    _plan_pruefen(zuordnung, titel)
    in_staffel = Z.cfg.get("allgemein", "folgen_in_staffelordner", fallback="ja").lower() in ("ja", "yes", "1", "true")
    muster = Z.cfg.get("allgemein", "extras_name", fallback=su.EXTRAS_MUSTER) or su.EXTRAS_MUSTER

    def datei_von(rel):
        return ordner / rel

    plan = _plan_bauen(ordner, zuordnung, serienname, x["staffel"], titel, specials, in_staffel, muster, datei_von)
    erledigt = dict(su.umbenennen_ausfuehren(ordner, plan, untertitel=_srt_quellen(ordner, ergebnisse, zuordnung),
                                             srt_endung=su.srt_endung(Z.cfg)))
    for e in ergebnisse:
        rel = su.relativ(ordner, e["datei"])
        if rel in erledigt:
            e["datei"] = ordner / erledigt[rel]
            e["auto_umbenannt"] = True
    return len(erledigt)


def _ws_lauf(sprache="de"):
    _SPRACHE.wert = sprache
    original_info = su.info

    def info_mit_anzeige(text=""):
        original_info(text)
        with Z.lock:
            Z.scan["zeilen"] = (Z.scan["zeilen"] + [str(text)])[-300:]

    su.info = info_mit_anzeige
    try:
        Z.laden()
        while not W.anhalten:
            x = next((x for x in W.liste if x["status"] == "wartet"), None)
            if not x:
                break
            x.update(status="laeuft", fehler=None, start=time.strftime("%H:%M"))
            ws_speichern()
            nr = sum(1 for y in W.liste if y["status"] not in ("wartet",))
            gesamt = nr + sum(1 for y in W.liste if y["status"] == "wartet")
            kopf = f"[{nr}/{gesamt}] {x['serie']} – {L('Staffel', 'Season')} {x['staffel']}: "
            t0 = time.time()
            try:
                su.protokoll_starten(f"Queue: TMDB {x['tmdb_id']}, season {x['staffel']}, {x['ordner']}")
                tmdb = Z.tmdb_noetig()
                serienname = tmdb.serie(x["tmdb_id"])
                titel = tmdb.staffel(x["tmdb_id"], x["staffel"])
                laufzeit = getattr(tmdb, "laufzeit", None)

                def fortschritt(i, n, name, text=None):
                    with Z.lock:
                        Z.scan.update(i=i, n=n, datei=name, schritt=kopf + (text or L("lese Untertitel …", "reading subtitles …")))

                ergebnisse, specials, _, sp_bericht = _erkennen(x["tmdb_id"], serienname, x["staffel"], titel, Path(x["ordner"]),
                                                    laufzeit, fortschritt, lambda schluessel: None)
                umbenannt = 0
                if W.auto:
                    fortschritt(0, 0, "", L("benenne sichere Treffer um …", "renaming safe matches …"))
                    umbenannt = _ws_auto_umbenennen(x, ergebnisse, serienname, titel, specials)
                W.ergebnisse[x["id"]] = {"ergebnisse": ergebnisse, "specials": specials, "specials_bericht": sp_bericht,
                                         "dauer": time.time() - t0}
                x.update(status="fertig", serie=serienname, dauer=round(time.time() - t0),
                         zusammenfassung=_ws_zusammenfassung(ergebnisse, titel, umbenannt),
                         sprach_warnung=sp_bericht.get("sprach_warnung"))
            except BaseException as e:  # auch sys.exit aus dem Programmkern
                su.log(traceback.format_exc())
                x.update(status="fehler", fehler=str(e) or e.__class__.__name__)
            ws_speichern()
        try:
            os_kontingent_abfragen()
        except Exception:
            pass
    finally:
        su.info = original_info
        with Z.lock:
            Z.scan = {"laeuft": False}
            W.laeuft = False
        ws_speichern()


def ws_oeffnen(wid):
    """Ergebnis eines Warteschlangen-Eintrags in den Reiter „Umbenennen“ laden. Serie, Staffel und Ordner
    hat die Oberfläche vorher gewählt (wie bei einem normalen Scan)."""
    x = next((x for x in W.liste if x["id"] == wid), None)
    if not x:
        raise RuntimeError(L("Eintrag nicht gefunden.", "Entry not found."))
    daten = W.ergebnisse.get(wid)
    if not daten:
        return {"neu_scannen": True}
    if Z.scan.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Warteschlange fertig ist.", "Please wait until the queue has finished."))
    Z.ordner = Path(x["ordner"])
    Z.ergebnisse = daten["ergebnisse"]
    Z.specials = daten["specials"]
    Z.specials_bericht = daten.get("specials_bericht")
    with Z.lock:
        Z.scan = {"laeuft": False, "fertig": True, "dauer": daten["dauer"], "zeilen": [], "schritt": L("Fertig", "Done")}
    return {"fertig": True, "dauer": daten["dauer"], "ergebnisse": ergebnisse_json(), **extras_info()}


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
        if Z.scan.get("laeuft") or P.status.get("laeuft") or SRT.status.get("laeuft"):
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
        su.protokoll_starten(f"UI: check TMDB {tmdb_id}, {ordner}, seasons {staffeln}")
        Z.laden()
        tmdb = Z.tmdb_noetig()
        d = tmdb._get(f"/tv/{tmdb_id}")
        imdb_id, _ = tmdb.externe_ids(tmdb_id)
        su.jahr_merken(d.get("name"), d.get("first_air_date"))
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
                "doppel_vorschlag": e.get("doppel_vorschlag"), "namens_vorschlag": e.get("namens_vorschlag", False),
                "zaehlung": e.get("zaehlung"), "ausnahme": e.get("ausnahme", False),
                "status_vorher": e.get("status_vorher"), "aussortiert": e.get("aussortiert", False),
                "geloescht": e.get("geloescht", False), "sprache": e.get("sprache"),
                "srt": bool(e.get("srt_neben")), "teil": e.get("teil"), "teil_folge": e.get("teil_folge"),
                "teil_titel": titel.get(e.get("teil_folge")) if e.get("teil") else None,
            })
        staffeln.append({"staffel": st["staffel"], "folgen": st["folgen"], "referenzen": st["referenzen"],
                         "extra_referenzen": st.get("extra_referenzen", []),
                         "in_doppel": [[f, titel.get(f), d] for f, d in sorted(st.get("in_doppel", {}).items())],
                         "fehler": st["fehler"], "sprache": st.get("sprache"), "fehlend": [[f, titel.get(f)] for f in st["fehlend"]],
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
    if P.status.get("laeuft") or Z.scan.get("laeuft") or SRT.status.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Prüfung fertig ist.", "Please wait until the check has finished."))
    auswahl = set(dateien or [])
    plan, eintraege = [], []
    for e in _pruef_eintraege():
        if su.relativ(P.ordner, e["datei"]) in auswahl and e["vorschlag"] and not e.get("korrigiert"):
            plan.append((e["datei"], e["vorschlag"]))
            eintraege.append(e)
    if not plan:
        raise RuntimeError(L("Nichts ausgewählt.", "Nothing selected."))
    su.protokoll_starten(f"UI: check – correct in {P.ordner}")
    erledigt = su.umbenennen_ausfuehren(P.ordner, plan)
    neu = dict(erledigt)
    for e in eintraege:
        alt = su.relativ(P.ordner, e["datei"])
        if alt in neu:
            e["vor_korrektur"] = {k: v for k, v in e.items() if k != "vor_korrektur"}
            e.update(datei=P.ordner / neu[alt], korrigiert=True, name_folgen=e.get("doppel_vorschlag") or ([e["ist"]] if e["status"] == "falsch" or not e["name_folgen"] else e["name_folgen"]),
                     ist=e["ist"] or (e["name_folgen"] or [None])[0], namens_vorschlag=False,
                     status="ok", vorschlag=None, titel_abweichung=False)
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
    if P.status.get("laeuft") or Z.scan.get("laeuft") or SRT.status.get("laeuft"):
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
    su.protokoll_starten(f"UI: check – done in {P.ordner}")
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
            e.update(datei=P.ordner / neu[rel], korrigiert=True, name_folgen=e.get("doppel_vorschlag") or ([e["ist"]] if e["status"] == "falsch" or not e["name_folgen"] else e["name_folgen"]),
                     ist=e["ist"] or (e["name_folgen"] or [None])[0], namens_vorschlag=False,
                     status="ok", vorschlag=None, titel_abweichung=False)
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
    if P.status.get("laeuft") or Z.scan.get("laeuft") or SRT.status.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Prüfung fertig ist.", "Please wait until the check has finished."))
    su.protokoll_starten(f"UI: check – delete sorted-out files in {P.ordner}")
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
    if P.status.get("laeuft") or Z.scan.get("laeuft") or SRT.status.get("laeuft"):
        raise RuntimeError(L("Bitte warten, bis die Prüfung fertig ist.", "Please wait until the check has finished."))
    auswahl = set(dateien or [])
    eintraege = [e for e in _pruef_eintraege() if su.relativ(P.ordner, e["datei"]) in auswahl
                 and not e.get("aussortiert") and not e.get("korrigiert")]
    if not eintraege:
        raise RuntimeError(L("Nichts ausgewählt.", "Nothing selected."))
    su.protokoll_starten(f"UI: check – sort out in {P.ordner}")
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


def text_vergleich(art, name, ep):
    """„Text zeigen“: erkannter Untertitel der Datei und der heruntergeladene der Folge ep."""
    if art == "pruefen":
        if not P.ordner or not P.bericht:
            raise RuntimeError(L("Keine Prüfung geladen.", "No check loaded."))
        p = P.ordner / name
        e = next((e for st in P.bericht["staffeln"] for e in st["dateien"] if e["datei"] == p), None)
        if not e:
            raise RuntimeError(L("Datei nicht gefunden: ", "File not found: ") + name)
        return su.texte_vergleichen(Z.cfg, p, P.serie["id"], e["staffel"], ep, e.get("sprache"))
    p = _datei_im_ordner(name)
    e = next((e for e in Z.ergebnisse if Path(e["datei"]) == p), None)
    if not Z.serie or Z.staffel is None:
        raise RuntimeError(L("Keine Serie gewählt.", "No series selected."))
    return su.texte_vergleichen(Z.cfg, p, Z.serie["id"], Z.staffel, ep, (e or {}).get("sprache"))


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


def _python_punkte(punkt, v):
    punkt("Python", v >= (3, 9), f"Version {v.major}.{v.minor}.{v.micro}",
          "https://www.python.org/downloads/", None, L("Führt das Programm aus", "Runs the program"))
    try:
        import PIL
        pakete, ok = f"requests {requests.__version__}, Pillow {PIL.__version__}", True
    except Exception:
        pakete, ok = L("fehlt", "missing"), False
    punkt(L("Python-Pakete", "Python packages"), ok, pakete, "https://pypi.org/project/requests/",
          "pip install -r requirements.txt", L("Internetzugriff und Bildbearbeitung", "Web access and image handling"))


def setup_zeigen():
    """Reiter „Setup“ nur, wenn er gebraucht wird: In der EXE mit mitgelieferten Programmen ist alles da."""
    if not getattr(sys, "frozen", False):
        return True
    cfg = Z.cfg or su.lade_config(beenden=False)
    a = lambda feld: cfg.get("allgemein", feld, fallback="").strip()
    return not all([su.finde_programm_optional("mkvmerge", a("mkvtoolnix_ordner")),
                    su.finde_programm_optional("tesseract", a("tesseract")),
                    su.finde_programm_optional("ffmpeg", a("ffmpeg"))])


def setup_pruefen():
    cfg = su.lade_config(beenden=False)
    a = lambda feld: cfg.get("allgemein", feld, fallback="").strip()
    nicht_gefunden = L("nicht gefunden", "not found")
    punkte = []

    def punkt(name, ok, details, link, befehl, wofuer, pflicht=True):
        punkte.append({"name": name, "ok": bool(ok), "details": details, "link": link, "befehl": befehl,
                       "wofuer": wofuer, "pflicht": pflicht})

    v = sys.version_info
    if getattr(sys, "frozen", False):   # RipNamer.exe: Python und Pakete sind eingebaut
        punkt("RipNamer.exe", True, L(f"Python {v.major}.{v.minor} und alle Pakete sind eingebaut",
                                      f"Python {v.major}.{v.minor} and all packages are built in"),
              "https://github.com/Totermann2/RipNamer/releases/latest", None, L("Führt das Programm aus", "Runs the program"))
    else:
        _python_punkte(punkt, v)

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
                datei = su.RESSOURCEN_ORDNER / "assets" / name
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
                               "namen": dict(su.NAMEN),
                               "tmdb_fehlt": Z.tmdb is None,
                               "setup_zeigen": setup_zeigen(),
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
                s["lese_stand"] = sorted(su.LESE_STAND.items()) if s.get("laeuft") else []
                self._antwort(s)
            elif url.path == "/api/film_suche":
                self._antwort(film_suchen(q.get("q", "")))
            elif url.path == "/api/film_status":
                with Z.lock:
                    s = dict(F.status)
                if s.get("start"):
                    s["laufzeit"] = round(s.get("dauer") or (time.time() - s["start"]), 1)
                s["zeilen"] = s.get("zeilen", [])[-60:]
                s["lese_stand"] = sorted(su.LESE_STAND.items()) if s.get("laeuft") else []
                s["ergebnis"] = film_json() if s.get("fertig") else None
                self._antwort(s)
            elif url.path == "/api/umbenenn_stand":
                self._antwort(dict(su.UMBENENN_STAND))
            elif url.path == "/api/srt_status":
                with Z.lock:
                    s = dict(SRT.status)
                if s.get("start"):
                    s["laufzeit"] = round(s.get("dauer") or (time.time() - s["start"]), 1)
                s["lese_stand"] = sorted(su.LESE_STAND.items()) if s.get("laeuft") else []
                self._antwort(s)
            elif url.path == "/api/cache":
                self._antwort(su.cache_stand())
            elif url.path == "/api/warteschlange":
                self._antwort(ws_json())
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
                s["lese_stand"] = sorted(su.LESE_STAND.items()) if s.get("laeuft") else []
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
                self._fehler(L("Diese Funktion kennt das laufende Programm nicht – bitte das schwarze Fenster schließen und RipNamer.bat neu starten.", "The running program does not know this function – please close the black window and run RipNamer.bat again."), 404)
        except Exception as e:
            su.log(traceback.format_exc())
            self._fehler(e)

    def do_POST(self):
        # Umbenennen darf nur einmal gleichzeitig laufen (z. B. Doppelklick, während das Netz noch arbeitet)
        sperre = self.path in UMBENENN_PFADE
        if sperre and not UMBENENN_SPERRE.acquire(blocking=False):
            self._sprache_setzen()
            return self._fehler(RuntimeError(L("Es wird gerade schon umbenannt – bitte warten.",
                                               "Renaming is already in progress – please wait.")), 409)
        try:
            self._post()
        finally:
            if sperre:
                su.UMBENENN_STAND.clear()
                UMBENENN_SPERRE.release()

    def _post(self):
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
            elif self.path == "/api/cache_leeren":
                if Z.scan.get("laeuft") or P.status.get("laeuft") or SRT.status.get("laeuft"):
                    raise RuntimeError(L("Bitte warten, bis Scan bzw. Prüfung fertig ist.",
                                         "Please wait until the scan or check has finished."))
                n = su.cache_leeren(daten.get("art"))
                self._antwort({"ok": True, "anzahl": n, **su.cache_stand()})
            elif self.path == "/api/ws_hinzufuegen":
                ws_hinzufuegen(int(daten["id"]), daten.get("serie") or "", int(daten["staffel"]), daten["ordner"])
                self._antwort(ws_json())
            elif self.path == "/api/ws_entfernen":
                ws_entfernen(daten.get("wid"), bool(daten.get("erledigte")))
                self._antwort(ws_json())
            elif self.path == "/api/ws_starten":
                ws_starten(bool(daten.get("auto")))
                self._antwort(ws_json())
            elif self.path == "/api/ws_anhalten":
                W.anhalten = True
                self._antwort(ws_json())
            elif self.path == "/api/ws_oeffnen":
                self._antwort(ws_oeffnen(daten["wid"]))
            elif self.path == "/api/abspielen":
                abspielen(daten["datei"])
                self._antwort({"ok": True})
            elif self.path == "/api/umbenennen":
                t0 = time.time()
                erledigt = umbenennen(daten["zuordnung"], daten.get("in_staffelordner", True))
                n_aus = sum(1 for _, neu in erledigt if neu.startswith(su.AUSSORTIERT_ORDNER + "/"))
                self._antwort({"ok": True, "anzahl": len(erledigt) - n_aus, "aussortiert": n_aus,
                               "dauer": round(time.time() - t0, 2),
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
            elif self.path == "/api/namen":
                su.namen_setzen(daten.get("titel"), daten.get("jahr"))
                merker_schreiben(namen=dict(su.NAMEN))
                if P.bericht and P.serie and not P.status.get("laeuft"):
                    for st in P.bericht["staffeln"]:
                        if not st.get("fehler"):
                            su.namens_vorschlaege(P.ordner, P.serie["name"], st)
                self._antwort({"ok": True, "namen": dict(su.NAMEN), "pruef": pruef_bericht_json()})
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
            elif self.path == "/api/serienordner_vorschau":
                self._antwort({"liste": su.serienordner_vorschau(daten.get("pfade") or [], bool(daten.get("jahr", True)),
                                                                 bool(daten.get("id", True))),
                               "rueckgaengig": su.ORDNER_LOG.exists() and su.ORDNER_LOG.stat().st_size > 20})
            elif self.path == "/api/serienordner_umbenennen":
                if P.status.get("laeuft") or Z.scan.get("laeuft") or SRT.status.get("laeuft"):
                    raise RuntimeError(L("Bitte warten, bis Scan bzw. Prüfung fertig ist.",
                                         "Please wait until the scan or check has finished."))
                su.protokoll_starten("UI: rename series folders")
                erledigt, fehler = su.serienordner_umbenennen([(x["pfad"], x["neu"]) for x in daten.get("liste", [])],
                                                              bibliothek_wurzeln())
                self._antwort({"ok": True, "anzahl": len(erledigt), "fehler": [{"pfad": a, "grund": b} for a, b in fehler]})
            elif self.path == "/api/serienordner_rueckgaengig":
                su.protokoll_starten("UI: series folders – undo")
                self._antwort({"ok": True, "anzahl": su.serienordner_rueckgaengig()})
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
            elif self.path == "/api/film_ordner_dialog":
                pfad = ordner_dialog(L("Ordner der Film-Disc wählen", "Choose the folder of the movie disc"),
                                     merker_lesen().get("letzter_film_ordner"))
                self._antwort(film_ordner_info(pfad) if pfad else {"ok": False, "abgebrochen": True})
            elif self.path == "/api/film_ordner":
                self._antwort(film_ordner_info(daten["pfad"]))
            elif self.path == "/api/film_ziel_dialog":
                pfad = ordner_dialog(L("Zielordner für Filme wählen (z. B. …\\Media\\Movies)",
                                       "Choose the movies folder (e.g. …\\Media\\Movies)"),
                                     merker_lesen().get("letzter_film_ziel"))
                self._antwort({"ok": bool(pfad), "pfad": pfad})
            elif self.path == "/api/film_analyse":
                film_analyse_starten(int(daten["id"]), daten["ordner"])
                self._antwort({"ok": True})
            elif self.path == "/api/film_abbrechen":
                F.abbruch = True
                self._antwort({"ok": True})
            elif self.path == "/api/film_vorschau":
                self._antwort({"plan": film_vorschau(daten)})
            elif self.path == "/api/film_umbenennen":
                erledigt = film_umbenennen(daten)
                self._antwort({"ok": True, "anzahl": len(erledigt)})
            elif self.path == "/api/film_rueckgaengig":
                self._antwort({"ok": True, "anzahl": film_rueckgaengig()})
            elif self.path == "/api/srt_erstellen":
                srt_starten("pruefen" if daten.get("art") == "pruefen" else "umbenennen")
                self._antwort({"ok": True})
            elif self.path == "/api/srt_abbrechen":
                SRT.abbruch = True
                self._antwort({"ok": True})
            elif self.path == "/api/text_vergleich":
                self._antwort(text_vergleich(daten.get("art"), daten["datei"], daten.get("ep")))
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
                self._fehler(L("Diese Funktion kennt das laufende Programm nicht – bitte das schwarze Fenster schließen und RipNamer.bat neu starten.", "The running program does not know this function – please close the black window and run RipNamer.bat again."), 404)
        except Exception as e:
            su.log(traceback.format_exc())
            self._fehler(e)


def fenster_oeffnen(url):
    """Öffnet die Oberfläche in einem eigenen Browserfenster (nicht nur als neuer Tab).
    Windows: Chrome, Edge oder Firefox mit „neues Fenster“; sonst der Standardbrowser."""
    if os.name == "nt":
        orte = [os.environ.get(v, "") for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        kandidaten = [(r"Google\Chrome\Application\chrome.exe", "--new-window"),
                      (r"Microsoft\Edge\Application\msedge.exe", "--new-window"),
                      (r"Mozilla Firefox\firefox.exe", "-new-window")]
        for rel, schalter in kandidaten:
            for ort in orte:
                exe = os.path.join(ort, rel) if ort else ""
                if exe and os.path.isfile(exe):
                    try:
                        subprocess.Popen([exe, schalter, url])
                        return
                    except OSError as e:
                        su.log(f"Browser {exe} could not be started: {e}")
    webbrowser.open_new(url)


def _eigenes_fenster(url):
    """Öffnet die Oberfläche in einem eigenen Programmfenster (pywebview: unter Windows Microsofts WebView2,
    das in Windows 10/11 schon eingebaut ist). Kehrt zurück, wenn das Fenster geschlossen wird.
    False, wenn pywebview fehlt oder nicht starten kann – dann wird der Browser benutzt."""
    try:
        import webview
    except Exception:
        return False
    try:
        webview.create_window(f"RipNamer {su.VERSION}", url, width=1440, height=920, min_size=(900, 600),
                              text_select=True)
        webview.start(private_mode=False, storage_path=str(su.DATEN_ORDNER / "webview"))
        return True
    except Exception:
        su.log("Own window could not be opened – using the browser instead:\n" + traceback.format_exc())
        return False


def main():
    su.protokoll_starten("UI started")
    su.alte_daten_uebernehmen()
    ZAEHLER.__init__()  # Zähler ggf. aus den übernommenen Daten neu laden
    Z.laden()
    n = merker_lesen().get("namen") or {}
    su.namen_setzen(n.get("titel"), n.get("jahr"))   # Namensschema (Folgentitel / Jahr) wie zuletzt gewählt
    ws_laden()
    url = f"http://127.0.0.1:{PORT}/"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        # läuft schon (z. B. zweimal gestartet): nur ein weiteres Fenster zur laufenden Instanz öffnen
        su.log("Port already in use – RipNamer is probably already running; opening another window")
        if "--ohne-browser" not in sys.argv and not ("--browser" not in sys.argv and _eigenes_fenster(url)):
            fenster_oeffnen(url)
        return
    print(f"RipNamer is running: {url}")
    threading.Thread(target=os_kontingent_abfragen, daemon=True).start()
    if "--ohne-browser" in sys.argv:          # nur der Server (z. B. Test beim Bauen der EXE)
        server.serve_forever()
        return
    if "--browser" not in sys.argv:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        if _eigenes_fenster(url):
            os._exit(0)                         # Fenster geschlossen -> Programm beenden
        # kein eigenes Fenster möglich: weiter wie bisher im Browser (Server läuft schon)
        print("Keep this window open. To quit: close this window or click 'Quit' in the app.")
        fenster_oeffnen(url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return
    print("Keep this window open. To quit: close this window or click 'Quit' in the app.")
    threading.Timer(0.8, lambda: fenster_oeffnen(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
