#!/usr/bin/env python3
"""Calcul des publications des sites institutionnels — programme figé (option C).

Pour une semaine (vendredi 00h00 -> vendredi 00h00, UTC = heure de Nouakchott),
et pour chaque structure :
  - publications       : nombre de publications ; un article publié en arabe
                         ET en français compte pour UNE publication ;
  - dont_bilingues     : publications parues dans les deux langues ;
  - jours_publication  : jours de la semaine avec au moins une publication
                         (sert au calcul des « jours sans publication, tous canaux ») ;
  - precision          : d'où vient la date de chaque publication.
Les cas que le programme ne peut pas trancher sont listés à part (« douteux »).

Règles (décisions du 05/12/2026) :
  - toute publication compte, quel que soit son contenu ; seuls les liens
    permanents du site (menu, en-tête, pied de page) sont écartés ;
  - date : celle du site (flux RSS, plan du site, code de la page, adresse),
    sinon l'heure de première détection (relevé horaire, à 1 heure près) ;
  - les adresses présentes dès le premier relevé (« amorce ») sans date du
    site ne sont pas comptées : on ne peut pas savoir quand elles ont paru ;
  - doublons : adresse mise sous forme unique ; même titre, même site,
    même jour = une seule publication ;
  - une publication n'est comptée que pour la structure propriétaire du domaine.

Usage : python3 calcul_sites.py --depot DOSSIER [--semaine AAAA-MM-JJ] [--sortie FICHIER]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

VERSION = "1.6.0"  # 1.6.0 : seules les adresses détectées avant le vendredi de clôture à 07:00 UTC sont retenues (option --jusqua), pour qu’un recalcul redonne les mêmes chiffres (décision du 25/12/2026) ; 1.5.0 : adresses « /index.php » = même publication ; dates de page communes à tout un site écartées ; version « traduite » qui renvoie à l'accueil écartée
FMT = "%Y-%m-%d %H:%M:%S"
RE_ARABE = re.compile(r"[؀-ۿ]")
RE_LATIN = re.compile(r"[A-Za-zÀ-ÿ]")
RE_CHIFFRES = re.compile(r"\d{2,}")
RE_ID = re.compile(r"(?:node/|[?&]p=|[?&]id=|/)(\d{2,})(?:$|[/?&#-])")
CHEMINS_STRUCTURE = re.compile(
    r"/(?:contact|contactez|a-propos|about|presentation|organigramme|mission|historique|ministre|ministere|"
    r"الوزارة|الوزير|الهيكل|المديريات|اتصل|politique|conditions|mentions|faq|liens|annuaire)(?:$|[/_-])", re.I)
SEUIL_DOUTE = timedelta(hours=24)
SEUIL_DATE_COMMUNE = 5          # une même date de page sur 5 adresses ou plus d'un site : date du gabarit, pas de l'article


def canon(u: str) -> str:
    """Même publication à l'adresse près : « /index.php/ar/node/12 » = « /ar/node/12 » (sites Drupal)."""
    return re.sub(r"/index\.php(?=/|$)", "", u).rstrip("/") or u


def accueil(u: str) -> bool:
    """Adresse de la page d'accueil (éventuellement dans une langue) : jamais la traduction d'un article."""
    chemin = re.sub(r"^https?://[^/]+", "", canon(u))
    chemin = re.sub(r"^/(ar|fr|en)(?=/|$)", "", chemin)
    return chemin.strip("/") in ("", "home", "accueil", "fr", "ar")


def utc(t: str) -> datetime:
    return datetime.strptime(t, FMT).replace(tzinfo=timezone.utc)


def debut_semaine(d: datetime) -> datetime:
    j = d.replace(hour=0, minute=0, second=0, microsecond=0)
    return j - timedelta(days=(j.weekday() - 4) % 7)


def langue(titre: str, url: str) -> str:
    a, l = len(RE_ARABE.findall(titre or "")), len(RE_LATIN.findall(titre or ""))
    if a or l:
        return "ar" if a >= l else "fr"
    u = url.lower()
    if "/ar/" in u or u.endswith("/ar"):
        return "ar"
    if "/fr/" in u or u.endswith("/fr"):
        return "fr"
    return "?"


def norm_titre(t: str) -> str:
    t = unicodedata.normalize("NFKC", t or "").lower()
    t = re.sub(r"[ـً-ْ]", "", t)
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


def cle_traduction(url: str) -> str | None:
    """Adresse débarrassée de la langue : /ar/node/1156 et /fr/node/1156 -> même clé."""
    u = re.sub(r"/(ar|fr|en)(?=/|$)", "/", url)
    u = re.sub(r"([?&])lang=(ar|fr)", r"\1", u)
    return u.rstrip("/") if u != url else None


def charger(depot: Path):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collecte"))   # code figé, pas celui du dépôt de données
    from collecte_sites import normaliser        # même mise en forme que la collecte
    pubs, fiches = {}, {}
    for f in sorted((depot / "data" / "sites" / "publications").glob("*/*.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():
            d = json.loads(l)
            u = d.get("url_norm") or normaliser(d["url"])
            pubs.setdefault((d["n"], u), d)          # la première détection fait foi
    for f in sorted((depot / "data" / "sites" / "fiches").glob("*/*.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():
            d = json.loads(l)
            fiches[d["url_norm"]] = d
    return pubs, fiches


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--depot", required=True)
    ap.add_argument("--semaine", default="")
    ap.add_argument("--sortie", default="")
    ap.add_argument("--registre", default="", help="chemin du registre des publications comptées (sur le Mac, dans le dossier du projet)")
    ap.add_argument("--enregistrer", action="store_true",
                    help="au moment du rapport : inscrire les publications comptées au registre (data/sites/registre.json)")
    ap.add_argument("--jusqua", default="", help="ne retenir que les adresses détectées avant ce moment (AAAA-MM-JJTHH:MM:SSZ) ; "
                    "par défaut, le vendredi de clôture à 07:00 UTC, heure de la compilation : un recalcul ultérieur redonne les mêmes chiffres")
    a = ap.parse_args()
    depot = Path(a.depot)
    sites = json.loads((depot / "collecte" / "sites.json").read_text(encoding="utf-8"))["sites"]
    domaine = {s["n"]: s["domaine"] for s in sites}
    maintenant = datetime.now(timezone.utc)
    debut = (datetime.strptime(a.semaine, "%Y-%m-%d").replace(tzinfo=timezone.utc)
             if a.semaine else debut_semaine(maintenant))
    fin = debut + timedelta(days=7)

    pubs, fiches = charger(depot)
    limite = utc(a.jusqua) if a.jusqua else fin + timedelta(hours=7)   # décision du 25/12/2026 : chiffres reproductibles
    tardives = {k for k, d in pubs.items() if utc(d["vu_a"]) >= limite}
    pubs = {k: d for k, d in pubs.items() if k not in tardives}
    chemin_registre = Path(a.registre) if a.registre else depot / "data" / "sites" / "registre.json"
    registre = json.loads(chemin_registre.read_text(encoding="utf-8")) if chemin_registre.exists() else {}
    cle_semaine = debut.strftime("%Y-%m-%d")
    reg_canon = {}
    for k, v in registre.items():
        reg_canon.setdefault(canon(k), set()).add(v)
    premiere = {}                                # (n, adresse sans /index.php) -> première adresse détectée
    for (n, u), d in sorted(pubs.items(), key=lambda kv: kv[1]["vu_a"]):
        premiere.setdefault((n, canon(u)), u)
    dates_site = {}                              # (domaine, date de page) -> adresses
    for u, f in fiches.items():
        if f.get("date_cachee"):
            dates_site.setdefault((re.sub(r"^https?://", "", u).split("/")[0], f["date_cachee"]), set()).add(canon(u))
    dates_communes = {k for k, v in dates_site.items() if len(v) >= SEUIL_DATE_COMMUNE}
    ecartees = {"même publication, autre forme d'adresse": 0, "déjà comptée dans un autre rapport": 0, "menu ou page permanente": 0, "amorce sans date du site": 0, "autre domaine": 0,
                "doublon (même titre, même jour)": 0, "hors semaine": 0}
    retenues = []
    for (n, u), d in pubs.items():
        fiche = fiches.get(u, {})
        if premiere.get((n, canon(u))) != u:
            ecartees["même publication, autre forme d'adresse"] += 1
            continue
        if registre.get(u) not in (None, cle_semaine) or (reg_canon.get(canon(u), set()) - {cle_semaine}):
            ecartees["déjà comptée dans un autre rapport"] += 1
            continue
        hote = re.sub(r"^https?://", "", u).split("/")[0]
        if not (hote == domaine.get(n) or hote.endswith("." + str(domaine.get(n)))):
            ecartees["autre domaine"] += 1
            continue
        if d.get("zone") == "menu" or CHEMINS_STRUCTURE.search(u):
            ecartees["menu ou page permanente"] += 1
            continue
        titre = d.get("titre") or fiche.get("titre_page") or ""
        if d.get("publie_a"):
            date, precision = utc(d["publie_a"]), {"date_rss": "date du site (flux RSS)",
                                                  "lastmod_sitemap": "date du site (plan du site)"}.get(d.get("precision"), "date du site")
        elif fiche.get("date_cachee") and (hote, fiche["date_cachee"]) not in dates_communes:
            date, precision = utc(fiche["date_cachee"]), "date du site (" + {"code_page": "code de la page", "adresse": "adresse"}.get(fiche.get("source_date"), "page") + ")"
        elif not d.get("amorce"):
            date, precision = utc(d["vu_a"]), "première détection (à 1 heure près)"
        else:
            ecartees["amorce sans date du site"] += 1
            continue
        if not (debut <= date < fin):
            ecartees["hors semaine"] += 1
            continue
        retenues.append({"n": n, "url": u, "titre": titre, "date": date, "precision": precision,
                         "langue": langue(titre, u),
                         "versions": {lg: v for lg, v in fiche.get("versions", {}).items() if not accueil(v)},
                         "version_verifiee": (fiche.get("version_verifiee")
                                              if fiche.get("version_verifiee") and not accueil(fiche["version_verifiee"]["url"]) else None)})

    # Doublons : même structure, même titre, même jour
    vus, uniques = set(), []
    for p in sorted(retenues, key=lambda x: x["date"]):
        k = (p["n"], norm_titre(p["titre"]), p["date"].date())
        if p["titre"] and k in vus:
            ecartees["doublon (même titre, même jour)"] += 1
            continue
        vus.add(k)
        uniques.append(p)

    # Appariement arabe / français
    par_url = {p["url"]: p for p in uniques}
    paire = {}                                   # url -> (url de l'autre langue, preuve)
    for p in uniques:                            # a. traduction déclarée par le site
        for lg, autre in p["versions"].items():
            if autre != p["url"] and autre in par_url and par_url[autre]["n"] == p["n"] and lg != p["langue"]:
                paire[p["url"]], paire[autre] = (autre, "déclarée par le site"), (p["url"], "déclarée par le site")
    cles = {}
    for p in uniques:                            # b. même adresse à la langue près
        c = cle_traduction(p["url"])
        if c and p["url"] not in paire:
            cles.setdefault((p["n"], c), []).append(p)
    for groupe in cles.values():
        ar = [p for p in groupe if p["langue"] == "ar"]
        fr = [p for p in groupe if p["langue"] == "fr"]
        if len(ar) == 1 and len(fr) == 1:
            paire[ar[0]["url"]], paire[fr[0]["url"]] = (fr[0]["url"], "même adresse"), (ar[0]["url"], "même adresse")
    usage_versions = {}                          # une même « traduction » pour plusieurs articles n'en est pas une
    for p in uniques:
        if p.get("version_verifiee"):
            usage_versions.setdefault(canon(p["version_verifiee"]["url"]), set()).add(p["url"])
    for p in uniques:                            # a bis. version déclarée et vérifiée, même si l'autre
        v = p.get("version_verifiee")            #        langue n'a pas été relevée séparément
        if p["url"] not in paire and v and v["langue"] != p["langue"] and len(usage_versions[canon(v["url"])]) == 1:
            paire[p["url"]] = (v["url"], "déclarée par le site et vérifiée")
    douteux = []                                 # c. indices : même jour, mêmes nombres
    seules = [p for p in uniques if p["url"] not in paire]
    for p in seules:
        if p["langue"] != "ar":
            continue
        nb = set(RE_CHIFFRES.findall(p["titre"]))
        for q in seules:
            if q["n"] == p["n"] and q["langue"] == "fr" and abs(q["date"] - p["date"]) <= SEUIL_DOUTE:
                commun = nb & set(RE_CHIFFRES.findall(q["titre"]))
                if commun:
                    douteux.append({"n": p["n"], "ar": p["url"], "titre_ar": p["titre"], "fr": q["url"],
                                    "titre_fr": q["titre"], "indice": "même jour, nombres communs : " + ", ".join(sorted(commun))})

    # Agrégation par structure
    resultat = {}
    for s in sites:
        n = s["n"]
        mine = [p for p in uniques if p["n"] == n]
        comptees, bilingues = set(), 0
        for p in mine:
            if p["url"] in comptees:
                continue
            comptees.add(p["url"])
            if p["url"] in paire:
                comptees.add(paire[p["url"]][0])
                bilingues += 1
        nb_pub = sum(1 for p in mine if p["url"] not in paire) + bilingues
        resultat[str(n)] = {
            "domaine": s["domaine"], "publications": nb_pub, "dont_bilingues": bilingues,
            "arabe_seul": sum(1 for p in mine if p["url"] not in paire and p["langue"] == "ar"),
            "francais_seul": sum(1 for p in mine if p["url"] not in paire and p["langue"] == "fr"),
            "jours_publication": sorted({p["date"].strftime("%Y-%m-%d") for p in mine}),
            "precision": {k: sum(1 for p in mine if p["precision"] == k) for k in sorted({p["precision"] for p in mine})},
            "douteux": sum(1 for d in douteux if d["n"] == n),
        }
    sortie = {
        "programme": f"calcul_sites v{VERSION}", "calcule_le": maintenant.strftime(FMT),
        "semaine": {"debut": debut.strftime(FMT), "fin": fin.strftime(FMT)},
        "structures": resultat, "douteux": douteux, "ecartees": ecartees,
        "detail": [{"n": p["n"], "url": p["url"], "titre": p["titre"], "date": p["date"].strftime(FMT),
                    "precision": p["precision"], "langue": p["langue"],
                    "paire": paire.get(p["url"], (None, None))[0], "preuve_paire": paire.get(p["url"], (None, None))[1]}
                   for p in uniques],
    }
    if a.enregistrer:
        for p in uniques:
            registre.setdefault(p["url"], cle_semaine)
            if p["url"] in paire:
                registre.setdefault(paire[p["url"]][0], cle_semaine)
        chemin_registre.parent.mkdir(parents=True, exist_ok=True)
        chemin_registre.write_text(json.dumps(registre, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    texte = json.dumps(sortie, ensure_ascii=False, indent=1)
    if a.sortie:
        Path(a.sortie).parent.mkdir(parents=True, exist_ok=True)
        Path(a.sortie).write_text(texte, encoding="utf-8")
        md = [f"# Publications des sites — semaine du {debut:%d/%m/%Y} au {fin - timedelta(days=1):%d/%m/%Y}", "",
              f"*Calcul du {maintenant:%d/%m/%Y à %H:%M} (heure de Nouakchott), programme calcul_sites v{VERSION}. "
              "Un article publié en arabe et en français compte pour une publication.*", "",
              "| N° | Site | Publications | dont bilingues | Jours avec publication | Cas douteux |", "|---|---|---|---|---|---|"]
        for n, r in resultat.items():
            md.append(f"| {n} | {r['domaine']} | {r['publications']} | {r['dont_bilingues']} | {len(r['jours_publication'])} | {r['douteux']} |")
        md += ["", "**Adresses écartées** : " + " ; ".join(f"{k} : {v}" for k, v in ecartees.items())]
        (Path(a.sortie).parent / "PUBLICATIONS_SEMAINE.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    else:
        print(texte)
    return 0


if __name__ == "__main__":
    sys.exit(main())
