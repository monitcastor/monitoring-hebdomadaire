#!/usr/bin/env python3
"""Collecte Rimnow : relève les dépêches publiées dans les flux « آخر الأخبار »
(arabe) et « En direct » (français) de rimnow.com.

Écrit, pour chaque passage, un lot data/lots/AAAA-MM-JJ/HHMMSS.jsonl ne
contenant que les dépêches jamais vues auparavant, puis met à jour
data/etat_rimnow.json (curseurs et empreintes déjà vues) et
data/derniere_execution_rimnow.json (trace du passage).

Heure de référence : UTC (= heure de Nouakchott). Rimnow publie
data-published-at en UTC (vérifié le 05/12/2026).

Aucune dépendance externe : bibliothèque standard Python uniquement.
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

VERSION = "1.2.0"
RACINE = Path(__file__).resolve().parent.parent
DONNEES = RACINE / "data"
ETAT = DONNEES / "etat_rimnow.json"
TRACE = DONNEES / "derniere_execution_rimnow.json"

FLUX = {
    "ar": "https://www.rimnow.com/now.html?Itemid=274&page={page}",
    "fr": "https://www.rimnow.com/now-fr.html?page={page}",
}
PAGES_MAX = 8                # 100 dépêches par page
MARGE = timedelta(hours=2)   # on relit 2 h avant le dernier curseur
GARDE_EMPREINTES = timedelta(days=4)
FENETRE_FRONTIERE = timedelta(minutes=60)

# Médias publics exclus du périmètre « presse » (décision du 05/12/2026).
SOURCES_EXCLUES = {
    "329": "الوكالة الموريتانية للأنباء (AMI)",
    "417": "الوكالة الموريتانية للانباء الرياضية (AMI sport)",
    "602": "الموريتانية (TVM)",
    "603": "إذاعة موريتانيا (Radio Mauritanie)",
}
TITRES_EXCLUS = {
    "الوكالة الموريتانية للأنباء", "الوكالة الموريتانية للانباء الرياضية",
    "الموريتانية", "إذاعة موريتانيا", "AMI", "TVM", "Radio Mauritanie",
    "Agence Mauritanienne d'Information",
}

UA = "Mozilla/5.0 (X11; Linux x86_64) monitoring-hebdomadaire/" + VERSION
RE_LIGNE = re.compile(r'<div class="rss-article-row"([^>]*)>')
RE_ATTR = re.compile(r'data-([a-z-]+)="([^"]*)"')
FMT = "%Y-%m-%d %H:%M:%S"


def maintenant() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def lire_page(url: str, essais: int = 3) -> str:
    derniere = None
    for n in range(essais):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ar,fr"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            derniere = e
            time.sleep(5 * (n + 1))
    raise RuntimeError(f"échec de lecture {url} : {derniere}")


def extraire(page_html: str, lang: str) -> list[dict]:
    sortie = []
    for m in RE_LIGNE.finditer(page_html):
        a = {k: html.unescape(v) for k, v in RE_ATTR.findall(m.group(1))}
        if not a.get("link") or not a.get("published-at"):
            continue
        try:
            publie = datetime.strptime(a["published-at"], FMT).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        sortie.append({
            "empreinte": a.get("link-hash") or a["link"],
            "id_rimnow": a.get("id"),
            "lang": lang,
            "titre": " ".join(a.get("title", "").split()),
            "url": a["link"],
            "source_id": a.get("source-id", ""),
            "source": " ".join(a.get("source-title", "").split()),
            "publie_a": publie,
        })
    return sortie


def exclue(d: dict) -> bool:
    return d["source_id"] in SOURCES_EXCLUES or d["source"] in TITRES_EXCLUS


def frontiere(publie: datetime) -> bool:
    """Vrai si la dépêche tombe à moins d'une heure d'une bascule de semaine
    (vendredi 00h00 UTC)."""
    for jours in (0, 1):
        base = (publie + timedelta(days=jours)).replace(hour=0, minute=0, second=0)
        if base.weekday() == 4 and abs(publie - base) <= FENETRE_FRONTIERE:
            return True
    return False


def charger_etat() -> dict:
    if ETAT.exists():
        return json.loads(ETAT.read_text(encoding="utf-8"))
    return {"curseurs": {}, "empreintes": {}}


def main() -> int:
    debut = maintenant()
    etat = charger_etat()
    vues: dict[str, str] = etat.get("empreintes", {})
    nouvelles, bilan, erreurs = [], {}, []

    for lang, gabarit in FLUX.items():
        curseur_txt = etat["curseurs"].get(lang)
        curseur = (datetime.strptime(curseur_txt, FMT).replace(tzinfo=timezone.utc)
                   if curseur_txt else debut - timedelta(hours=24))
        seuil = curseur - MARGE
        pages_max = PAGES_MAX
        depuis = os.environ.get("RATTRAPAGE_DEPUIS", "").strip()
        if depuis:  # rattrapage manuel : relire jusqu'à cette date (AAAA-MM-JJ HH:MM:SS)
            seuil = datetime.strptime(depuis, FMT).replace(tzinfo=timezone.utc)
            pages_max = 40
        lues = exclues = 0
        debordement = False
        plus_recent = curseur
        for page in range(1, pages_max + 1):
            try:
                depeches = extraire(lire_page(gabarit.format(page=page)), lang)
            except RuntimeError as e:
                erreurs.append(str(e))
                break
            if not depeches:
                break
            for d in depeches:
                lues += 1
                if d["empreinte"] in vues:
                    continue
                if exclue(d):
                    exclues += 1
                    vues[d["empreinte"]] = d["publie_a"].strftime(FMT)
                    continue
                vues[d["empreinte"]] = d["publie_a"].strftime(FMT)
                nouvelles.append(d)
                plus_recent = max(plus_recent, d["publie_a"])
            if min(d["publie_a"] for d in depeches) < seuil:
                break
        else:
            debordement = True   # toutes les pages lues sans atteindre le seuil : perte possible
        etat["curseurs"][lang] = plus_recent.strftime(FMT)
        bilan[lang] = {"lues": lues, "exclues": exclues, "debordement": debordement,
                       "nouvelles": sum(1 for d in nouvelles if d["lang"] == lang)}

    # Lot du passage
    lot = None
    if nouvelles:
        dossier = DONNEES / "lots" / debut.strftime("%Y-%m-%d")
        dossier.mkdir(parents=True, exist_ok=True)
        lot = dossier / (debut.strftime("%H%M%S") + ".jsonl")
        with lot.open("w", encoding="utf-8") as f:
            for d in sorted(nouvelles, key=lambda x: x["publie_a"]):
                ligne = dict(d)
                ligne["publie_a"] = d["publie_a"].strftime(FMT)
                ligne["vu_a"] = debut.strftime(FMT)
                ligne["precision"] = "horodatage_rimnow"
                ligne["frontiere"] = frontiere(d["publie_a"])
                f.write(json.dumps(ligne, ensure_ascii=False) + "\n")

    # Purge des empreintes anciennes
    limite = (debut - GARDE_EMPREINTES).strftime(FMT)
    etat["empreintes"] = {k: v for k, v in vues.items() if v >= limite}
    etat["version"] = VERSION
    ETAT.parent.mkdir(parents=True, exist_ok=True)
    ETAT.write_text(json.dumps(etat, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")

    TRACE.write_text(json.dumps({
        "collecte": "rimnow", "version": VERSION,
        "debut": debut.strftime(FMT), "fin": maintenant().strftime(FMT),
        "lot": str(lot.relative_to(RACINE)) if lot else None,
        "bilan": bilan, "erreurs": erreurs,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    # Journal des passages (une ligne par passage) : sert à détecter les trous de collecte
    journal = DONNEES / "journal_rimnow.tsv"
    if not journal.exists():
        journal.write_text("debut\tar_lues\tar_nouvelles\tar_debordement\tfr_lues\tfr_nouvelles\tfr_debordement\terreurs\n", encoding="utf-8")
    with journal.open("a", encoding="utf-8") as f:
        a, b = bilan.get("ar", {}), bilan.get("fr", {})
        f.write("\t".join(str(x) for x in (debut.strftime(FMT), a.get("lues", 0), a.get("nouvelles", 0), int(a.get("debordement", False)),
                                            b.get("lues", 0), b.get("nouvelles", 0), int(b.get("debordement", False)), len(erreurs))) + "\n")
    print(json.dumps({"bilan": bilan, "lot": str(lot) if lot else None, "erreurs": erreurs}, ensure_ascii=False))
    # Échec seulement si aucun des deux flux n'a pu être lu
    return 1 if len(erreurs) >= len(FLUX) and not nouvelles else 0


if __name__ == "__main__":
    sys.exit(main())
