#!/usr/bin/env python3
"""Collecte horaire des 30 sites institutionnels.

Pour chaque site, à chaque passage :
  1. Mesure d'accessibilité : page d'accueil chargée en moins de 25 s,
     code HTTP, temps de réponse, adresse finale (redirections), HTTPS,
     validité et échéance du certificat, page de maintenance.
  2. Relevé des publications, par ordre de préférence :
     flux RSS -> plan du site (sitemap) -> liens de la page d'accueil.
     Seules les adresses jamais vues sont écrites dans le lot.

Sorties :
  data/sites/mesures/AAAA-MM-JJ/HHMMSS.jsonl       (30 lignes par passage)
  data/sites/publications/AAAA-MM-JJ/HHMMSS.jsonl  (nouvelles adresses)
  data/etat_sites.json                             (adresses déjà vues)
  data/derniere_execution_sites.json               (trace du passage)

Heure de référence : UTC (= heure de Nouakchott). Bibliothèque standard
Python uniquement.
"""
from __future__ import annotations

import concurrent.futures as cf
import html
import http.cookiejar
import json
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

VERSION = "1.5.1"  # 1.5.1 : port par défaut (:443, :80) retiré des adresses de redirection (majessc.gov.mr : « Host: …:443 » relançait la redirection) ; 1.5.0 : cookies conservés pendant les redirections (majessc.gov.mr, boucle 301) ; adresses « /index.php/… » ramenées à la forme sans « /index.php » (23/12/2026)
RACINE = Path(__file__).resolve().parent.parent
DONNEES = RACINE / "data"
ETAT = DONNEES / "etat_sites.json"
TRACE = DONNEES / "derniere_execution_sites.json"
SITES = json.loads((Path(__file__).parent / "sites.json").read_text(encoding="utf-8"))["sites"]

DELAI_ACCESSIBILITE = 25          # secondes (règle de la note méthodologique)
DELAI_SECONDAIRE = 15
MAX_VUES_PAR_SITE = 4000
RECENT = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")   # publications datées récentes : bilinguisme à vérifier
MIN_ITEMS = 3                     # en dessous, le flux ou le plan est jugé non représentatif
HEURES_POINTE = {10, 20}
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 monitoring-hebdomadaire/" + VERSION)
FMT = "%Y-%m-%d %H:%M:%S"

MOTS_MAINTENANCE = re.compile(
    r"maintenance|under construction|en construction|site (?:en|is) (?:cours|temporarily)|"
    r"temporarily unavailable|service unavailable|coming soon|قيد الصيانة|تحت الصيانة|"
    r"الموقع قيد الإنشاء|account suspended|this site can.t be reached|default web site page|"
    r"index of /", re.I)
CHEMINS_RSS = ["/feed", "/rss.xml", "/feed/", "/?feed=rss2", "/ar/rss.xml", "/fr/rss.xml", "/rss"]
CHEMINS_SITEMAP = ["/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml"]
EXCLUS_LIENS = re.compile(
    r"\.(?:jpg|jpeg|png|gif|svg|webp|pdf|docx?|xlsx?|zip|rar|mp4|mp3|css|js|ico)(?:\?|$)|"
    r"/(?:tag|tags|category|categories|categorie|author|page|search|login|user|wp-admin|"
    r"wp-content|feed|contact|contactez|about|a-propos|sitemap)(?:/|$)|[?&](?:lang|page|s)=|#", re.I)
RE_LIEN = re.compile(r'<a\s[^>]*href\s*=\s*["\']([^"\'>\s]+)["\'][^>]*>(.*?)</a>', re.I | re.S)
RE_ALT_RSS = re.compile(r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', re.I)
RE_HREF = re.compile(r'href=["\']([^"\']+)["\']', re.I)
RE_META = re.compile(r'<meta[^>]+http-equiv=["\']?refresh["\']?[^>]+url=([^"\'>\s]+)', re.I)
RE_JSLOC = re.compile(r'(?:window\.|document\.)?location(?:\.href)?\s*=\s*["\']([^"\']+)["\']', re.I)
RE_TITRE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)


def maintenant() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def texte(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())


def sans_port_defaut(url: str) -> str:
    """Retire le port par défaut écrit dans une adresse (https://x:443/ → https://x/, http://x:80/ → http://x/).
    urllib l'enverrait dans l'en-tête Host (« x:443 »), que certains sites ne reconnaissent pas et redirigent
    de nouveau, jusqu'à la boucle (majessc.gov.mr : / → http://…/ar/ → https://…:443/ar/ → …)."""
    p = urllib.parse.urlsplit(url)
    if (p.scheme == "https" and p.port == 443) or (p.scheme == "http" and p.port == 80):
        hote = p.hostname if ":" not in (p.hostname or "") else "[" + p.hostname + "]"
        return urllib.parse.urlunsplit((p.scheme, hote, p.path, p.query, p.fragment))
    return url


class Redirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, sans_port_defaut(newurl))


def ouvrir(url: str, delai: float, verifier: bool = True):
    ctx = ssl.create_default_context()
    if not verifier:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ar,fr;q=0.8"})
    # un pot à cookies propre à chaque ouverture : certains sites posent un cookie puis redirigent vers eux-mêmes
    # (majessc.gov.mr) ; sans lui, la redirection boucle et finit en « HTTP 301 »
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                         urllib.request.HTTPSHandler(context=ctx), Redirection())
    debut = time.monotonic()
    with opener.open(req, timeout=delai) as r:
        corps = r.read(3_000_000)
        return {"code": r.status, "url_finale": r.geturl(), "corps": corps.decode("utf-8", "replace"),
                "type": r.headers.get("Content-Type", ""), "ms": int((time.monotonic() - debut) * 1000)}


def certificat(hote: str) -> dict:
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((hote, 443), timeout=10) as s:
            with ctx.wrap_socket(s, server_hostname=hote) as t:
                fin = datetime.strptime(t.getpeercert()["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        return {"cert_valide": True, "cert_expire": fin.strftime("%Y-%m-%d"),
                "cert_jours_restants": (fin - maintenant()).days}
    except ssl.SSLCertVerificationError as e:
        return {"cert_valide": False, "cert_erreur": (e.verify_message or str(e))[:120]}
    except Exception as e:  # pas de HTTPS, port fermé, délai…
        return {"cert_valide": None, "cert_erreur": type(e).__name__ + ": " + str(e)[:100]}


def mesurer(domaine: str) -> tuple[dict, dict | None]:
    """Retourne (mesure, page d'accueil ou None)."""
    m = {"domaine": domaine}
    m.update(certificat(domaine))
    page, erreurs = None, []
    essais = [("https://" + domaine + "/", True)]
    if m.get("cert_valide") is False:
        essais.append(("https://" + domaine + "/", False))
    essais.append(("http://" + domaine + "/", True))
    for url, verifier in essais:
        try:
            page = ouvrir(url, DELAI_ACCESSIBILITE, verifier)
            m["url_testee"] = url
            if len(page["corps"]) < 3000:
                cible = RE_META.search(page["corps"]) or RE_JSLOC.search(page["corps"])
                if cible:
                    suite = ouvrir(urllib.parse.urljoin(page["url_finale"], html.unescape(cible.group(1))),
                                   DELAI_ACCESSIBILITE, verifier)
                    suite["ms"] += page["ms"]
                    page = suite
                    m["redirection_page"] = True
            break
        except urllib.error.HTTPError as e:
            m.update({"url_testee": url, "code_http": e.code})
            erreurs.append(f"{url} HTTP {e.code}")
            try:   # une page d'erreur peut annoncer une maintenance (ex. Primature : 503 « الموقع قيد الصيانة »)
                corps = e.read(200_000).decode("utf-8", "replace")
                if MOTS_MAINTENANCE.search(texte(corps)[:3000]):
                    m["maintenance"] = True
                    m["titre_page"] = texte((RE_TITRE.search(corps) or [None, ""])[1])[:150]
            except Exception:
                pass
            break
        except Exception as e:
            erreurs.append(f"{url} {type(e).__name__}: {str(e)[:80]}")
    if page:
        titre = texte((RE_TITRE.search(page["corps"]) or [None, ""])[1])[:150]
        maint = bool(MOTS_MAINTENANCE.search(titre)) or (
            len(page["corps"]) < 4000 and bool(MOTS_MAINTENANCE.search(texte(page["corps"]))))
        m.update({
            "code_http": page["code"], "temps_ms": page["ms"], "url_finale": page["url_finale"],
            "https_final": page["url_finale"].startswith("https://"),
            "redirection_externe": urllib.parse.urlparse(page["url_finale"]).hostname not in (domaine, "www." + domaine),
            "taille_octets": len(page["corps"].encode("utf-8")), "titre_page": titre, "maintenance": maint,
        })
        m["accessible"] = 200 <= page["code"] < 400 and not maint
    else:
        m["accessible"] = False
    if erreurs:
        m["erreurs"] = erreurs
    return m, page


def date_iso(valeur: str | None) -> str | None:
    if not valeur:
        return None
    valeur = valeur.strip()
    try:
        d = parsedate_to_datetime(valeur)
    except Exception:
        try:
            d = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime(FMT)


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def lire_rss(corps: str) -> list[dict]:
    racine = ET.fromstring(corps.encode("utf-8"))
    sortie = []
    for el in racine.iter():
        if local(el.tag) not in ("item", "entry"):
            continue
        champs = {local(c.tag): c for c in el}
        lien = champs.get("link")
        url = (lien.text or "").strip() if lien is not None else ""
        if lien is not None and not url:
            url = lien.attrib.get("href", "")
        quand = None
        for cle in ("pubdate", "published", "updated", "date"):
            if cle in champs:
                quand = date_iso(champs[cle].text)
                if quand:
                    break
        if url:
            sortie.append({"url": url, "titre": texte(champs["title"].text if "title" in champs else ""),
                           "publie_a": quand, "precision": "date_rss" if quand else "premiere_vue"})
    return sortie


def lire_sitemap(base: str, corps: str, profondeur: int = 0) -> list[dict]:
    racine = ET.fromstring(corps.encode("utf-8"))
    if local(racine.tag) == "sitemapindex" and profondeur == 0:
        enfants = []
        for sm in racine:
            loc = next((c.text for c in sm if local(c.tag) == "loc"), None)
            mod = next((c.text for c in sm if local(c.tag) == "lastmod"), None)
            if loc:
                enfants.append((date_iso(mod) or "", loc.strip()))
        sortie = []
        for _, loc in sorted(enfants, reverse=True)[:3]:   # les 3 sous-plans les plus récents
            try:
                sortie += lire_sitemap(base, ouvrir(loc, DELAI_SECONDAIRE)["corps"], 1)
            except Exception:
                pass
        return sortie
    sortie = []
    for u in racine:
        loc = next((c.text for c in u if local(c.tag) == "loc"), None)
        mod = next((c.text for c in u if local(c.tag) == "lastmod"), None)
        if loc:
            q = date_iso(mod)
            sortie.append({"url": loc.strip(), "titre": "", "publie_a": q,
                           "precision": "lastmod_sitemap" if q else "premiere_vue"})
    return sortie


PARAMS_SUIVI = re.compile(r"^(?:utm_.*|fbclid|gclid|mc_cid|mc_eid)$", re.I)
RE_ZONE = re.compile(r"<(nav|header|footer)\b.*?</\1>|<(?:ul|div)[^>]+(?:class|id)=[\"'][^\"']*(?:menu|nav|breadcrumb)[^\"']*[\"'][^>]*>.*?</(?:ul|div)>", re.I | re.S)


RE_OUVRANT_MENU = re.compile(r"<(nav|header|footer)\b|<(ul|div)\b[^>]*(?:class|id)=[\"'][^\"']*(?:menu|nav|breadcrumb)[^\"']*[\"']", re.I)


def zones_menu(corps: str) -> list[tuple[int, int]]:
    """Plages du code occupées par les menus, en tenant compte des listes imbriquées."""
    zones = []
    for m in RE_OUVRANT_MENU.finditer(corps):
        balise = (m.group(1) or m.group(2)).lower()
        rx = re.compile(rf"<(/?){balise}\b", re.I)
        niveau, fin = 0, len(corps)
        for t in rx.finditer(corps, m.start()):
            niveau += -1 if t.group(1) else 1
            if niveau == 0:
                fin = t.end()
                break
        zones.append((m.start(), fin))
    return zones


def normaliser(url: str) -> str:
    """Forme unique d'une adresse : https, sans www, sans port, sans « /index.php », sans barre finale,
    sans paramètres de suivi, caractères décodés."""
    p = urllib.parse.urlsplit(url.strip())
    hote = (p.hostname or "").lower()
    if hote.startswith("www."):
        hote = hote[4:]
    chemin = urllib.parse.unquote(p.path or "/")
    if chemin == "/index.php" or chemin.startswith("/index.php/"):   # même page avec ou sans « /index.php »
        chemin = chemin[len("/index.php"):] or "/"
    if len(chemin) > 1:
        chemin = chemin.rstrip("/")
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if not PARAMS_SUIVI.match(k)]
    requete = urllib.parse.unquote(urllib.parse.urlencode(sorted(q)))
    return "https://" + hote + chemin + ("?" + requete if requete else "")


def domaine_de(url: str) -> str:
    h = (urllib.parse.urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def liens_accueil(page: dict, domaine: str) -> list[dict]:
    sortie, vus = [], set()
    zones = zones_menu(page["corps"])
    for m_lien in RE_LIEN.finditer(page["corps"]):
        href, contenu = m_lien.group(1), m_lien.group(2)
        dans_menu = any(a <= m_lien.start() < b for a, b in zones)
        url = urllib.parse.urljoin(page["url_finale"], html.unescape(href)).split("#")[0]
        p = urllib.parse.urlparse(url)
        if p.scheme not in ("http", "https") or not p.hostname or not p.hostname.endswith(domaine):
            continue
        # adresses d'article portées par la requête (?q=node/1827, ./?titre-de-l-article) : on garde la requête
        if EXCLUS_LIENS.search(url) or (p.path.strip("/") in ("", "ar", "fr", "en", "index.php") and not p.query):
            continue
        titre = texte(contenu)
        # un article a en général un titre de plusieurs mots ou un chemin long
        if len(titre) < 20 and len(p.path) < 25:
            continue
        if url not in vus:
            vus.add(url)
            sortie.append({"url": url, "titre": titre[:300], "publie_a": None, "precision": "premiere_vue",
                           "zone": "menu" if dans_menu else "contenu"})
    return sortie


RE_DATES_CACHEES = [
    re.compile(r'"datePublished"\s*:\s*"([^"]+)"'),
    re.compile(r'<meta[^>]+(?:property|name)=["\'](?:article:published_time|og:published_time|date|DC\.date(?:\.issued)?|dcterms\.created|pubdate)["\'][^>]+content=["\']([^"\']+)', re.I),
    re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:article:published_time|og:published_time|date|DC\.date)["\']', re.I),
    re.compile(r'<time[^>]+datetime=["\']([^"\']+)', re.I),
]
RE_ALTERNATE = re.compile(r'<(?:link|a)\b[^>]*hreflang=["\'](ar|fr)[^"\']*["\'][^>]*>', re.I)
RE_DATE_URL = re.compile(r"/(20\d\d)[/-](\d\d)[/-](\d\d)(?:/|$|-)")
RE_OG_TITRE = re.compile(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', re.I)


def fiche_article(url: str) -> dict:
    """Ouvre la page d'une publication une seule fois : date cachée, versions
    dans l'autre langue (hreflang), titre si la page d'accueil n'en donnait pas."""
    f = {"url_norm": normaliser(url)}
    m = RE_DATE_URL.search(urllib.parse.unquote(url))
    if m:
        f["date_cachee"], f["source_date"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)} 00:00:00", "adresse"
    try:
        r = ouvrir(url, DELAI_SECONDAIRE)
    except Exception as e:
        f["erreur"] = type(e).__name__
        return f
    corps = r["corps"]
    for rx in RE_DATES_CACHEES:
        m = rx.search(corps)
        if m and date_iso(m.group(1)):
            f["date_cachee"], f["source_date"] = date_iso(m.group(1)), "code_page"
            break
    alt = {}
    for tag in RE_ALTERNATE.finditer(corps):
        h = RE_HREF.search(tag.group(0))
        if h:
            alt[tag.group(1).lower()] = normaliser(urllib.parse.urljoin(r["url_finale"], html.unescape(h.group(1))))
    if alt:
        f["versions"] = alt
    t = RE_OG_TITRE.search(corps) or RE_TITRE.search(corps)
    if t:
        f["titre_page"] = texte(t.group(1))[:300]
    # Vérifier la version déclarée dans l'autre langue : elle doit exister et être
    # réellement écrite dans cette langue (pas une page non traduite)
    propre = "ar" if len(re.findall(r"[\u0600-\u06FF]", f.get("titre_page", ""))) >= len(re.findall(r"[A-Za-zÀ-ÿ]", f.get("titre_page", ""))) else "fr"
    autre = "fr" if propre == "ar" else "ar"
    cible = alt.get(autre)
    if cible and cible != f["url_norm"]:
        try:
            v = ouvrir(cible, DELAI_SECONDAIRE)
            tv = RE_OG_TITRE.search(v["corps"]) or RE_TITRE.search(v["corps"])
            titre_v = texte(tv.group(1))[:300] if tv else ""
            ecrit_ar = len(re.findall(r"[\u0600-\u06FF]", titre_v)) >= len(re.findall(r"[A-Za-zÀ-ÿ]", titre_v))
            if titre_v and (ecrit_ar == (autre == "ar")) and titre_v != f.get("titre_page"):
                f["version_verifiee"] = {"langue": autre, "url": cible, "titre": titre_v}
        except Exception:
            pass
    return f


def publications(domaine: str, page: dict | None) -> tuple[str, list[dict], list[str]]:
    if not page:
        return "aucune", [], []
    if domaine_de(page["url_finale"]) != domaine:
        return "redirection:" + domaine_de(page["url_finale"]), [], ["le site renvoie vers un autre domaine"]
    base = page["url_finale"]
    notes = []
    candidats = [urllib.parse.urljoin(base, h) for tag in RE_ALT_RSS.findall(page["corps"])
                 for h in RE_HREF.findall(tag)[:1]]
    candidats += [urllib.parse.urljoin(base, c) for c in CHEMINS_RSS]
    for url in dict.fromkeys(candidats):
        try:
            r = ouvrir(url, DELAI_SECONDAIRE)
            if "<rss" in r["corps"][:2000] or "<feed" in r["corps"][:2000]:
                items = lire_rss(r["corps"])
                if len(items) >= MIN_ITEMS:
                    return "rss:" + url, items, notes
        except Exception as e:
            notes.append(f"rss {url}: {type(e).__name__}")
    for chemin in CHEMINS_SITEMAP:
        url = urllib.parse.urljoin(base, chemin)
        try:
            r = ouvrir(url, DELAI_SECONDAIRE)
            if "<urlset" in r["corps"][:3000] or "<sitemapindex" in r["corps"][:3000]:
                items = lire_sitemap(base, r["corps"])
                if len(items) >= MIN_ITEMS:
                    return "sitemap:" + url, items, notes
        except Exception as e:
            notes.append(f"sitemap {url}: {type(e).__name__}")
    return "accueil", liens_accueil(page, domaine), notes


def traiter(site: dict) -> dict:
    try:
        return _traiter(site)
    except Exception as e:  # un site défaillant ne doit jamais bloquer les autres
        return {"mesure": {"n": site["n"], "domaine": site["domaine"], "accessible": False,
                           "methode_publications": "aucune",
                           "erreurs": [f"interne {type(e).__name__}: {str(e)[:120]}"]}, "items": []}


def _traiter(site: dict) -> dict:
    debut = time.monotonic()
    mesure, page = mesurer(site["domaine"])
    methode, items, notes = publications(site["domaine"], page)
    items = [dict(it, url_norm=normaliser(it["url"])) for it in items
             if domaine_de(it["url"]) == site["domaine"] or domaine_de(it["url"]).endswith("." + site["domaine"])]
    mesure.update({"n": site["n"], "methode_publications": methode})
    if notes:
        mesure["notes_publications"] = notes[:6]
    mesure["duree_s"] = round(time.monotonic() - debut, 1)
    return {"mesure": mesure, "items": items}


def main() -> int:
    debut = maintenant()
    etat = json.loads(ETAT.read_text(encoding="utf-8")) if ETAT.exists() else {"vues": {}, "normalise": True}
    if not etat.get("normalise"):   # migration v1.3.0 : clés des adresses déjà vues mises sous forme unique
        etat["vues"] = {k: {normaliser(u): t for u, t in v.items()} for k, v in etat["vues"].items()}
        etat["normalise"] = True
    with cf.ThreadPoolExecutor(max_workers=10) as ex:
        resultats = list(ex.map(traiter, SITES))

    mesures, nouvelles = [], []
    for site, res in zip(SITES, resultats):
        m = res["mesure"]
        m.update({"vu_a": debut.strftime(FMT), "heure_pointe": debut.hour in HEURES_POINTE})
        mesures.append(m)
        cle = str(site["n"])
        methode = m["methode_publications"].split(":")[0]
        methodes = etat.setdefault("methodes", {})
        amorce = not etat["vues"].get(cle) or (methode != "aucune" and methodes.get(cle) not in (None, methode))
        if methode != "aucune":
            methodes[cle] = methode
        vues = etat["vues"].setdefault(cle, {})
        n_nouv = 0
        for it in res["items"]:
            if it["url_norm"] in vues or it["url"] in vues:
                continue
            vues[it["url_norm"]] = debut.strftime(FMT)
            n_nouv += 1
            it.update({"n": site["n"], "domaine": site["domaine"], "vu_a": debut.strftime(FMT),
                       "amorce": amorce, "methode": m["methode_publications"].split(":")[0]})
            nouvelles.append(it)
        m["nouvelles_publications"] = n_nouv
        if len(vues) > MAX_VUES_PAR_SITE:
            etat["vues"][cle] = dict(sorted(vues.items(), key=lambda kv: kv[1])[-MAX_VUES_PAR_SITE:])

    # Fiches d'article : chaque publication sans date est ouverte une fois (6 par site et par passage)
    deja_fiche = etat.setdefault("fiches", {})
    if not etat.get("revision_bilingue"):   # pages ouvertes avant la vérification des versions : à rouvrir
        for f in sorted((DONNEES / "sites" / "fiches").glob("*/*.jsonl")):
            for l in f.read_text(encoding="utf-8").splitlines():
                d = json.loads(l)
                if d.get("versions") and "version_verifiee" not in d:
                    deja_fiche.pop(d["url_norm"], None)
        etat["revision_bilingue"] = True
    a_ouvrir = []
    for f in sorted((DONNEES / "sites" / "publications").glob("*/*.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():
            d = json.loads(l)
            u = d.get("url_norm") or normaliser(d["url"])
            if d.get("zone") != "menu" and u not in deja_fiche and (not d.get("publie_a") or d["publie_a"] >= RECENT):
                a_ouvrir.append((d["n"], d["url"], u))
    for it in nouvelles:
        if it.get("zone") != "menu" and it["url_norm"] not in deja_fiche and (not it.get("publie_a") or it["publie_a"] >= RECENT):
            a_ouvrir.append((it["n"], it["url"], it["url_norm"]))
    inaccessibles = {m["n"] for m in mesures if not m["accessible"]}
    a_ouvrir = list(dict.fromkeys(a_ouvrir))
    par_site, choix = {}, []
    for n, url, u in reversed(a_ouvrir):            # les plus récentes d'abord
        if n in inaccessibles or par_site.get(n, 0) >= 6 or any(c[2] == u for c in choix):
            continue
        par_site[n] = par_site.get(n, 0) + 1
        choix.append((n, url, u))
    with cf.ThreadPoolExecutor(max_workers=10) as ex:
        fiches = list(ex.map(lambda c: dict(fiche_article(c[1]), n=c[0], vu_a=debut.strftime(FMT)), choix))
    for f in fiches:
        deja_fiche[f["url_norm"]] = debut.strftime(FMT)

    jour, heure = debut.strftime("%Y-%m-%d"), debut.strftime("%H%M%S")
    for nom, lignes in (("mesures", mesures), ("publications", nouvelles), ("fiches", fiches)):
        if not lignes:
            continue
        dossier = DONNEES / "sites" / nom / jour
        dossier.mkdir(parents=True, exist_ok=True)
        with (dossier / f"{heure}.jsonl").open("w", encoding="utf-8") as f:
            for l in lignes:
                f.write(json.dumps(l, ensure_ascii=False) + "\n")

    etat["version"] = VERSION
    ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    bilan = {"accessibles": sum(m["accessible"] for m in mesures), "sites": len(mesures),
             "nouvelles_publications": len(nouvelles), "fiches_ouvertes": len(fiches),
             "inaccessibles": [m["domaine"] for m in mesures if not m["accessible"]]}
    TRACE.write_text(json.dumps({"collecte": "sites", "version": VERSION, "debut": debut.strftime(FMT),
                                 "fin": maintenant().strftime(FMT), "bilan": bilan}, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    ecrire_tableau(debut, mesures, nouvelles)
    print(json.dumps(bilan, ensure_ascii=False))
    return 0


def ecrire_tableau(debut: datetime, mesures: list[dict], nouvelles: list[dict]) -> None:
    """Tableau lisible (Markdown, affiché par GitHub) du dernier passage."""
    ok = sum(m["accessible"] for m in mesures)
    l = [f"# Sites institutionnels — dernier passage : {debut.strftime('%d/%m/%Y à %H:%M')} (heure de Nouakchott)", "",
         f"**{ok} sites accessibles sur {len(mesures)}.** Mise à jour automatique toutes les heures (minute 23).", "",
         "| N° | Site | État | Temps de réponse | Certificat HTTPS | Relevé des publications | Nouvelles adresses |",
         "|---|---|---|---|---|---|---|"]
    for m in sorted(mesures, key=lambda x: x["n"]):
        if m["accessible"]:
            etat = "✅ accessible"
        elif m.get("maintenance"):
            etat = "⚠️ page de maintenance" + (f" (erreur {m['code_http']})" if m.get("code_http") and m["code_http"] >= 400 else "")
        elif m.get("code_http"):
            etat = f"❌ erreur {m['code_http']}"
        else:
            etat = "❌ pas de réponse en 25 s" if any("Timeout" in e for e in m.get("erreurs", [])) else "❌ inaccessible"
        temps = f"{m['temps_ms'] / 1000:.1f} s".replace(".", ",") if m.get("temps_ms") else "—"
        if m.get("cert_valide") is True:
            cert = f"valide ({m['cert_jours_restants']} jours restants)"
        elif m.get("cert_valide") is False:
            cert = "❌ invalide"
        else:
            cert = "pas de HTTPS"
        meth = {"rss": "flux RSS", "sitemap": "plan du site", "accueil": "page d'accueil"}.get(
            m["methode_publications"].split(":")[0], "—")
        l.append(f"| {m['n']} | {m['domaine']} | {etat} | {temps} | {cert} | {meth} | {m.get('nouvelles_publications', 0)} |")
    recentes = [p for p in nouvelles if not p.get("amorce")]
    l += ["", "## Nouvelles publications relevées à ce passage", ""]
    if recentes:
        l += [f"- n°{p['n']} {p['domaine']} : [{(p['titre'] or p['url'])[:120]}]({p['url']})" for p in recentes[:60]]
    else:
        l.append("Aucune nouvelle publication depuis le passage précédent.")
    l += ["", "*Les adresses déjà en ligne au premier relevé (« amorce ») ne figurent pas ici.*"]
    (DONNEES / "TABLEAU_SITES.md").write_text("\n".join(l) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
