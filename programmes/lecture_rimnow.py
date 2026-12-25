#!/usr/bin/env python3
"""Lecture Rimnow — programme figé appelé par la tâche planifiée du Mac.

Lit les lots déposés par la collecte GitHub depuis le curseur, retire les
doublons et les médias publics, propose les structures candidates (recherche
de mots du référentiel), signale les titres relevant d'une règle
d'attribution, et vérifie qu'aucun trou de collecte n'a eu lieu.

Usage :
  python3 lecture_rimnow.py --depot DOSSIER_DU_DEPOT --apres "CURSEUR"
         --referentiel referentiel_attribution.json
         [--deja collecte_rimnow.jsonl]

Le curseur porte sur l'heure de COLLECTE (vu_a), pas sur l'heure de
publication : une dépêche collectée en retard n'est donc jamais perdue.
Une dépêche datée sans heure (00:00:00) est datée à son heure de collecte (1.2.0).
Curseur vide = premier passage : lecture depuis le début de la semaine
en cours (vendredi 00h00 UTC).

Sortie (texte, sur la sortie standard) :
  PERIODE: <de> -> <à>
  ALERTE: aucune | <motif>
  ## CANDIDATS
  [n,n] source | titre | lien | publie: DATE | langue: ar|fr [| règle: …] [| FRONTIERE]
  ## GOUVERNEMENT
  source | titre | lien | publie: DATE | langue: … [| FRONTIERE]
  BILAN: …
  CURSEUR_SUIVANT: DATE
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

VERSION = "1.3.0"  # 1.3.0 : doublons reconnus à la ponctuation près ; autorités locales élargies (maires, hakems, chefs d'arrondissement, conseils régionaux, wilaya, moughataa, arrondissement, commune) ; apostrophe ’ = ' ; 1.2.0 : 1.2.0 : dépêche datée sans heure (00:00:00, ex. Madar en français) datée à son heure de collecte
FMT = "%Y-%m-%d %H:%M:%S"
ISO = "%Y-%m-%dT%H:%M:%SZ"
TROU_MAX = timedelta(minutes=70)        # au-delà, un passage de collecte manque
RETARD_MAX = timedelta(minutes=70)      # dernière collecte trop ancienne
SOURCES_EXCLUES = {"329", "417", "602", "603"}   # AMI, AMI sport, TVM, Radio Mauritanie

REGLES = [
    ("porte-parole", re.compile(r"الناطق باسم الحكومة|الناطق الرسمي باسم الحكومة|ببانا|ببانه|Babana|[Pp]orte-parole du gouvernement")),
    ("conseil des ministres", re.compile(r"مجلس الوزراء|[Cc]onseil des [Mm]inistres|الحكومة (?:تصادق|تقر|تصدق)")),
    # Autorités locales (décisions des 23 et 25/12/2026) : wali, hakem, chef d'arrondissement, maire, président ou
    # membre du conseil régional, et les structures elles-mêmes en tant qu'administrations (wilaya, moughataa,
    # arrondissement, commune, conseil régional). Le titre est présenté à la lecture, qui décide du rattachement.
    ("autorités locales", re.compile(
        r"(?<![\u0600-\u06FF])(?:ال|لل|بال|وال)?(?:والي|والى|ولاة|حاكم|حكام|عمدة|عمدتي|عمداء)(?![\u0600-\u06FF])"
        r"|(?<![\u0600-\u06FF])(?:ال|لل|بال|وال)(?:ولاية|مقاطعة)(?![\u0600-\u06FF])"
        r"|(?<![\u0600-\u06FF])(?:ال|لل|بال|وال)?بلدي(?:ة|ات)(?![\u0600-\u06FF])"
        r"|المركز الإداري|المراكز الإدارية|رئيس المركز|(?:ال)?مجلس (?:ال)?جهوي|المجالس الجهوية|(?:رئيس|رئيسة) (?:ال)?جهة"
        r"|\b[Ww]alis?\b|\b[Hh]akems?\b|\b[Mm]aires?\b|\b[Mm]airie\b|\b[Cc]ommunes?\b|\b[Mm]oughataa\b"
        r"|\b[Ww]ilaya\b|\b[Aa]rrondissement\b|[Cc]onseils? r[ée]giona|[Pp]r[ée]sident(?:e)? (?:du conseil r[ée]gional|de la r[ée]gion)")),
    ("gouvernement", re.compile(r"حكوم|[Gg]ouvernement")),
]
RE_GOUV = REGLES[-1][1]
PARTI = re.compile(r"(?:الحزب|حزب[^،.:]{0,30}|النظام|الأغلبية|السلطة|الطبقة)\s*الحاكمة?|الحاكمة")


def apostrophe(t: str) -> str:
    """Apostrophes et guillemets simples typographiques ramenés à « ' » (« ministre de l’Intérieur »)."""
    return re.sub(r"[’‘ʼ`´]", "'", t or "")


def utc(txt: str) -> datetime:
    return datetime.strptime(txt, FMT).replace(tzinfo=timezone.utc)


def iso(d: datetime) -> str:
    return d.strftime(ISO)


def lire_curseur(txt: str) -> datetime | None:
    txt = (txt or "").strip()
    if not txt:
        return None
    for f in (ISO, FMT):
        try:
            return datetime.strptime(txt, f).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    raise SystemExit(f"CURSEUR illisible : {txt!r}")


def debut_semaine(d: datetime) -> datetime:
    """Vendredi 00h00 UTC précédant (ou égal à) d."""
    jour = d.replace(hour=0, minute=0, second=0, microsecond=0)
    return jour - timedelta(days=(jour.weekday() - 4) % 7)


def norm(t: str) -> str:
    """1.3.0 : ponctuation, signes et espaces retirés (deux titres d'un même journal qui ne diffèrent que par la
    ponctuation sont un doublon, décision du 25/12/2026)."""
    t = re.sub(r"[ـً-ْ]", "", t or "")
    return "".join(ch for ch in t.lower() if ch.isalnum())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--depot", required=True)
    ap.add_argument("--apres", default="")
    ap.add_argument("--referentiel", required=True)
    ap.add_argument("--deja", default="")
    a = ap.parse_args()

    depot = Path(a.depot)
    maintenant = datetime.now(timezone.utc).replace(microsecond=0)
    curseur = lire_curseur(a.apres)
    depart = curseur or debut_semaine(maintenant)

    ref = json.loads(Path(a.referentiel).read_text(encoding="utf-8"))
    mots = [(d["n"], apostrophe(m)) for d in ref["departements"] for m in d["mots"]]
    # Verrou (décision du 05/12/2026) : une expression exclue retire la structure des candidats
    exclusions = {int(k): v for k, v in ref.get("exclusions", {}).items()}

    deja = set()
    if a.deja and Path(a.deja).exists():
        for l in Path(a.deja).read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(l)
                deja.add((norm(r.get("titre", "")), norm(r.get("source", ""))))
                if r.get("empreinte"):
                    deja.add(r["empreinte"])
            except json.JSONDecodeError:
                continue

    # 1. Dépêches collectées après le curseur
    items, max_vu = [], depart
    for f in sorted((depot / "data" / "lots").glob("*/*.jsonl")):
        for l in f.read_text(encoding="utf-8").splitlines():
            d = json.loads(l)
            vu = utc(d["vu_a"])
            if vu <= depart:
                continue
            max_vu = max(max_vu, vu)
            # 1.2.0 (décision du 25/12/2026) : une dépêche que Rimnow date sans heure (00:00:00) porte souvent la
            # date de rédaction inscrite dans son adresse (ex. Madar en français, « …-editor-20261216 ») et non
            # sa date de mise en ligne : elle est datée à son heure de collecte, au plus tard 30 minutes après sa
            # parution, pour ne pas être écartée comme « trop ancienne » au changement de semaine.
            if d["publie_a"].endswith(" 00:00:00") and vu > utc(d["publie_a"]):
                d["publie_rimnow"] = d["publie_a"]
                d["publie_a"] = d["vu_a"]
                lundi = debut_semaine(vu)
                d["frontiere"] = (vu - lundi < timedelta(hours=1)) or (lundi + timedelta(days=7) - vu < timedelta(hours=1))
            items.append(d)

    # 2. Filtrage : médias publics, doublons, déjà enregistrés, trop anciens
    vus, retenus, n_dbl, n_exc, n_anc = set(), [], 0, 0, 0
    limite_ancien = debut_semaine(depart) - timedelta(hours=1)   # marge FRONTIERE
    for d in sorted(items, key=lambda x: x["publie_a"]):
        if d.get("source_id") in SOURCES_EXCLUES:
            n_exc += 1
            continue
        if utc(d["publie_a"]) < limite_ancien:
            n_anc += 1
            continue
        cle = (norm(d["titre"]), norm(d["source"]))
        if cle in vus or cle in deja or d.get("empreinte") in deja:
            n_dbl += 1
            continue
        vus.add(cle)
        retenus.append(d)

    # 3. Candidats par mots du référentiel ; titres « gouvernement » sans ministère nommé
    candidats, gouv = [], []
    for d in retenus:
        t = apostrophe(d["titre"])
        nums = sorted({n for n, m in mots if m in t and not any(x in t for x in exclusions.get(n, []))})
        regles = [nom for nom, rx in REGLES if rx.search(t)]
        if "autorités locales" in regles and PARTI.search(t) and not REGLES[2][1].search(PARTI.sub(" ", t)):
            regles.remove("autorités locales")     # « الحزب الحاكم » : le parti au pouvoir, pas un hakem
        if nums or (regles and regles != ["gouvernement"]):
            candidats.append((nums, regles, d))
        elif RE_GOUV.search(t):
            gouv.append(d)

    # 4. Détection de perte
    alertes = []
    journal = depot / "data" / "journal_rimnow.tsv"
    if journal.exists():
        lignes = list(csv.DictReader(journal.open(encoding="utf-8"), delimiter="\t"))
        passages = [utc(r["debut"]) for r in lignes]
        if passages:
            dernier = max(passages)
            if maintenant - dernier > RETARD_MAX:
                alertes.append(f"dernière collecte le {iso(dernier)} (plus de 70 minutes)")
            fenetre = [p for p in passages if p > depart]
            precedent = max([p for p in passages if p <= depart], default=None)
            for p in fenetre:
                if precedent and p - precedent > TROU_MAX:
                    alertes.append(f"trou de collecte entre {iso(precedent)} et {iso(p)}")
                precedent = p
            for r in lignes:
                if utc(r["debut"]) > depart and curseur is not None:
                    if r["ar_debordement"] == "1" or r["fr_debordement"] == "1":
                        alertes.append(f"débordement (pages insuffisantes) au passage {iso(utc(r['debut']))}")
                    if r["erreurs"] not in ("0", ""):
                        alertes.append(f"erreur de lecture au passage {iso(utc(r['debut']))}")
    else:
        alertes.append("journal des passages introuvable")

    # 5. Sortie
    print(f"LECTURE_RIMNOW v{VERSION}")
    print(f"PERIODE: {iso(depart)} -> {iso(max_vu)}" + (" (premier passage : depuis le début de la semaine)" if curseur is None else ""))
    print("ALERTE: " + ("; ".join(dict.fromkeys(alertes)) if alertes else "aucune"))
    print("## CANDIDATS")
    for nums, regles, d in candidats:
        champs = [f"[{','.join(map(str, nums))}] {d['source']}", d["titre"], d["url"],
                  f"publie: {iso(utc(d['publie_a']))}", f"langue: {d['lang']}"]
        if regles:
            champs.append("règle: " + ", ".join(regles))
        if d.get("frontiere"):
            champs.append("FRONTIERE")
        print(" | ".join(champs))
    print("## GOUVERNEMENT")
    for d in gouv:
        champs = [d["source"], d["titre"], d["url"], f"publie: {iso(utc(d['publie_a']))}", f"langue: {d['lang']}"]
        if d.get("frontiere"):
            champs.append("FRONTIERE")
        print(" | ".join(champs))
    print(f"BILAN: {len(items)} collectées, {n_exc} médias publics écartés, {n_dbl} doublons ou déjà enregistrées, "
          f"{n_anc} trop anciennes, {len(candidats)} candidates, {len(gouv)} « gouvernement » sans ministère nommé, "
          f"{sum(1 for d in items if d.get('publie_rimnow'))} datées à l'heure de collecte (date sans heure)")
    print(f"CURSEUR_SUIVANT: {iso(max_vu)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
