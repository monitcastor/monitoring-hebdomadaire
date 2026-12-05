#!/usr/bin/env python3
"""Calcul des chiffres du rapport hebdomadaire « المرصد » — programme figé.

Tourne sur le Mac (les données Facebook et la presse attribuée n'y quittent
jamais le dossier du projet). Produit un fichier JSON unique dont le
générateur Word reprend chaque chiffre et chaque phrase chiffrée : aucun
chiffre n'est écrit par l'agent.

Entrées
  --dossier   dossier du projet (Monitoring hebdomadaire)
  --depot     copie du dépôt GitHub (collectes publiques : sites, journal)
  --semaine   vendredi de début de semaine, AAAA-MM-JJ
  --numero    numéro du rapport (ex. 2 -> 0002/المرصد)
  [--mesures-archive DOSSIER]  mesures horaires d'accessibilité d'une autre
               source pour combler une période (décision au cas par cas)
Sortie
  --sortie    fichier JSON
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from accords import controle_chiffres, decimal, milliers, nombre_nom, pourcent  # noqa: E402

VERSION = "1.2.0"
FMT = "%Y-%m-%d %H:%M:%S"
HEURES_POINTE = {10, 20}
SANS_SITE = {6, 22}
HORS_GOV = {7, 30}


def utc(t: str) -> datetime:
    t = t.replace("T", " ").replace("Z", "")
    return datetime.strptime(t[:19], FMT).replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- presse
def presse(dossier: Path, debut: datetime, fin: datetime) -> dict:
    f = dossier / "Donnees" / "Presse" / "collecte_rimnow.jsonl"
    res = {n: {"couvertures": 0, "ar": 0, "fr": 0} for n in range(1, 33)}
    if not f.exists():
        return {"etat": "ناقصة", "structures": res}
    vus = set()
    for l in f.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(l)
        except json.JSONDecodeError:
            continue
        if not (debut <= utc(d["date_publication"]) < fin):
            continue
        cle = (d["dept"], d["titre"].strip(), d["source"].strip())
        if cle in vus:            # sécurité : une reprise = un journal, jamais deux fois
            continue
        vus.add(cle)
        r = res[int(d["dept"])]
        r["couvertures"] += 1
        r["ar" if d.get("langue") == "ar" else "fr"] += 1
    return {"etat": "ok", "structures": res}


# ------------------------------------------------------- sites : mesures
def lire_mesures(dossier_mesures: Path, debut: datetime, fin: datetime, archive: bool = False) -> list[dict]:
    out = []
    for f in sorted(dossier_mesures.glob("*/*.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():
            d = json.loads(l)
            if archive:   # format de l'ancienne chaîne
                t = utc(d["t"])
                d = {"n": d["n"], "vu_a": t.strftime(FMT), "accessible": bool(d.get("en_ligne")),
                     "temps_ms": int(d["secondes"] * 1000) if d.get("en_ligne") and d.get("secondes") else None,
                     "cert_expire": (d.get("certificat") or {}).get("expire", "")[:10] or None,
                     "source": "archive"}
            t = utc(d["vu_a"])
            if debut <= t < fin:
                out.append(d)
    return out


def accessibilite(mesures: list[dict], domaines: dict) -> dict:
    # une seule mesure par site et par heure (la nôtre prime sur l'archive)
    par_heure = {}
    for m in sorted(mesures, key=lambda x: x.get("source") == "archive", reverse=True):
        par_heure[(m["n"], m["vu_a"][:13])] = m
    res = {}
    for n, dom in domaines.items():
        ms = [m for (k, _), m in par_heure.items() if k == n]
        if not ms:
            res[n] = {"domaine": dom, "tests": 0}
            continue
        ok = [m for m in ms if m["accessible"]]
        pointe = [m for m in ms if int(m["vu_a"][11:13]) in HEURES_POINTE]
        temps = [m["temps_ms"] for m in ok if m.get("temps_ms")]
        certs = sorted({m.get("cert_expire") for m in ms if m.get("cert_expire")})
        res[n] = {
            "domaine": dom, "tests": len(ms),
            "accessibilite": round(100 * len(ok) / len(ms), 1),
            "accessibilite_pointe": round(100 * sum(m["accessible"] for m in pointe) / len(pointe), 1) if pointe else None,
            "temps_moyen_s": round(statistics.mean(temps) / 1000, 1) if temps else None,
            "certificat_expire": certs[-1] if certs else None,
            "maintenance": sum(1 for m in ms if m.get("maintenance")),
            "redirection": next((m.get("url_finale") for m in ms if m.get("redirection_externe")), None),
            "sources": sorted({m.get("source", "collecte") for m in ms}),
        }
    return res


# ------------------------------------------------------- sites : publications
def publications_sites(depot: Path, debut: datetime, dossier: Path) -> dict:
    registre = dossier / "Donnees" / "registre_publications_sites.json"   # sur le Mac : persiste d'un rapport à l'autre
    sortie = subprocess.run([sys.executable, str(depot / "programmes" / "calcul_sites.py"), "--depot", str(depot),
                             "--semaine", debut.strftime("%Y-%m-%d"), "--registre", str(registre)],
                            capture_output=True, text=True, check=True).stdout
    return json.loads(sortie)


# ---------------------------------------------------------------- facebook
def facebook(dossier: Path, debut: datetime) -> dict:
    """Branché après la mise en place des captures (compte dédié). En attendant : « ناقصة »."""
    f = dossier / "Donnees" / f"Semaine_{debut:%Y-%m-%d}" / "facebook_semaine.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return {"etat": "ناقصة", "structures": {}}


# ---------------------------------------------------------------- phrases
def phrases_resume(r: dict) -> dict:
    """Phrases chiffrées du résumé, écrites par le programme (l'agent n'écrit aucun chiffre)."""
    p = {}
    acc = r["sites"]["accessibilite"]
    pb = [n for n, a in acc.items() if a.get("tests") and a["accessibilite"] < 100]
    p["sites"] = (f"المواقع الإلكترونية: لا يملك {nombre_nom(len(SANS_SITE), 'قطاع')} موقعا إلكترونيا مؤسسيا، "
                  f"ويقع {nombre_nom(len(HORS_GOV), 'موقع')} خارج النطاق الحكومي gov.mr، فيما رُصدت مشاكل تتعلق بالوصول "
                  f"إلى {nombre_nom(len(pb), 'موقع')}.") if pb else ""
    pub = r["sites"]["publications"]["structures"]
    tot = sum(v["publications"] for v in pub.values())
    bil = sum(v["dont_bilingues"] for v in pub.values())
    if tot == 0:
        p["publications_sites"] = "لم تُرصد أي منشورات جديدة على المواقع الإلكترونية للقطاعات خلال الأسبوع."
    else:
        p["publications_sites"] = (f"نشرت المواقع الإلكترونية للقطاعات {nombre_nom(tot, 'منشور')} خلال الأسبوع، "
                                   + (f"منها {nombre_nom(bil, 'منشور')} باللغتين." if bil else "دون منشورات باللغتين."))
    cov = sum(v["couvertures"] for v in r["presse"]["structures"].values())
    p["presse"] = f"التغطية: رصدت المواقع الإخبارية الموريتانية الخاصة {nombre_nom(cov, 'تغطية')} ذات صلة بنشاط القطاعات خلال الأسبوع."
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dossier", required=True)
    ap.add_argument("--depot", required=True)
    ap.add_argument("--semaine", required=True)
    ap.add_argument("--numero", type=int, required=True)
    ap.add_argument("--mesures-archive", default="")
    ap.add_argument("--sortie", required=True)
    a = ap.parse_args()
    dossier, depot = Path(a.dossier), Path(a.depot)
    debut = datetime.strptime(a.semaine, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    fin = debut + timedelta(days=7)
    domaines = {s["n"]: s["domaine"] for s in json.loads((depot / "collecte" / "sites.json").read_text(encoding="utf-8"))["sites"]}

    mesures = lire_mesures(depot / "data" / "sites" / "mesures", debut, fin)
    if a.mesures_archive:
        mesures += lire_mesures(Path(a.mesures_archive), debut, fin, archive=True)
    ref_f = dossier / "Donnees" / "reference_rapport_0001.json"
    r = {
        "programme": f"calcul_rapport v{VERSION}",
        "calcule_le": datetime.now(timezone.utc).strftime(FMT),
        "numero": f"{a.numero:04d}/المرصد",
        "semaine": {"debut": debut.strftime("%Y-%m-%d"), "fin": (fin - timedelta(days=1)).strftime("%Y-%m-%d")},
        "presse": presse(dossier, debut, fin),
        "sites": {"accessibilite": accessibilite(mesures, domaines), "publications": publications_sites(depot, debut, dossier),
                  "heures_mesurees": len({m["vu_a"][:13] for m in mesures}),
                  "premiere_mesure": min((m["vu_a"] for m in mesures), default=None)},
        "facebook": facebook(dossier, debut),
        "reference": json.loads(ref_f.read_text(encoding="utf-8")) if ref_f.exists() else None,
    }
    r["phrases"] = phrases_resume(r)
    texte = json.dumps(r, ensure_ascii=False, indent=1)
    interdits = controle_chiffres(texte)
    if interdits:
        raise SystemExit(f"Chiffres interdits détectés : {len(interdits)}")
    Path(a.sortie).parent.mkdir(parents=True, exist_ok=True)
    Path(a.sortie).write_text(texte, encoding="utf-8")
    print(json.dumps({"sortie": a.sortie, "phrases": r["phrases"], "heures_mesurees": r["sites"]["heures_mesurees"]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
