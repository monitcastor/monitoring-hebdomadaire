#!/usr/bin/env python3
"""Calcul des indicateurs Facebook du rapport « المرصد » — programme figé.

Les trois captures de la semaine (lundi, mercredi, jeudi) ne font que relever ce
que Facebook affiche. Ce programme, seul, en tire les indicateurs :

  - abonnés exacts à la clôture, évolution hebdomadaire et évolution cumulée
    depuis le point de départ (rapport 0, 27/11/2026) ;
  - publications de la semaine (une publication vue sous deux adresses ne compte
    qu'une fois), formats, langues, publications bilingues ;
  - jours sans publication, toutes chaînes confondues (Facebook et site) ;
  - réactions, commentaires, partages et interactions, valeur provisoire
    (mesure de la capture de clôture du jeudi) ;
  - mesure définitive des publications de la semaine précédente : première
    mesure prise au moins six jours (144 heures) après la publication ;
  - une lecture qui porte "remplace": "<date_iso>" écarte, pour la même
    adresse, la lecture prise à cette heure (lecture exacte d'un total que
    Facebook n'affichait qu'arrondi ; règle décidée le 11/12/2026) ;
  - taux d'interaction d'une publication = interactions / abonnés de la page à
    la clôture de sa semaine ; le rapport en donne la valeur médiane ;
  - comme dans le rapport 1 (version 1.2.0, décisions du 11/12/2026) : abonnés
    gagnés ou perdus en nombre, moyenne de publications par page, pages à une
    seule publication, pages sans badge bleu et pages dont le nom arabe affiché
    sur Facebook diffère du nom arabe de la structure dans le rapport 0001
    (noms_rapport_0001.json ; caractères latins, ponctuation, signes
    diacritiques, espaces et mention du pays ne comptent pas).

Il lit les fichiers du Mac (rien ne sort du dossier du projet) et ne modifie rien.
Utilisé par calcul_rapport.py ; lançable seul pour contrôle :
  python3 calcul_facebook.py --dossier DOSSIER --semaine AAAA-MM-JJ
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import unicodedata
import urllib.parse as URLP
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from accords import forme, milliers, nombre_nom, pourcent, quantite  # noqa: E402

VERSION = "1.3.5"  # 1.3.5 (décisions du 2027/01/02) : adresse de la publication d'origine d'un partage ("ident_partage" des captures) reconnue comme identité, quel que soit le format noté ; identifiant du média et adresse d'origine ne réunissent que deux publications datées à moins de 2 jours d'intervalle (une photo reprise plus tard dans une nouvelle publication reste une autre publication) ; 1.3.4 (décisions du 2027/01/01) : registre des doublons confirmés (Referentiel/doublons_facebook.json), dont les deux adresses sont fusionnées ; identifiant du média ("ident_media" des captures : photo, vidéo, reel) reconnu comme identité de la publication, sauf pour un partage ; doublons probables signalés ("doublons_probables"), sans fusion ; 1.3.3 : « دون احتساب منشور واحد » (nom au génitif après le nom verbal, même règle que « تم نشر منشور واحد », décision du 2027/01/01) ; 1.3.2 : « مقابل » dans la puce « الجمهور » ; puce « التفاعل » alignée sur le rapport 0004 validé (25/12/2026), accord du duel ; 1.3.1 : zéro arrondi sans signe (accords.pourcent) ; 1.3.0 : total définitif des interactions de la semaine précédente dans la puce « التفاعل » du résumé
NOMS_0001 = json.loads((Path(__file__).parent / "noms_rapport_0001.json").read_text(encoding="utf-8"))["structures"]
NAQ = "ناقصة"
AUCUNE = "لا منشورات"
SIX_JOURS = timedelta(hours=144)
FMT_MIN = "%Y-%m-%dT%H:%MZ"
SEMAINE_1 = "2026-11-27"                    # semaine du rapport 1, relevée par la chaîne précédente
REPLI_APRES_CLOTURE = timedelta(hours=6)    # mesure provisoire de repli : relevé pris avant F + 6 h
ESPACES = "  "


# ---------------------------------------------------------------- outils
def iso(t: str | None) -> datetime | None:
    if not t:
        return None
    t = str(t).strip().replace(" ", "T").replace("Z", "")
    try:
        d = datetime.fromisoformat(t[:19])
    except ValueError:
        return None
    return d.replace(tzinfo=timezone.utc)


def nom_arabe(s: str | None) -> str | None:
    """Partie arabe d'un nom de page, pour la comparer au nom du rapport 0001 : les mots latins, la ponctuation
    et les séparateurs (« - », « / », « | », « . », parenthèses), les signes diacritiques et le tatweel sont
    retirés ; les espaces sont réduites et la conjonction « و » détachée est rattachée au mot qui suit."""
    if not s:
        return None
    s = unicodedata.normalize("NFC", str(s))
    s = re.sub(r"[ً-ْٰـ]", "", s)
    s = re.sub(r"[A-Za-zÀ-ÿ'’]+", " ", s)
    s = re.sub(r"[-–—/|.,:;()\[\]«»\"_&]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"(?:(?<=^)|(?<= ))و (?=\S)", "و", s)
    return s or None


PAYS = {"موريتانيا", "الموريتانية", "الموريتاني"}


def nom_comparable(s: str | None) -> str | None:
    """Nom arabe sans la mention du pays (« موريتانيا », « الموريتانية ») : l'ajout du pays au nom de la page
    n'est pas un écart de dénomination (décision du 11/12/2026)."""
    s = nom_arabe(s)
    if not s:
        return None
    return " ".join(m for m in s.split(" ") if m not in PAYS) or None


def moyenne(x: float, chiffres: int = 1) -> str:
    """Moyenne arrondie au plus proche (7,25 -> 7,3), virgule décimale."""
    q = Decimal(str(x)).quantize(Decimal(1).scaleb(-chiffres), rounding=ROUND_HALF_UP)
    return str(q).replace(".", ",")


def signe_nombre(d: int) -> str:
    """Nombre signé à la manière du rapport : « 4.082+ » (ordre visuel de gauche à droite ; le générateur
    place le signe devant le nombre, à sa droite, selon la règle arabe)."""
    return milliers(abs(d)) + ("+" if d > 0 else "-" if d < 0 else "")


def jsonl(f: Path) -> list[dict]:
    if not f.exists():
        return []
    out = []
    for l in f.read_text(encoding="utf-8").splitlines():
        l = l.strip()
        if not l:
            continue
        try:
            out.append(json.loads(l))
        except json.JSONDecodeError:
            continue
    return out


def ident_num(url: str | None) -> str | None:
    """Identifiant numérique stable d'une publication (fbid, reel, vidéo, publication), s'il existe."""
    if not url:
        return None
    for motif in (r"[?&](?:fbid|story_fbid|v)=(\d{6,})", r"/reel/(\d{6,})", r"/videos/(?:[^/]+/)?(\d{6,})",
                  r"/posts/(\d{6,})", r"/permalink/(\d{6,})"):
        m = re.search(motif, url)
        if m:
            return m.group(1)
    return None


def nombre_brut(s) -> int | None:
    """Libellé affiché -> nombre : « 1,2 K » -> 1200 ; « 50 721 followers » -> 50721 ; chiffres arabes acceptés.
    Le dernier nombre du libellé fait foi (« …, 4 commentaires » -> 4). None si illisible."""
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)):
        return int(s)
    s = str(s).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    for c in ESPACES:
        s = s.replace(c, " ")
    trouves = re.findall(r"(\d+(?:[ .,]\d+)*)\s*([KkMm](?![A-Za-z]))?", s)
    if not trouves:
        return None
    chiffres, mult = trouves[-1]
    if mult:
        v = float(chiffres.replace(" ", "").replace(".", "").replace(",", ".") if "," in chiffres else chiffres.replace(" ", ""))
        return int(round(v * (1000 if mult in "Kk" else 1_000_000)))
    return int(re.sub(r"\D", "", chiffres) or 0)


RE_TYPE_REACTION = re.compile(r"(\d+(?:[ .,]\d+)*\s*(?:[KkMm](?![A-Za-z]))?)\s*personnes?\b")


def reactions_brut(s) -> int | None:
    """Libellé des réactions -> nombre. Quand Facebook n'affiche pas le total, la capture relève les libellés
    par type (« J’aime : 7 personnes ; J’adore : 2 personnes ») : le nombre est alors la somme des types (9),
    « 2,7 K personnes » comptant pour 2700. Un libellé à un seul nombre suit la règle de nombre_brut."""
    if isinstance(s, str):
        t = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
        for c in ESPACES:
            t = t.replace(c, " ")
        types = RE_TYPE_REACTION.findall(t)
        if len(types) > 1:
            return sum(nombre_brut(x) or 0 for x in types)
    return nombre_brut(s)


class Publications:
    """Regroupe les lignes d'une même publication, même si Facebook l'a affichée sous deux adresses.

    Même publication : même adresse ; sinon même identifiant numérique ; sinon même page et même minute,
    à condition qu'un seul candidat convienne et qu'il ne s'y oppose ni par un autre identifiant numérique
    ni par un autre format (deux photos, ou un texte et un partage, publiés la même minute restent distincts),
    ni par une autre adresse relevée lors de la même lecture de la page. Depuis 1.1.2 : deux adresses relevées
    par la même capture à moins de LECTURE d'intervalle sont deux publications distinctes (les adresses pfbid
    changent d'une capture à l'autre, jamais au cours d'une même lecture).
    """

    LECTURE = timedelta(minutes=30)

    def __init__(self):
        self.pubs: list[dict] = []
        self.par_url: dict[str, dict] = {}
        self.par_num: dict[tuple, dict] = {}
        self.par_minute: dict[tuple, list] = {}
        self.par_media: dict[tuple, list] = {}      # 1.3.4 : (page, identifiant du média) -> publications
        self.par_orig: dict[tuple, list] = {}       # 1.3.5 : (page, adresse d'origine d'un partage) -> publications

    PROCHE = timedelta(days=2)                      # 1.3.5 : écart de dates admis pour l'identifiant du média et l'origine

    @classmethod
    def proche(cls, p: dict, date_post: datetime | None) -> bool:
        return bool(p["date_post"] and date_post and abs(p["date_post"] - date_post) <= cls.PROCHE)

    @classmethod
    def compatible(cls, p: dict, num: str | None, fmt: str | None, url: str | None = None,
                   capture: str | None = None, lu: datetime | None = None) -> bool:
        if num and p["nums"] and num not in p["nums"]:
            return False
        if fmt and p["format"] and fmt != p["format"]:
            return False
        if url and capture and lu:
            for c, t, u in p["lus"]:
                if c == capture and u != url and abs(t - lu) < cls.LECTURE:
                    return False
        return True

    def trouver(self, page: int, url: str | None, date_post: datetime | None, precision: str | None, fmt: str | None = None,
                capture: str | None = None, lu: datetime | None = None, media: str | None = None,
                orig: str | None = None) -> dict | None:
        if url and url in self.par_url:
            return self.par_url[url]
        for cle, table in ((media, self.par_media), (orig, self.par_orig)):
            if cle:
                cands = [p for p in table.get((page, cle), []) if self.proche(p, date_post)]
                if len(cands) == 1:
                    return cands[0]
        num = ident_num(url)
        if num and (page, num) in self.par_num:
            return self.par_num[(page, num)]
        if date_post and precision == "minute":
            cands = [p for p in self.par_minute.get((page, date_post), []) if self.compatible(p, num, fmt, url, capture, lu)]
            if len(cands) == 1:
                return cands[0]
        return None

    def ajouter(self, page: int, url: str | None, date_post: datetime | None, precision: str | None, fmt: str | None = None,
                capture: str | None = None, lu: datetime | None = None, media: str | None = None,
                orig: str | None = None) -> dict:
        p = self.trouver(page, url, date_post, precision, fmt, capture, lu, media, orig)
        if p is None:
            p = {"page": page, "urls": set(), "nums": set(), "date_post": None, "precision": None, "lectures": [],
                 "format": None, "langue": None, "disparu": False, "a_verifier": False, "source": set(), "lus": []}
            self.pubs.append(p)
        if url and capture and lu:
            p["lus"].append((capture, lu, url))
        if url:
            p["urls"].add(url)
            self.par_url[url] = p
            num = ident_num(url)
            if num:
                p["nums"].add(num)
                self.par_num[(page, num)] = p
        for cle, table in ((media, self.par_media), (orig, self.par_orig)):
            if cle:
                lst = table.setdefault((page, cle), [])
                if p not in lst:
                    lst.append(p)
        if fmt and not p["format"]:
            p["format"] = fmt
        if date_post and (p["date_post"] is None or (precision == "minute" and p["precision"] != "minute")):
            p["date_post"], p["precision"] = date_post, precision
        if p["date_post"] and p["precision"] == "minute":
            lst = self.par_minute.setdefault((page, p["date_post"]), [])
            if p not in lst:
                lst.append(p)
        return p


def fusionner(P: "Publications", garder: dict, ecarter: dict) -> None:
    """1.3.4 : réunit deux publications reconnues comme une seule (registre des doublons) ; la première garde sa date."""
    garder["lectures"] += ecarter["lectures"]
    garder["lus"] += ecarter["lus"]
    garder["urls"] |= ecarter["urls"]
    garder["nums"] |= ecarter["nums"]
    garder["a_verifier"] |= ecarter["a_verifier"]
    garder["disparu"] = garder["disparu"] and ecarter["disparu"]
    garder["source"] |= ecarter["source"]
    for u in ecarter["urls"]:
        P.par_url[u] = garder
    for k, v in list(P.par_num.items()):
        if v is ecarter:
            P.par_num[k] = garder
    for table in (P.par_media, P.par_orig):
        for k, lst in table.items():
            table[k] = [garder if q is ecarter else q for q in lst]
            table[k] = [q for i, q in enumerate(table[k]) if q not in table[k][:i]]
    P.pubs.remove(ecarter)


def media_de(l: dict) -> str | None:
    """Identifiant du média relevé par la capture (photo, vidéo, reel), jamais pour un partage."""
    m = str(l.get("ident_media") or "").strip()
    return m if re.fullmatch(r"\d{6,}", m) and (l.get("format") or "") != "partage" else None


def orig_de(l: dict) -> str | None:
    """1.3.5 : adresse permanente de la publication d'origine d'un partage, relevée par la capture, sans paramètres de suivi."""
    s = str(l.get("ident_partage") or "").strip()
    if not s.startswith("http"):
        return None
    u = URLP.urlsplit(s)
    garde = [(k, v) for k, v in URLP.parse_qsl(u.query) if k in ("story_fbid", "id", "fbid", "v")]
    return f"{u.netloc.lower().replace('m.facebook.com', 'www.facebook.com')}{u.path.rstrip('/')}" + (
        "?" + URLP.urlencode(garde) if garde else "")


def compteurs(l: dict) -> tuple[int, int, int] | None:
    """Réactions, commentaires, partages d'une ligne ; le libellé brut fait foi quand il est lisible."""
    brut = l.get("brut") or {}
    vals = []
    for cle in ("reactions", "comments", "partages"):
        v = (reactions_brut if cle == "reactions" else nombre_brut)(brut.get(cle))
        if v is None and l.get(cle) is not None:
            v = nombre_brut(l.get(cle))
        vals.append(v)
    if all(v is None for v in vals):
        return None
    return tuple(int(v or 0) for v in vals)


def mediane(valeurs: list[float]) -> str:
    return pourcent(100 * statistics.median(valeurs), 2)


def evolution(actuel: int | None, avant: int | None) -> str:
    if actuel is None or not avant:
        return NAQ
    return pourcent(100 * (actuel - avant) / avant, 2, signe=True)


# ---------------------------------------------------------------- calcul
def calculer(dossier: Path, debut: datetime, jours_sites: dict | None = None, registre: str = "structures") -> dict:
    fin = debut + timedelta(days=7)
    S, S1 = debut.strftime("%Y-%m-%d"), (debut - timedelta(days=7)).strftime("%Y-%m-%d")
    regs = json.loads((dossier / "Referentiel" / "registres_facebook.json").read_text(encoding="utf-8"))
    reg = next(r for r in regs["registres"] if r["id"] == registre)
    sortie = dossier / reg["sortie"]
    pages = json.loads((dossier / reg["pages"]).read_text(encoding="utf-8"))["pages"]
    numeros = sorted(int(n) for n in pages)
    legs_s1 = S1 == SEMAINE_1 and registre == "structures"

    collecte = [l for l in jsonl(sortie / "collecte_fb.jsonl") if l.get("registre", registre) == registre]
    audience = [a for a in jsonl(sortie / "audience_fb.jsonl") if a.get("registre", registre) == registre]
    couverture = [c for c in jsonl(sortie / "couverture_fb.jsonl") if c.get("registre", registre) == registre]
    temoins = sorted((dossier / "Donnees" / f"Semaine_{S}").glob("fin_capture_*.txt"))
    temoin = temoins[0].name if temoins else None

    # --- publications et lectures
    P = Publications()
    controles = {"libelles_corrigeant_l_agent": 0, "lignes_sans_compteur": 0, "lectures_remplacees": 0}
    # lectures écartées par une lecture plus exacte de la même publication ("remplace" : heure de la lecture écartée)
    remplacees = {(l.get("post_url"), l.get("remplace")) for l in collecte if l.get("remplace")}
    for l in collecte:
        page = int(l.get("page") or l.get("dept") or 0)
        p = P.ajouter(page, l.get("post_url"), iso(l.get("date_post")), l.get("precision"),
                      l.get("format") if l.get("role") == "enregistrement" else None,
                      l.get("capture"), iso(l.get("date_iso")), media_de(l), orig_de(l))
        p["source"].add("captures")
        p["a_verifier"] |= bool(l.get("a_verifier"))
        role = l.get("role")
        if role == "disparu":
            p["disparu"] = True
            continue
        if role == "enregistrement" and l.get("format"):
            p["format"], p["langue"] = l.get("format"), l.get("langue")
        c, lu = compteurs(l), iso(l.get("date_iso"))
        if c is None or lu is None:
            controles["lignes_sans_compteur"] += 1
            continue
        if any(l.get(k) is not None and int(l.get(k) or 0) != v for k, v in zip(("reactions", "comments", "partages"), c)):
            controles["libelles_corrigeant_l_agent"] += 1
        if (l.get("post_url"), l.get("date_iso")) in remplacees:
            controles["lectures_remplacees"] += 1
            continue
        p["lectures"].append({"lu": lu, "inter": sum(c), "c": c, "capture": l.get("capture"), "semaine_capture": l.get("semaine_capture")})

    # 1.3.4 : doublons confirmés par l'utilisateur (même publication relevée sous deux adresses)
    fdoub = dossier / "Referentiel" / "doublons_facebook.json"
    if fdoub.exists():
        for d in json.loads(fdoub.read_text(encoding="utf-8")).get("doublons", []):
            if d.get("registre", "structures") != registre:
                continue
            a, b = P.par_url.get(d.get("garder")), P.par_url.get(d.get("ecarter"))
            if a is not None and b is not None and a is not b:
                fusionner(P, a, b)
                controles["doublons_fusionnes"] = controles.get("doublons_fusionnes", 0) + 1

    # Semaine 1 : la liste des publications vient du relevé transmis par l'utilisateur (ses mesures ne sont pas reprises)
    if legs_s1:
        for l in jsonl(dossier / "Donnees" / f"Semaine_{SEMAINE_1}" / "collecte_fb.jsonl"):
            if l.get("role") == "enregistrement" and l.get("semaine") == SEMAINE_1 and l.get("post_url"):
                p = P.ajouter(int(l["dept"]), l["post_url"], iso(l.get("date_post")), l.get("precision"), l.get("format"))
                p["source"].add("semaine_1")
                if not p["format"]:
                    p["format"], p["langue"] = l.get("format"), l.get("langue")

    # --- abonnés et identité des pages
    def abonnes_semaine(sem: str) -> dict[int, dict]:
        out: dict[int, dict] = {}
        for a in audience:
            if a.get("semaine") == sem and a.get("type") == "abonnes" and a.get("capture") == "jeudi":
                n = int(a["page"])
                exact = a.get("abonnes") if a.get("exact") else None
                if exact is None and (a.get("brut") or {}).get("exact"):
                    exact = nombre_brut(a["brut"]["exact"])
                if n not in out or (exact is not None and out[n]["abonnes"] is None):
                    out[n] = {"abonnes": exact, "arrondi": (a.get("brut") or {}).get("arrondi")}
        return out

    def identite_semaine(sem: str) -> dict[int, dict]:
        return {int(a["page"]): {"nom_affiche": a.get("nom_affiche"), "badge": a.get("badge")}
                for a in audience if a.get("semaine") == sem and a.get("type") == "identite"}

    ab = abonnes_semaine(S)
    ab_prec = {n: v["abonnes"] for n, v in abonnes_semaine(S1).items()}
    ref1 = dossier / "Donnees" / "reference_rapport_0001.json"      # abonnés à la clôture de la semaine 1 (rapport 1)
    if ref1.exists():
        r1 = json.loads(ref1.read_text(encoding="utf-8"))
        if r1.get("semaine") == S1:
            for n, v in r1["structures"].items():
                if ab_prec.get(int(n)) is None:
                    ab_prec[int(n)] = v.get("abonnes")
    ref0 = dossier / "Donnees" / "reference_rapport_0000.json"      # point de départ (rapport 0, 27/11/2026)
    ab_depart = {}
    if ref0.exists():
        ab_depart = {int(n): v.get("abonnes") for n, v in json.loads(ref0.read_text(encoding="utf-8"))["structures"].items()}
    ident, ident_prec = identite_semaine(S), identite_semaine(S1)

    couvertes: dict[str, set] = {}      # pages lues au moins une fois dans la semaine (statut ok ou incomplet)
    for c in couverture:
        if c.get("statut") in ("ok", "incomplete"):
            couvertes.setdefault(c.get("semaine"), set()).add(int(c["page"]))
    cov_jeudi = {int(c["page"]): c for c in couverture if c.get("capture") == "jeudi" and c.get("semaine") == S}

    if not ab and S not in couvertes and not cov_jeudi:
        return {"etat": NAQ, "programme": f"calcul_facebook v{VERSION}", "semaine": S, "structures": {},
                "motif": "aucune capture Facebook pour cette semaine", "temoin_fin": temoin}

    def dans(p, a, b):
        return p["date_post"] is not None and a <= p["date_post"] < b

    struct = {}
    T = {"abonnes": 0, "pages_avec_abonnes": 0, "abonnes_paires": 0, "abonnes_prec_paires": 0, "pages_avec_donnees": 0,
         "publications": 0, "interactions": 0, "pages_sans_publication": 0, "pages_une_publication": 0,
         "pages_identite": 0, "pages_sans_badge": 0, "pages_nom_lu": 0, "pages_nom_different": 0,
         "sans_mesure_definitive": 0, "mesures_provisoires_de_repli": 0,
         "interactions_finales": 0, "pages_avec_finales": 0}
    for n in numeros:
        pubs_S = [p for p in P.pubs if p["page"] == n and dans(p, debut, fin)]
        pubs_S1 = [p for p in P.pubs if p["page"] == n and dans(p, debut - timedelta(days=7), debut)]
        a, a_prec = ab.get(n, {}).get("abonnes"), ab_prec.get(n)
        dispo_S = n in couvertes.get(S, set())
        dispo_S1 = legs_s1 or n in couvertes.get(S1, set())

        # provisoire : mesure de la capture du jeudi de S ; à défaut, dernier relevé pris avant F + 6 h
        prov = []
        for p in pubs_S:
            lect = [x for x in p["lectures"] if x["capture"] == "jeudi" and x["semaine_capture"] == S]
            repli = not lect
            if repli:
                lect = [x for x in p["lectures"] if x["lu"] < fin + REPLI_APRES_CLOTURE]
            if lect:
                prov.append(max(lect, key=lambda y: y["lu"])["c"])
                T["mesures_provisoires_de_repli"] += repli
        # définitif : première lecture prise au moins 144 h après la publication (fin de journée si seule la date est connue)
        defin = []
        for p in pubs_S1:
            ref = p["date_post"] + (timedelta(days=1) if p["precision"] == "jour" else timedelta(0))
            ok = [x for x in p["lectures"] if x["lu"] - ref >= SIX_JOURS]
            if ok:
                defin.append(min(ok, key=lambda y: y["lu"])["inter"])
            else:
                T["sans_mesure_definitive"] += 1

        formats, langues = {}, {}
        for p in pubs_S:
            formats[p["format"] or "غير محدد"] = formats.get(p["format"] or "غير محدد", 0) + 1
            langues[p["langue"] or "غير محدد"] = langues.get(p["langue"] or "غير محدد", 0) + 1
        jours = {p["date_post"].strftime("%Y-%m-%d") for p in pubs_S} | set((jours_sites or {}).get(n, []))

        if not dispo_S:
            pub = jsp = rr = cc = ss = ii = None
            tm = NAQ
        else:
            pub, jsp = len(pubs_S), 7 - len(jours)
            if not pubs_S:
                rr = cc = ss = ii = 0
                tm = AUCUNE
            elif not prov:
                rr = cc = ss = ii = None
                tm = NAQ
            else:
                rr, cc, ss = (sum(v[i] for v in prov) for i in range(3))
                ii = rr + cc + ss
                tm = mediane([sum(v) / a for v in prov]) if a else NAQ
        if not dispo_S1:
            ip, tmp = None, NAQ
        elif not pubs_S1:
            ip, tmp = 0, AUCUNE
        elif not defin:
            ip, tmp = None, NAQ
        else:
            ip = sum(defin)
            tmp = mediane([v / a_prec for v in defin]) if a_prec else NAQ

        nom = ident.get(n, {}).get("nom_affiche")
        nom_ar = nom_arabe(nom)
        nom_cmp, nom_ref = nom_comparable(nom), nom_comparable(NOMS_0001.get(str(n)))
        e = {
            "abonnes": a, "abonnes_arrondi": ab.get(n, {}).get("arrondi"),
            "variation": evolution(a, a_prec), "variation_cumul": evolution(a, ab_depart.get(n)),
            "variation_abs": (a - a_prec) if (a is not None and a_prec) else None,
            "abonnes_precedent": a_prec,
            "publications": pub, "jours_sans_publication": jsp,
            "reactions": rr, "commentaires": cc, "partages": ss, "interactions": ii,
            "publications_mesurees": len(prov), "taux_median": tm,
            "interactions_precedent": ip, "taux_median_precedent": tmp,
            "publications_precedent": len(pubs_S1) if dispo_S1 else None, "publications_precedent_mesurees": len(defin),
            "formats": formats, "langues": langues, "bilingues": langues.get("ar+fr", 0),
            "disparues": sum(1 for p in pubs_S + pubs_S1 if p["disparu"]),
            "a_verifier": sum(1 for p in pubs_S if p["a_verifier"]),
            "badge": ident.get(n, {}).get("badge"), "nom_affiche": nom,
            "nom_change": bool(ident.get(n) and ident_prec.get(n) and ident[n]["nom_affiche"] != ident_prec[n]["nom_affiche"]),
            "nom_arabe": nom_ar, "nom_rapport_0001": NOMS_0001.get(str(n)),
            "nom_conforme": (nom_cmp == nom_ref) if nom_cmp else None,
            "couverture_cloture": (cov_jeudi.get(n) or {}).get("statut"),
        }
        e["phrase"] = phrase_structure(e, n)
        struct[str(n)] = e

        if dispo_S:
            T["pages_avec_donnees"] += 1
            T["publications"] += len(pubs_S)
            T["interactions"] += ii or 0
            T["pages_sans_publication"] += (len(pubs_S) == 0)
            T["pages_une_publication"] += (len(pubs_S) == 1)
        if dispo_S1 and ip is not None:
            T["interactions_finales"] += ip
            T["pages_avec_finales"] += 1
        if e["badge"] is not None:
            T["pages_identite"] += 1
            T["pages_sans_badge"] += (e["badge"] is False)
        if e["nom_conforme"] is not None:
            T["pages_nom_lu"] += 1
            T["pages_nom_different"] += (not e["nom_conforme"])
        if a is not None:
            T["abonnes"] += a
            T["pages_avec_abonnes"] += 1
            if a_prec:
                T["abonnes_paires"] += a
                T["abonnes_prec_paires"] += a_prec

    # 1.3.4 : doublons probables, signalés sans fusion (l'utilisateur confirme et les inscrit au registre) : même page,
    # publiées dans la semaine ou la précédente à moins de 4 jours d'écart, jamais lues par une même capture, avec deux lectures à moins de 72 h
    # d'intervalle qui donnent le même nombre de partages (3 au moins) et des réactions à 10 % près
    probables = []
    fen = [q for q in P.pubs if q["date_post"] and debut - timedelta(days=7) <= q["date_post"] < fin and q["lectures"]]
    for i, a_ in enumerate(fen):
        for b_ in fen[i + 1:]:
            if a_["page"] != b_["page"]:
                continue
            if abs(a_["date_post"] - b_["date_post"]) > timedelta(days=4):
                continue
            if any(x["capture"] == y["capture"] and abs(x["lu"] - y["lu"]) < timedelta(hours=12)
                   for x in a_["lectures"] for y in b_["lectures"]):
                continue                    # lues au cours d'une même capture : deux publications distinctes
            proche = any(abs(x["lu"] - y["lu"]) <= timedelta(hours=72) and x["c"][2] == y["c"][2] >= 3
                         and abs(x["c"][0] - y["c"][0]) <= max(2, 0.1 * max(x["c"][0], y["c"][0]))
                         for x in a_["lectures"] for y in b_["lectures"])
            if proche:
                probables.append({"page": a_["page"], "adresses": [sorted(a_["urls"])[0], sorted(b_["urls"])[0]],
                                  "dates": [a_["date_post"].strftime(FMT_MIN), b_["date_post"].strftime(FMT_MIN)]})

    return {
        "etat": "ok" if temoin else "partielle",
        "programme": f"calcul_facebook v{VERSION}",
        "semaine": S,
        "temoin_fin": temoin,
        "pages": len(numeros),
        "totaux": T,
        "controles": controles,
        "doublons_probables": probables,
        "structures": struct,
    }


# ---------------------------------------------------------------- phrases (écrites par le programme)
def _variation_nulle(v: str) -> bool:
    return v in ("%0,00", "%0,00+", "%0,00-")


def _abonnes(e: dict, n: int) -> str:
    """Fin de phrase sur l'audience ; deux tournures équivalentes, choisies selon le numéro de la structure."""
    v = e.get("variation")
    if e.get("abonnes") is None:
        return ""
    if v in (None, NAQ):
        return f"، ويتابع الصفحة عند الإغلاق {quantite(e['abonnes'], 'متابع')}"
    if _variation_nulle(v):
        return "، دون أي تغير في عدد متابعي الصفحة"
    return (f"، وتغير عدد متابعي الصفحة بنسبة {v}" if (n // 2) % 2 == 0 else f"، مع تغير في عدد متابعي الصفحة قدره {v}")


def phrase_structure(e: dict, n: int) -> str:
    """Phrase Facebook de la fiche, dans la manière des fiches du rapport 1 : une phrase liée
    (production, interactions, audience) plutôt qu'une suite de phrases sur un même moule.
    Le choix entre tournures équivalentes dépend du numéro de la structure : même entrée, même texte."""
    p = e.get("publications")
    if p is None:
        if e.get("abonnes") is not None and e.get("variation") not in (None, NAQ):
            return "تعذر رصد منشورات صفحة القطاع على فيسبوك هذا الأسبوع" + _abonnes(e, n) + "."
        return "لم تُرصد معطيات صفحة القطاع على فيسبوك هذا الأسبوع."
    if p == 0:
        debut = ("لم تنشر صفحة القطاع على فيسبوك أي منشور خلال الأسبوع" if n % 2
                 else "خلت صفحة القطاع على فيسبوك من أي منشور جديد طوال الأسبوع")
        return debut + _abonnes(e, n) + "."
    P = quantite(p, "منشور", objet=True)
    i, t = e.get("interactions"), e.get("taux_median")
    taux = ""
    if isinstance(t, str) and t.startswith("%") and i:
        taux = (f"، بنسبة تفاعل قدرها {t}" if e.get("publications_mesurees") == 1 else f"، بوسيط نسبة تفاعل قدره {t}")
    if i is None:
        s = f"نشرت صفحة القطاع على فيسبوك {P} خلال الأسبوع، ولم يتسنّ قياس تفاعلاتها عند الإغلاق"
    elif i == 0:
        s = f"نشرت صفحة القطاع على فيسبوك {P} خلال الأسبوع، دون أي تفاعل مسجل عند الإغلاق"
    elif n % 2:
        sujet = {1: "وسجل هذا المنشور", 2: "وسجل المنشوران"}.get(p, "وسجلت هذه المنشورات")
        s = f"نشرت صفحة القطاع على فيسبوك {P} خلال الأسبوع، {sujet} {quantite(i, 'تفاعل', objet=True)} عند الإغلاق"
    else:
        verbe = {1: "سجل", 2: "سجلا"}.get(p, "سجلت")
        s = f"على مستوى فيسبوك، نشرت صفحة القطاع خلال الأسبوع {P} {verbe} {quantite(i, 'تفاعل', objet=True)} عند الإغلاق"
    return s + taux + _abonnes(e, n) + "."


def phrase_identite(T: dict, total: int) -> str | None:
    """Puce « التوثيق والتسمية », dans les termes du rapport 1 : pages sans badge bleu, pages dont le nom
    arabe affiché diffère du nom arabe de la structure dans le rapport 0001."""
    n, sb, nl, nd = T["pages_identite"], T["pages_sans_badge"], T["pages_nom_lu"], T["pages_nom_different"]
    if n < 3:
        return None
    base = (f"من بين {quantite(n, 'صفحة')} قطاعية على فيسبوك" if n == total
            else f"من بين {quantite(n, 'صفحة')} قطاعية أمكن رصد هويتها على فيسبوك")
    if sb == 0:
        badge = "تحمل جميعها الشارة الزرقاء للتوثيق"
    else:
        badge = f"لا تحمل {quantite(sb, 'صفحة')} منها الشارة الزرقاء للتوثيق"
    if not nl:
        nom = "ولم يتسنّ رصد أسمائها"
    elif nd == 0:
        nom = "وتطابق أسماؤها التسمية الرسمية للقطاعات"
    else:
        sujet = {1: "واحدة", 2: "اثنتان"}.get(nd, milliers(nd))
        nom = f"فيما تحمل {sujet} منها اسما مغايرا للتسمية الرسمية للقطاعات"
        if nl < n:
            nom += f"، من بين {quantite(nl, 'صفحة')} أمكن قراءة أسمائها"
    return f"التوثيق والتسمية: {base}، {badge}، {nom}."


MOIS_AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغشت", "سبتمبر", "أكتوبر", "نوفمبر", "دجمبر"]


def periode_precedente(semaine: str | None) -> str:
    """« من 11 إلى 17 دجمبر 2026 » pour la semaine qui précède celle du rapport."""
    if not semaine:
        return ""
    d = datetime.strptime(semaine, "%Y-%m-%d") - timedelta(days=7)
    f = d + timedelta(days=6)
    if d.month == f.month:
        return f"من {d.day:02d} إلى {f.day:02d} {MOIS_AR[f.month - 1]} {f.year}"
    if d.year == f.year:
        return f"من {d.day:02d} {MOIS_AR[d.month - 1]} إلى {f.day:02d} {MOIS_AR[f.month - 1]} {f.year}"
    return f"من {d.day:02d} {MOIS_AR[d.month - 1]} {d.year} إلى {f.day:02d} {MOIS_AR[f.month - 1]} {f.year}"


def phrase_finales(T: dict, total: int, semaine: str | None) -> str:
    """Suite de la puce « التفاعل » : total définitif (mesure prise six jours au moins après la publication) des
    interactions de la semaine précédente, avec ses limites (publications sans mesure définitive, pages sans donnée)."""
    if not T.get("pages_avec_finales"):
        return ""
    per = periode_precedente(semaine)
    per = f" ({per})" if per else ""
    y = T["interactions_finales"]
    if y:
        t = f" وسجلت منشورات الأسبوع السابق{per} إجماليا نهائيا للتفاعلات قدره {milliers(y)}"
    else:
        t = f" ولم تسجل منشورات الأسبوع السابق{per} أي تفاعل في القياس النهائي"
    k = T.get("sans_mesure_definitive", 0)
    if k:
        t += f"، دون احتساب {quantite(k, 'منشور', objet=k != 1)} " + ("تعذر قياسه بعد ستة أيام من نشره" if k == 1 else
              "تعذر قياسهما بعد ستة أيام من نشرهما" if k == 2 else "تعذر قياسها بعد ستة أيام من نشرها")
    if T["pages_avec_finales"] < total:
        t += f"، وتخص هذه القيمة {quantite(T['pages_avec_finales'], 'صفحة', objet=True)} من أصل {total}"
    return t + "."


def phrases_resume(fb: dict) -> dict:
    """Phrases chiffrées Facebook du résumé exécutif."""
    if fb.get("etat") == NAQ:
        return {}
    T, total = fb["totaux"], fb["pages"]
    p = {}
    if T["pages_avec_abonnes"]:
        t = f"الجمهور: يتابع الصفحات الرسمية للقطاعات على فيسبوك {quantite(T['abonnes'], 'متابع')} عند إغلاق الأسبوع"
        prec = T["abonnes_prec_paires"]
        if prec:
            taux = pourcent(100 * (T["abonnes_paires"] - prec) / prec, 2, signe=True)
            if T["abonnes_paires"] == T["abonnes"]:          # toutes les pages lues ont une valeur la semaine précédente
                d = T["abonnes"] - prec
                t += f"، مقابل {quantite(prec, 'متابع')} قبل أسبوع"   # décision du 25/12/2026 : « مقابل » autorisé
                if d == 0:
                    t += "، دون أي تغير"
                else:
                    nom = f" {forme(abs(d), 'متابع')}" if abs(d) > 2 else ""
                    t += f"؛ أي بتغير قدره {signe_nombre(d)}{nom}، وبنسبة {taux}"
            else:
                t += f"، بتغير أسبوعي قدره {taux}"
        if T["pages_avec_abonnes"] < total:
            t += f"، استنادا إلى معطيات {quantite(T['pages_avec_abonnes'], 'صفحة', objet=True)} من أصل {total}"
        p["facebook_audience"] = t + "."
    if T["pages_avec_donnees"]:
        if T["publications"]:
            t = (f"الإنتاج: نشرت الصفحات الرسمية للقطاعات {quantite(T['publications'], 'منشور', objet=True)} على فيسبوك خلال الأسبوع، "
                 f"أي بمتوسط {moyenne(T['publications'] / T['pages_avec_donnees'])} منشور للصفحة")
            sans, une = T["pages_sans_publication"], T["pages_une_publication"]
            chacune = {1: "", 2: " لكل منهما"}.get(une, " لكل منها")
            if sans and une:
                t += (f". وخلت {quantite(sans, 'صفحة')} من أي منشور، في حين اقتصرت {quantite(une, 'صفحة')} "
                      f"على منشور واحد{chacune}")
            elif sans:
                t += f"، في حين خلت {quantite(sans, 'صفحة')} من أي منشور"
            elif une:
                t += f"، في حين اقتصرت {quantite(une, 'صفحة')} على منشور واحد{chacune}"
        else:
            t = "الإنتاج: لم تنشر الصفحات الرسمية للقطاعات أي منشور على فيسبوك خلال الأسبوع"
        t += "."
        if T["pages_avec_donnees"] < total:
            t += f" وتخص هذه الأرقام {quantite(T['pages_avec_donnees'], 'صفحة', objet=True)} من أصل {total}."
        p["facebook_production"] = t
        if T["publications"]:
            p["facebook_interaction"] = (f"التفاعل: وصل الإجمالي المؤقت لتفاعلات منشورات الأسبوع إلى {milliers(T['interactions'])}، "
                                         "ويُرصد الإجمالي النهائي بعد ستة أيام من النشر." if T["interactions"]
                                         else "التفاعل: لم تسجل منشورات الأسبوع أي تفاعل عند الإغلاق.")
        p["facebook_interaction"] = p.get("facebook_interaction", "التفاعل:") + phrase_finales(T, total, fb.get("semaine"))
    ident = phrase_identite(T, total)
    if ident:
        p["facebook_identite"] = ident
    if fb.get("etat") == "partielle":
        p["facebook_reserve"] = "لم يكتمل الرصد الختامي لصفحات فيسبوك هذا الأسبوع؛ لذا تقتصر الأرقام الواردة أعلاه على ما أمكن رصده."
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dossier", required=True)
    ap.add_argument("--semaine", required=True)
    ap.add_argument("--registre", default="structures")
    a = ap.parse_args()
    debut = datetime.strptime(a.semaine, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    r = calculer(Path(a.dossier), debut, registre=a.registre)
    r["phrases"] = phrases_resume(r)
    print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
