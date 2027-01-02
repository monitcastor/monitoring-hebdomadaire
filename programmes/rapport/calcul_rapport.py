#!/usr/bin/env python3
"""Calcul des chiffres du rapport hebdomadaire « المرصد » — programme figé.

Tourne sur le Mac (les données Facebook et la presse attribuée n'y quittent
jamais le dossier du projet). Produit un fichier JSON unique dont le
générateur Word reprend chaque chiffre et chaque phrase chiffrée : aucun
chiffre n'est écrit par l'agent.

Les phrases chiffrées (résumé et paragraphe de chaque fiche) suivent le Standard d'humanisation
des livrables : phrases liées, de longueur inégale, dans la manière du rapport 1 ; un et deux en
lettres ; tournures équivalentes alternées selon le numéro de la structure (même entrée, même texte).

Entrées
  --dossier   dossier du projet (Monitoring hebdomadaire)
  --depot     copie du dépôt GitHub (collectes publiques : sites, journal)
  --semaine   vendredi de début de semaine, AAAA-MM-JJ
  --numero    numéro du rapport (ex. 2 -> 0002/المرصد)
  [--figer]   au moment du rapport : inscrire les publications des sites comptées
              au registre du Mac, pour qu'aucune ne compte dans deux rapports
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
from accords import controle_chiffres, decimal, milliers, nombre_nom, pourcent, quantite  # noqa: E402
import calcul_facebook  # noqa: E402

VERSION = "1.17.0"  # 1.17.0 : couvertures des réunions présidées par le Premier ministre avec au moins un ministre (lignes "comite_ministeriel" de la Primature) comptées à part, pour la sous-ligne « منها اجتماعات للجان وزارية » (décision du 2027/01/02) ; 1.16.0 : phrases alignées sur le rapport 0005 envoyé (décisions du 2027/01/01) : « فيما تم رصد مشاكل » (puce des sites) ; « تم نشر منشور واحد » (nom au génitif après le nom verbal) ; « منشورا على صفحة القطاع تعذر قياسه » sans « واحدا » ; 1.15.0 : phrases alignées sur le rapport 0004 validé (activités communes, fiches) ; seuil des problèmes d'accès aux sites, taux d'accès inférieur à 98 % (décision du 25/12/2026) ; tournures variées des fiches sans publication sur le site ; doublon d'un même journal reconnu à la ponctuation près ; zéro arrondi sans signe (accords.pourcent) ; fiche : publications de la semaine précédente sans mesure définitive signalées ; sites absents et hors gov.mr déduits de la liste des sites ; 1.14.0 : variations des fiches sur une base unique, la semaine du 04/12 (rapport 0002) : abonnés, jours sans publication, interactions définitives et leur médiane ajoutés ; 1.13.0 : sous-ligne « منها أنشطة للسلطات المحلية » (lignes portant "autorite_locale", décision du 23/12/2026) ; 1.12.0 : mesures d'accès écartées (Referentiel/mesures_sites_ecartees.json) et heures d'incident de l'outil (DNS) écartées ; 1.11.0 : publications d'un site jamais joignable inconnues
FMT = "%Y-%m-%d %H:%M:%S"
HEURES_POINTE = {10, 20}
SEUIL_ACCES = 98.0   # décision du 25/12/2026 : un site n'a un « problème d'accès » que sous 98 % (sur 168 heures : 4 heures d'échec ou plus)
NAQ = "ناقصة"
NOMS_STRUCTURES = json.loads((Path(__file__).parent / "structures.json").read_text(encoding="utf-8"))["structures"]


def utc(t: str) -> datetime:
    t = t.replace("T", " ").replace("Z", "")
    return datetime.strptime(t[:19], FMT).replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- presse
def presse(dossier: Path, debut: datetime, fin: datetime) -> dict:
    """Couvertures de la presse privée, selon le scénario D (activités communes) :
    - une couverture d'une activité menée par un seul département compte pour ce département (« منفردة ») ;
    - une couverture d'une activité commune (ligne portant "activite_commune") compte une seule fois, au
      registre des activités communes ; chaque département de l'activité la voit dans un chiffre séparé
      (« مشتركة »), jamais additionné au premier ;
    - une couverture du Conseil des ministres (département 0, « الاجتماع الأسبوعي لمجلس الوزراء », règles du
      16/12/2026) compte dans le total de la semaine et dans la ligne du Conseil, jamais dans une fiche ni dans
      une activité commune, même si la ligne porte "activite_commune" ; ces couvertures sont réparties par
      séance du Conseil (voir seances_conseil) ;
    - le total de la semaine compte chaque article une seule fois, même s'il concerne plusieurs départements ;
    - les couvertures propres portant "autorite_locale" (activités des walis, hakems, chefs d'arrondissement et
      maires, rattachées à l'Intérieur depuis le 23/12/2026) sont aussi comptées à part (« autorites_locales »),
      sous-ensemble des couvertures, jamais ajouté à elles ;
    - les couvertures propres de la Primature (département 1) portant "comite_ministeriel" (réunions présidées
      par le Premier ministre avec au moins un ministre, décision du 2027/01/02) sont aussi comptées à part
      (« comites_ministeriels »), sous-ensemble des couvertures, jamais ajouté à elles."""
    f = dossier / "Donnees" / "Presse" / "collecte_rimnow.jsonl"
    res = {n: {"couvertures": 0, "communes": 0, "autorites_locales": 0, "comites_ministeriels": 0, "ar": 0, "fr": 0, "activites": []} for n in range(1, 33)}
    if not f.exists():
        return {"etat": NAQ, "structures": res, "articles": 0, "articles_communs": 0, "activites": [], "conseil": None}
    registre = {}
    fr_ = dossier / "Donnees" / "Presse" / "activites_communes.jsonl"
    if fr_.exists():
        for l in fr_.read_text(encoding="utf-8").splitlines():
            try:
                a = json.loads(l)
                registre[a["id"]] = a
            except (json.JSONDecodeError, KeyError):
                continue
    vus, articles, conseil = set(), set(), {}
    arts_ac, depts_ac, dates_ac = {}, {}, {}
    for l in f.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(l)
        except json.JSONDecodeError:
            continue
        if not (debut <= utc(d["date_publication"]) < fin):
            continue
        cle = (d["dept"], titre_cle(d["titre"]), d["source"].strip())
        if cle in vus:            # sécurité : une reprise = un journal, jamais deux fois
            continue
        vus.add(cle)
        art = (titre_cle(d["titre"]), d["source"].strip())
        articles.add(art)
        if int(d["dept"]) == 0:   # Conseil des ministres : total de la semaine seulement
            j = d["date_publication"][:10]
            conseil[art] = min(conseil.get(art, j), j)
            continue
        ac = d.get("activite_commune")
        if ac:
            arts_ac.setdefault(ac, set()).add(art)
            depts_ac.setdefault(ac, set()).add(int(d["dept"]))
            dates_ac.setdefault(ac, set()).add(d["date_publication"][:10])
            continue
        r = res[int(d["dept"])]
        r["couvertures"] += 1
        r["ar" if d.get("langue") == "ar" else "fr"] += 1
        if d.get("autorite_locale"):  # activités des walis, hakems, chefs d'arrondissement et maires (décision du 23/12/2026)
            r["autorites_locales"] += 1
        if d.get("comite_ministeriel") and int(d["dept"]) == 1:  # réunions présidées par le Premier ministre avec des ministres (décision du 2027/01/02)
            r["comites_ministeriels"] += 1
    activites, hors_registre = [], []
    for ac, arts in arts_ac.items():
        info = registre.get(ac)
        if info is None:
            hors_registre.append(ac)
            info = {}
        depts = sorted(set(int(x) for x in info.get("depts", [])) | depts_ac[ac])
        activites.append({"id": ac, "date": info.get("date") or min(dates_ac[ac]), "nature": info.get("nature") or "نشاط مشترك",
                          "depts": depts, "couvertures": len(arts),
                          "precisions": {int(k): v for k, v in (info.get("precisions") or {}).items()}})   # ex. {6: "بلدية لكصر"}
        for n in depts:
            res[n]["communes"] += len(arts)
            res[n]["activites"].append(ac)
    activites.sort(key=lambda a: (a["date"], a["id"]))
    communs = set().union(*arts_ac.values()) if arts_ac else set()
    return {"etat": "ok", "structures": res, "articles": len(articles), "articles_communs": len(communs),
            "activites": activites, "activites_hors_registre": sorted(hors_registre),
            "conseil": conseil_par_seance(dossier, conseil)}


def seances_conseil(dossier: Path) -> list[dict]:
    """Séances du Conseil des ministres : celles du registre Referentiel/conseils_des_ministres.json
    ({"seances": [{"date": "AAAA-MM-JJ"}, …]}), puis celles que le programme déduit de la collecte. Un jour est une
    séance déduite s'il compte au moins dix couvertures du Conseil (département 0, ou règle « conseil des
    ministres » sous l'ancienne règle) et plus qu'aucun des trois jours qui le précèdent ou le suivent (à égalité,
    le premier), sauf si une séance du registre tombe à moins de quatre jours de lui."""
    reg = []
    f = dossier / "Referentiel" / "conseils_des_ministres.json"
    if f.exists():
        reg = sorted({s["date"] for s in json.loads(f.read_text(encoding="utf-8")).get("seances", []) if s.get("date")})
    par_jour = {}
    fc = dossier / "Donnees" / "Presse" / "collecte_rimnow.jsonl"
    if fc.exists():
        vus = set()
        for l in fc.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(l)
            except json.JSONDecodeError:
                continue
            if str(d.get("dept")) == "0" or d.get("regle") == "conseil des ministres":
                cle = (d["titre"].strip(), d["source"].strip())
                if cle not in vus:
                    vus.add(cle)
                    par_jour[d["date_publication"][:10]] = par_jour.get(d["date_publication"][:10], 0) + 1
    jour = lambda j: datetime.strptime(j, "%Y-%m-%d")
    deduites = []
    for j, k in sorted(par_jour.items()):
        if k < 10:
            continue
        voisins = [(x, v) for x, v in par_jour.items() if x != j and abs((jour(x) - jour(j)).days) <= 3]
        if any(v > k or (v == k and x < j) for x, v in voisins):
            continue
        if not any(abs((jour(j) - jour(r)).days) < 4 for r in reg):
            deduites.append(j)
    return sorted([{"date": r, "source": "registre"} for r in reg] + [{"date": j, "source": "deduite"} for j in deduites],
                  key=lambda x: x["date"])


def conseil_par_seance(dossier: Path, conseil: dict) -> dict:
    """Couvertures du Conseil de la semaine, chacune rattachée à la dernière séance tenue au plus tard le jour de
    sa publication (et au plus six jours avant) ; sinon elle est comptée « sans séance »."""
    seances = seances_conseil(dossier)
    par, sans = {}, 0
    for j in conseil.values():
        dj = datetime.strptime(j, "%Y-%m-%d")
        cands = [s for s in seances if 0 <= (dj - datetime.strptime(s["date"], "%Y-%m-%d")).days <= 6]
        if cands:
            s = max(cands, key=lambda x: x["date"])
            par.setdefault(s["date"], {"date": s["date"], "source": s["source"], "couvertures": 0})["couvertures"] += 1
        else:
            sans += 1
    return {"couvertures": len(conseil), "seances": [par[k] for k in sorted(par)], "sans_seance": sans}


# ------------------------------------------------------- sites : mesures
def lire_mesures(dossier_mesures: Path, debut: datetime, fin: datetime) -> list[dict]:
    out = []
    for f in sorted(dossier_mesures.glob("*/*.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():
            d = json.loads(l)
            t = utc(d["vu_a"])
            if debut <= t < fin:
                out.append(d)
    return out


def heures_incident(mesures: list[dict]) -> set[str]:
    """Heures où la panne vient de l'outil de mesure et non des sites : au moins la moitié des sites mesurés dans
    l'heure ont échoué sur une erreur de résolution de noms (DNS) du serveur de mesure. Ces heures ne comptent
    ni comme accès ni comme panne, pour aucun site, et ne sont pas comptées parmi les heures mesurées."""
    par_h: dict[str, dict] = {}
    for m in sorted(mesures, key=lambda x: x["vu_a"]):
        par_h.setdefault(m["vu_a"][:13], {}).setdefault(m["n"], m)
    out = set()
    for h, sites in par_h.items():
        dns = sum(1 for m in sites.values() if not m.get("accessible")
                  and any("name resolution" in str(e) or "Name or service not known" in str(e) for e in (m.get("erreurs") or [])))
        if sites and dns * 2 >= len(sites):
            out.add(h)
    return out


def accessibilite(mesures: list[dict], domaines: dict) -> dict:
    # une seule mesure par site et par heure (la première de l'heure) ; heures d'incident de l'outil écartées
    incident = heures_incident(mesures)
    par_heure = {}
    for m in sorted(mesures, key=lambda x: x["vu_a"]):
        if m["vu_a"][:13] not in incident:
            par_heure.setdefault((m["n"], m["vu_a"][:13]), m)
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
            # « valide » : certificat lu ; « invalide » : certificat refusé ; « absent » : le site ne répond qu'en http://
            "https": ("valide" if certs else "invalide" if any(m.get("cert_valide") is False for m in ms)
                      else "absent" if ok and all(str(m.get("url_testee") or "").startswith("http://") for m in ok) else None),
        }
    return res


# ------------------------------------------------------- sites : publications
def publications_sites(depot: Path, debut: datetime, dossier: Path, figer: bool = False) -> dict:
    registre = dossier / "Donnees" / "registre_publications_sites.json"   # sur le Mac : persiste d'un rapport à l'autre
    # le programme de calcul des sites est pris à côté de celui-ci (même version figée), jamais dans le dépôt de données
    cmd = [sys.executable, str(Path(__file__).resolve().parent.parent / "calcul_sites.py"), "--depot", str(depot),
           "--semaine", debut.strftime("%Y-%m-%d"), "--registre", str(registre)]
    if figer:
        cmd.append("--enregistrer")
    sortie = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    return json.loads(sortie)


# ---------------------------------------------------------------- facebook
def facebook(dossier: Path, debut: datetime, publications: dict) -> dict:
    """Indicateurs Facebook calculés par le programme figé calcul_facebook.py à partir des relevés des captures."""
    jours_sites = {int(n): v.get("jours_publication", []) for n, v in publications.get("structures", {}).items()}
    return calcul_facebook.calculer(dossier, debut, jours_sites=jours_sites)


# ---------------------------------------------------------------- phrases
def phrases_resume(r: dict) -> dict:
    """Phrases chiffrées du résumé, écrites par le programme (l'agent n'écrit aucun chiffre)."""
    p = dict(calcul_facebook.phrases_resume(r["facebook"]))
    acc = r["sites"]["accessibilite"]
    pb = [n for n, a in acc.items() if a.get("tests") and a["accessibilite"] < SEUIL_ACCES]
    pub = r["sites"]["publications"]["structures"]
    tot = sum(v["publications"] for v in pub.values())
    bil = sum(v["dont_bilingues"] for v in pub.values())
    if tot == 0:
        s = "المواقع الإلكترونية: لم تُرصد أي منشورات جديدة على المواقع الإلكترونية للقطاعات خلال الأسبوع."
    else:
        s = (f"المواقع الإلكترونية: نشرت مواقع القطاعات {quantite(tot, 'منشور', objet=True)} خلال الأسبوع"
             + (f"، منها {quantite(bil, 'منشور')} باللغتين." if bil else "، ليس بينها أي منشور باللغتين."))
    sans_site = [n for n in range(1, 33) if str(n) not in acc and n not in acc]      # déduits de la liste des sites
    hors_gov = [n for n, a in acc.items() if not str(a.get("domaine", "")).endswith("gov.mr")]
    s += (f" ولا يملك {quantite(len(sans_site), 'قطاع')} موقعا إلكترونيا مؤسسيا، "
          f"ويقع {quantite(len(hors_gov), 'موقع')} خارج النطاق الحكومي gov.mr")
    s += (f"، فيما تم رصد مشاكل تتعلق بالوصول إلى {quantite(len(pb), 'موقع', objet=True)}." if pb else ".")
    p["sites"] = s
    p["publications_sites"] = ""          # fondu dans la phrase « المواقع الإلكترونية » ci-dessus
    pr = r["presse"]
    if pr.get("etat") == NAQ:
        p["presse"] = "التغطية: لم تُرصد معطيات التغطيات لهذا الأسبوع (ناقصة)."
    else:
        cov, k, acts = pr["articles"], pr["articles_communs"], pr["activites"]
        if cov == 0:
            p["presse"] = "التغطية: لم ترصد المواقع الإخبارية الموريتانية الخاصة أي تغطية ذات صلة بنشاط القطاعات على مدى الأسبوع."
        else:
            s = f"التغطية: رصدت المواقع الإخبارية الموريتانية الخاصة {_couvertures(cov, 'بنشاط القطاعات')} على مدى الأسبوع"
            if k:
                s += f"، منها {quantite(k, 'تغطية')} " + ("لنشاط مشترك بين القطاعات" if len(acts) == 1 else "لأنشطة مشتركة بين القطاعات")
            p["presse"] = s + "."
        if acts:
            if len(acts) == 1:
                p["activites_communes"] = (f"الأنشطة المشتركة: تم رصد نشاط مشترك واحد بين {quantite(len(acts[0]['depts']), 'قطاع', objet=True)} هذا الأسبوع، "
                                           "وتعرض تغطياته مرة واحدة في جدول الأنشطة المشتركة.")
            else:
                pron = "تغطياتهما" if len(acts) == 2 else "تغطياتها"
                p["activites_communes"] = (f"الأنشطة المشتركة: تم رصد {quantite(len(acts), 'نشاط مشترك')} بين القطاعات هذا الأسبوع، "
                                           f"وتعرض {pron} مرة واحدة في جدول الأنشطة المشتركة.")
    return p


def _couvertures(c: int, objet: str) -> str:
    """« 505 تغطيات ذات صلة بنشاط القطاعات » ; au duel, « تغطيتين تتصلان بنشاط القطاعات »."""
    return f"تغطيتين تتصلان {objet}" if c == 2 else f"{quantite(c, 'تغطية', objet=True)} ذات صلة {objet}"


def legende(r: dict, n: int) -> str:
    """Paragraphe chiffré de la fiche n (Facebook, site, presse), écrit par le programme, avant la note
    qualitative de l'agent. Phrases liées et de longueur inégale, dans la manière des fiches du rapport 1 ;
    le choix entre tournures équivalentes dépend du numéro de la structure (même entrée, même texte)."""
    fbr = r["facebook"]
    e = None if fbr.get("etat") == NAQ else (fbr.get("structures") or {}).get(str(n))
    phrases = [e["phrase"]] if e and e.get("phrase") else []

    def lien(s: str) -> str:           # une phrase qui suit une autre peut s'ouvrir sur « و »
        return ("و" + s) if phrases else s

    presse_ok = r["presse"].get("etat") != NAQ
    ps = r["presse"]["structures"][n]
    c, k = ps["couvertures"], ps.get("communes", 0)
    acts = [x for x in r["presse"].get("activites", []) if n in x["depts"]]
    if k:
        part = sorted({d for x in acts for d in x["depts"]} - {n})
        if len(acts) == 1:
            noms = NOMS_STRUCTURES
            avec = (" و".join(noms[str(d)] for d in part) if len(part) <= 2 else f"{quantite(len(part), 'قطاع', objet=True)} أخرى")
            lien_ac = f"لنشاط مشترك للقطاع مع {avec}"
        else:
            lien_ac = "لأنشطة مشتركة للقطاع مع قطاعات أخرى"
    if not presse_ok:
        pr = ""
    elif c and k:
        pr = (f"رصدت المواقع الإخبارية الموريتانية الخاصة {_couvertures(c, 'بأنشطة القطاع المنفردة')}، "
              f"و{quantite(k, 'تغطية', objet=True)} {lien_ac}")
    elif k:
        pr = (f"لم ترصد المواقع الإخبارية الموريتانية الخاصة أي تغطية لأنشطة القطاع المنفردة، "
              f"غير أنها رصدت {quantite(k, 'تغطية', objet=True)} {lien_ac}")
    elif c:
        pr = f"رصدت المواقع الإخبارية الموريتانية الخاصة {_couvertures(c, 'بالقطاع')}"
    else:
        pr = ("لم ترصد المواقع الإخبارية الموريتانية الخاصة أي تغطية ذات صلة بالقطاع" if (n // 3) % 2 == 0
              else "لم تتناول المواقع الإخبارية الموريتانية الخاصة نشاط القطاع في أي تغطية")

    a = r["sites"]["accessibilite"].get(n)
    pu = r["sites"]["publications"]["structures"].get(str(n)) or {"publications": 0, "dont_bilingues": 0}
    periode = "خلال الفترة نفسها" if phrases else "خلال الأسبوع"
    if a is None:                                   # pas de site
        if pr:
            phrases.append(lien(pr) + "، علما بأنه لا يملك موقعا إلكترونيا مؤسسيا.")
        else:
            phrases.append(lien("لا يملك القطاع موقعا إلكترونيا مؤسسيا") + ".")
    elif a.get("tests") and a["accessibilite"] == 0:  # site jamais joignable
        maint = bool(a.get("maintenance"))
        if pr and n % 2 == 0:
            phrases.append(lien(pr) + ("، في حين ظل الموقع الإلكتروني للقطاع خاضعا للصيانة" if maint
                                       else "، في حين تعذر الوصول إلى الموقع الإلكتروني للقطاع") + " طوال فترة القياس.")
        else:
            if pr:
                phrases.append(lien(pr) + ".")
            if phrases and n % 2 == 0 and not pr:
                phrases.append(("وظل الموقع الإلكتروني للقطاع خاضعا للصيانة" if maint
                                else "وتعذر الوصول إلى الموقع الإلكتروني للقطاع") + " طوال فترة القياس.")
            elif phrases:
                phrases.append("أما الموقع الإلكتروني للقطاع " + ("فظل خاضعا للصيانة" if maint else "فتعذر الوصول إليه")
                               + " طوال فترة القياس.")
            else:
                phrases.append(("ظل الموقع الإلكتروني للقطاع خاضعا للصيانة" if maint
                                else "تعذر الوصول إلى الموقع الإلكتروني للقطاع") + " طوال فترة القياس.")
    elif a.get("tests"):                            # site joignable : ses publications, puis la presse
        k, b = pu["publications"], pu["dont_bilingues"]
        if not k:                                   # tournure choisie par le rang de la fiche parmi celles sans publication
            rang = sum(1 for m in range(1, n) if (r["sites"]["accessibilite"].get(m) or {}).get("tests")
                       and r["sites"]["accessibilite"][m]["accessibilite"] > 0
                       and not (r["sites"]["publications"]["structures"].get(str(m)) or {}).get("publications"))
            v = rang % 5
            if not pr:
                phrases.append("لم يتم رصد أي منشور جديد على الموقع الإلكتروني للقطاع.")
            elif v == 0:
                phrases.append(f"لم يتم رصد أي منشور جديد على الموقع الإلكتروني للقطاع، فيما {pr}.")
            elif v == 1:
                phrases.append(f"{pr}، " + ("كما" if pr.startswith("لم ") else "في حين") + " لم يعرف الموقع الإلكتروني للقطاع أي نشاط جديد.")
            elif v == 2:
                phrases.append(f"أما الموقع الإلكتروني للقطاع، فلم يتضمن أي منشور جديد، بينما {pr}.")
            elif v == 3:
                phrases.append(f"ظل الموقع الإلكتروني للقطاع دون منشورات جديدة طوال الأسبوع، و{pr}.")
            else:
                phrases.append(f"لم يتضمن الموقع الإلكتروني للقطاع أي منشور جديد. و{pr}.")
            s = None
        elif n % 3 == 0 and phrases:
            s = f"وعلى الموقع الإلكتروني للقطاع، تم نشر {quantite(k, 'منشور', objet=k != 1)} {periode}"   # 1.16.0 : « منشور واحد » au génitif
        else:
            s = lien(f"نشر الموقع الإلكتروني للقطاع {quantite(k, 'منشور', objet=True)} {periode}")
        if s is not None:
            if k and b:
                s += f"، منها {quantite(b, 'منشور')} باللغتين"
            phrases.append(s + (f"، فيما {pr}." if pr else "."))
    elif pr:                                        # site sans mesure cette semaine
        phrases.append(lien(pr) + ".")
    if e and e.get("publications_precedent") and e.get("interactions_precedent") is not None:
        manque = e["publications_precedent"] - (e.get("publications_precedent_mesurees") or 0)
        if manque > 0:                              # décision du 25/12/2026 : la valeur nominale le signale
            phrases.append(f"ولا تشمل القيمة النهائية لتفاعلات الأسبوع السابق {'منشورا' if manque == 1 else quantite(manque, 'منشور', objet=True)} على صفحة القطاع "
                           + ("تعذر قياسه بعد ستة أيام من نشره." if manque == 1 else "تعذر قياسهما بعد ستة أيام من نشرهما." if manque == 2
                              else "تعذر قياسها بعد ستة أيام من نشرها."))
    return " ".join(phrases)


def titre_cle(t: str) -> str:
    """Titre ramené à ses lettres et chiffres (ponctuation, signes et espaces retirés) : deux titres d'un même
    journal qui ne diffèrent que par la ponctuation sont un seul article (décision du 25/12/2026)."""
    return "".join(ch for ch in (t or "").lower() if ch.isalnum())


# ---------------------------------------------------------------- variations des fiches
GM = "غ.م"


def _ecart(actuel, avant) -> str:
    """Écart en nombre, signe après le nombre (« 5+ », « 3- », « 0 ») : le générateur l'affiche selon la règle arabe."""
    if not isinstance(actuel, int) or not isinstance(avant, int) or isinstance(actuel, bool) or isinstance(avant, bool):
        return GM
    d = actuel - avant
    return milliers(abs(d)) + ("+" if d > 0 else "-" if d < 0 else "")


def _ecart_points(actuel, avant) -> str:
    """Écart d'un taux d'accès, en points de pourcentage, une décimale (« 2,5+ »)."""
    if not isinstance(actuel, (int, float)) or not isinstance(avant, (int, float)):
        return GM
    d = round(actuel - avant, 1)
    return decimal(abs(d), 1) + ("+" if d > 0 else "-" if d < 0 else "")


def _taux(t) -> float | None:
    """« %0,03 » -> 0.03 ; toute autre valeur (ناقصة, لا منشورات, None) -> None."""
    if not isinstance(t, str) or not t.startswith("%"):
        return None
    try:
        return float(t[1:].rstrip("+-").replace(",", "."))
    except ValueError:
        return None


def _ecart_taux(actuel, avant) -> str:
    """Écart d'un taux médian d'interaction, en points de pourcentage, deux décimales (« 0,02+ »)."""
    if not isinstance(actuel, float) or not isinstance(avant, float):
        return GM
    d = round(actuel - avant, 2)
    return decimal(abs(d), 2) + ("+" if d > 0 else "-" if d < 0 else "")


def _ecart_pct(actuel, avant) -> str:
    """Évolution relative des abonnés, à la manière de la colonne hebdomadaire (« %1,66+ »)."""
    if not isinstance(actuel, int) or not isinstance(avant, int) or not avant:
        return GM
    return pourcent(100 * (actuel - avant) / avant, 2, signe=True)


def _valeurs(c: dict, n: int) -> dict:
    """Valeurs d'une fiche telles que publiées dans un rapport produit par ce programme (calculs.json)."""
    fbs = c.get("facebook") or {}
    f = None if fbs.get("etat") == NAQ else (fbs.get("structures") or {}).get(str(n))
    a = (c.get("sites") or {}).get("accessibilite", {}).get(str(n)) or (c.get("sites") or {}).get("accessibilite", {}).get(n)
    pu = ((c.get("sites") or {}).get("publications") or {}).get("structures", {}).get(str(n))
    pr = c.get("presse") or {}
    ps = None if pr.get("etat") == NAQ else (pr.get("structures") or {}).get(str(n)) or (pr.get("structures") or {}).get(n)
    mesure = bool(a and a.get("tests") and a.get("accessibilite"))   # site lu au moins une fois : sinon ses publications sont inconnues
    return {
        "publications_fb": f.get("publications") if f else None,
        "publications_site": pu.get("publications") if (pu and mesure) else None,
        "bilingues_site": pu.get("dont_bilingues") if (pu and mesure) else None,
        "couvertures": ps.get("couvertures") if ps else None,
        "communes": ps.get("communes", 0) if ps else None,
        "acces": a.get("accessibilite") if mesure else None,
        "acces_pointe": a.get("accessibilite_pointe") if mesure else None,
        "abonnes": f.get("abonnes") if f else None,
        "jours_sans_publication": f.get("jours_sans_publication") if f else None,
        "interactions_finales": f.get("interactions_precedent") if f else None,
        "taux_final": _taux(f.get("taux_median_precedent")) if f else None,
    }


def _valeurs_reference_0001(ref: dict | None, n: int) -> dict:
    """Valeurs de la semaine 1 (rapport 0001, chaîne précédente) : seules les publications Facebook sont reprises.
    Les couvertures du rapport 0001 ont été comptées par une autre chaîne de collecte, sans séparation des
    activités communes : elles ne servent pas de base de comparaison ; le site n'était pas encore suivi."""
    v = (ref or {}).get("structures", {}).get(str(n)) or {}
    p = v.get("publications_fb")
    return {"publications_fb": p if isinstance(p, int) else None}


def variations(r: dict, dossier: Path, numero: int) -> dict:
    """Pour chaque fiche, écart avec la semaine précédente (« التغير الأسبوعي ») et avec la semaine de base
    (« التغير التراكمي منذ 12/04 »). Base unique (décision du 25/12/2026) : la semaine du 04/12 au 10/12/2026,
    première semaine de la collecte actuelle (presse lue depuis le 04/12, sites mesurés depuis le 05/12), telle
    que recalculée avec les programmes en vigueur le 25/12/2026 et figée dans Donnees/reference_base_2026-12-04.json
    (creer_base.py) ; à défaut, telle que publiée dans les rapports 0002 et 0003 (interactions définitives).
    Indicateurs : abonnés (évolution en %), publications Facebook, publications du site et celles en deux langues,
    jours sans publication, interactions définitives et leur médiane (en points), couvertures (activités propres
    et communes), accès au site (en points). Une valeur absente de part ou d'autre donne « غ.م ». Les interactions
    provisoires n'ont pas de variation (« لا ينطبق » dans le document)."""
    def charger(k: int) -> dict | None:
        if k == numero:
            return r
        f = dossier / "Donnees" / f"Rapport_{k:04d}" / "calculs.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    ref = r.get("reference")
    prec = charger(numero - 1) if numero > 2 else None
    # Base figée (creer_base.py) : semaine du 04/12 recalculée avec les programmes en vigueur le 25/12/2026.
    # À défaut, valeurs publiées dans les rapports 0002 (semaine) et 0003 (interactions définitives).
    fb = dossier / "Donnees" / "reference_base_2026-12-04.json"
    figee = json.loads(fb.read_text(encoding="utf-8")) if fb.exists() else None
    base = None if figee else charger(2) if numero >= 2 else None
    base_fin = None if figee else charger(3) if numero >= 3 else None
    out = {}
    for n in range(1, 33):
        v = _valeurs(r, n)
        p = _valeurs(prec, n) if prec else _valeurs_reference_0001(ref, n) if numero == 2 else {}
        if figee:
            b = bf = figee["structures"].get(str(n), {})
        else:
            b = _valeurs(base, n) if base else {}
            bf = _valeurs(base_fin, n) if base_fin else {}
        e = {}
        for k in ("publications_fb", "publications_site", "bilingues_site", "jours_sans_publication", "couvertures", "communes"):
            e[k] = {"sem": _ecart(v.get(k), p.get(k)), "cum": _ecart(v.get(k), b.get(k))}
        e["abonnes"] = {"sem": _ecart_pct(v.get("abonnes"), p.get("abonnes")), "cum": _ecart_pct(v.get("abonnes"), b.get("abonnes"))}
        e["interactions_finales"] = {"sem": _ecart(v.get("interactions_finales"), p.get("interactions_finales")),
                                     "cum": _ecart(v.get("interactions_finales"), bf.get("interactions_finales"))}
        e["taux_final"] = {"sem": _ecart_taux(v.get("taux_final"), p.get("taux_final")),
                           "cum": _ecart_taux(v.get("taux_final"), bf.get("taux_final"))}

        def acces(o):
            x = _ecart_points(v["acces"], o.get("acces"))
            return GM if x == GM else x + " / " + _ecart_points(v["acces_pointe"], o.get("acces_pointe"))
        e["acces"] = {"sem": acces(p), "cum": acces(b)}
        out[str(n)] = e
    return {"base_semaine": (f"Rapport_{numero - 1:04d}/calculs.json" if prec else
                             "reference_rapport_0001.json" if numero == 2 else None),
            "base_cumul": ("reference_base_2026-12-04.json (" + figee.get("source", "") + ")" if figee else
                           "Rapport_0002/calculs.json (semaine du 04/12/2026) ; interactions définitives : Rapport_0003/calculs.json"),
            "structures": out}


def ecarter_mesures(dossier: Path, acc: dict, debut: datetime, fin: datetime) -> list[dict]:
    """Mesures d'accès écartées : registre Referentiel/mesures_sites_ecartees.json, tenu par l'utilisateur
    ({"sites": [{"n": 2, "depuis": "AAAA-MM-JJ", "jusqu_au": "AAAA-MM-JJ" ou null, "motif": "…"}]}). Un site inscrit
    pour une partie au moins de la semaine est traité comme non mesuré : ni taux d'accès, ni phrase sur l'accès, ni
    publications (« غ.م »), et il n'est pas compté parmi les sites aux problèmes d'accès."""
    f = dossier / "Referentiel" / "mesures_sites_ecartees.json"
    if not f.exists():
        return []
    ecartes = []
    for e in json.loads(f.read_text(encoding="utf-8")).get("sites", []):
        n = int(e["n"])
        d0 = datetime.strptime(e.get("depuis") or "2000-01-01", "%Y-%m-%d").replace(tzinfo=timezone.utc)
        d1 = (datetime.strptime(e["jusqu_au"], "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=1)
              if e.get("jusqu_au") else None)
        if n in acc and d0 < fin and (d1 is None or d1 > debut):
            acc[n] = {"domaine": acc[n].get("domaine"), "tests": 0, "ecartee": True, "motif": e.get("motif", "")}
            ecartes.append({"n": n, "domaine": acc[n]["domaine"], "motif": e.get("motif", "")})
    return ecartes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dossier", required=True)
    ap.add_argument("--depot", required=True)
    ap.add_argument("--semaine", required=True)
    ap.add_argument("--numero", type=int, required=True)
    ap.add_argument("--figer", action="store_true")
    ap.add_argument("--sortie", required=True)
    a = ap.parse_args()
    dossier, depot = Path(a.dossier), Path(a.depot)
    debut = datetime.strptime(a.semaine, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    fin = debut + timedelta(days=7)
    domaines = {s["n"]: s["domaine"] for s in json.loads((depot / "collecte" / "sites.json").read_text(encoding="utf-8"))["sites"]}

    mesures = lire_mesures(depot / "data" / "sites" / "mesures", debut, fin)
    ref_f = dossier / "Donnees" / "reference_rapport_0001.json"
    r = {
        "programme": f"calcul_rapport v{VERSION}",
        "calcule_le": datetime.now(timezone.utc).strftime(FMT),
        "numero": f"{a.numero:04d}/المرصد",
        "semaine": {"debut": debut.strftime("%Y-%m-%d"), "fin": (fin - timedelta(days=1)).strftime("%Y-%m-%d")},
        "presse": presse(dossier, debut, fin),
        "sites": {"accessibilite": accessibilite(mesures, domaines), "publications": publications_sites(depot, debut, dossier, a.figer),
                  "heures_mesurees": len({m["vu_a"][:13] for m in mesures} - heures_incident(mesures)),
                  "heures_ecartees": sorted(heures_incident(mesures)), "seuil_acces": SEUIL_ACCES,
                  "premiere_mesure": min((m["vu_a"] for m in mesures), default=None)},
        "reference": json.loads(ref_f.read_text(encoding="utf-8")) if ref_f.exists() else None,
    }
    r["sites"]["mesures_ecartees"] = ecarter_mesures(dossier, r["sites"]["accessibilite"], debut, fin)
    r["facebook"] = facebook(dossier, debut, r["sites"]["publications"])
    r["phrases"] = phrases_resume(r)
    r["legendes"] = {str(n): legende(r, n) for n in range(1, 33)}
    r["variations"] = variations(r, dossier, a.numero)
    texte = json.dumps(r, ensure_ascii=False, indent=1)
    interdits = controle_chiffres(texte)
    if interdits:
        raise SystemExit(f"Chiffres interdits détectés : {len(interdits)}")
    Path(a.sortie).parent.mkdir(parents=True, exist_ok=True)
    Path(a.sortie).write_text(texte, encoding="utf-8")
    print(json.dumps({"sortie": a.sortie, "phrases": r["phrases"], "heures_mesurees": r["sites"]["heures_mesurees"],
                      "facebook": r["facebook"].get("etat")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
