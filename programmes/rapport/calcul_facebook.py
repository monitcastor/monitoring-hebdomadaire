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
  - taux d'interaction d'une publication = interactions / abonnés de la page à
    la clôture de sa semaine ; le rapport en donne la valeur médiane.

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
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from accords import milliers, nombre_nom, pourcent  # noqa: E402

VERSION = "1.0.0"
NAQ = "ناقصة"
AUCUNE = "لا منشورات"
SIX_JOURS = timedelta(hours=144)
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


class Publications:
    """Regroupe les lignes d'une même publication, même si Facebook l'a affichée sous deux adresses.

    Même publication : même adresse ; sinon même identifiant numérique ; sinon même page et même minute,
    à condition qu'un seul candidat convienne et qu'il ne s'y oppose ni par un autre identifiant numérique
    ni par un autre format (deux photos, ou un texte et un partage, publiés la même minute restent distincts).
    """

    def __init__(self):
        self.pubs: list[dict] = []
        self.par_url: dict[str, dict] = {}
        self.par_num: dict[tuple, dict] = {}
        self.par_minute: dict[tuple, list] = {}

    @staticmethod
    def compatible(p: dict, num: str | None, fmt: str | None) -> bool:
        if num and p["nums"] and num not in p["nums"]:
            return False
        if fmt and p["format"] and fmt != p["format"]:
            return False
        return True

    def trouver(self, page: int, url: str | None, date_post: datetime | None, precision: str | None, fmt: str | None = None) -> dict | None:
        if url and url in self.par_url:
            return self.par_url[url]
        num = ident_num(url)
        if num and (page, num) in self.par_num:
            return self.par_num[(page, num)]
        if date_post and precision == "minute":
            cands = [p for p in self.par_minute.get((page, date_post), []) if self.compatible(p, num, fmt)]
            if len(cands) == 1:
                return cands[0]
        return None

    def ajouter(self, page: int, url: str | None, date_post: datetime | None, precision: str | None, fmt: str | None = None) -> dict:
        p = self.trouver(page, url, date_post, precision, fmt)
        if p is None:
            p = {"page": page, "urls": set(), "nums": set(), "date_post": None, "precision": None, "lectures": [],
                 "format": None, "langue": None, "disparu": False, "a_verifier": False, "source": set()}
            self.pubs.append(p)
        if url:
            p["urls"].add(url)
            self.par_url[url] = p
            num = ident_num(url)
            if num:
                p["nums"].add(num)
                self.par_num[(page, num)] = p
        if fmt and not p["format"]:
            p["format"] = fmt
        if date_post and (p["date_post"] is None or (precision == "minute" and p["precision"] != "minute")):
            p["date_post"], p["precision"] = date_post, precision
        if p["date_post"] and p["precision"] == "minute":
            lst = self.par_minute.setdefault((page, p["date_post"]), [])
            if p not in lst:
                lst.append(p)
        return p


def compteurs(l: dict) -> tuple[int, int, int] | None:
    """Réactions, commentaires, partages d'une ligne ; le libellé brut fait foi quand il est lisible."""
    brut = l.get("brut") or {}
    vals = []
    for cle in ("reactions", "comments", "partages"):
        v = nombre_brut(brut.get(cle))
        if v is None and l.get(cle) is not None:
            v = nombre_brut(l.get(cle))
        vals.append(v)
    if all(v is None for v in vals):
        return None
    return tuple(int(v or 0) for v in vals)


DUEL_ACC = {"منشور": "منشورين", "تفاعل": "تفاعلين", "متابع": "متابعَين", "صفحة": "صفحتين"}


def nombre_objet(n: int, nom: str) -> str:
    """Comme nombre_nom, mais au cas direct (complément d'objet) : 2 -> duel accusatif (« منشورين »)."""
    if abs(int(n)) == 2 and nom in DUEL_ACC:
        return DUEL_ACC[nom]
    return nombre_nom(n, nom)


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
    controles = {"libelles_corrigeant_l_agent": 0, "lignes_sans_compteur": 0}
    for l in collecte:
        page = int(l.get("page") or l.get("dept") or 0)
        p = P.ajouter(page, l.get("post_url"), iso(l.get("date_post")), l.get("precision"),
                      l.get("format") if l.get("role") == "enregistrement" else None)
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
        p["lectures"].append({"lu": lu, "inter": sum(c), "c": c, "capture": l.get("capture"), "semaine_capture": l.get("semaine_capture")})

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
         "publications": 0, "interactions": 0, "pages_sans_publication": 0,
         "sans_mesure_definitive": 0, "mesures_provisoires_de_repli": 0}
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

        e = {
            "abonnes": a, "abonnes_arrondi": ab.get(n, {}).get("arrondi"),
            "variation": evolution(a, a_prec), "variation_cumul": evolution(a, ab_depart.get(n)),
            "publications": pub, "jours_sans_publication": jsp,
            "reactions": rr, "commentaires": cc, "partages": ss, "interactions": ii,
            "publications_mesurees": len(prov), "taux_median": tm,
            "interactions_precedent": ip, "taux_median_precedent": tmp,
            "publications_precedent": len(pubs_S1) if dispo_S1 else None, "publications_precedent_mesurees": len(defin),
            "formats": formats, "langues": langues, "bilingues": langues.get("ar+fr", 0),
            "disparues": sum(1 for p in pubs_S + pubs_S1 if p["disparu"]),
            "a_verifier": sum(1 for p in pubs_S if p["a_verifier"]),
            "badge": ident.get(n, {}).get("badge"), "nom_affiche": ident.get(n, {}).get("nom_affiche"),
            "nom_change": bool(ident.get(n) and ident_prec.get(n) and ident[n]["nom_affiche"] != ident_prec[n]["nom_affiche"]),
            "couverture_cloture": (cov_jeudi.get(n) or {}).get("statut"),
        }
        e["phrase"] = phrase_structure(e)
        struct[str(n)] = e

        if dispo_S:
            T["pages_avec_donnees"] += 1
            T["publications"] += len(pubs_S)
            T["interactions"] += ii or 0
            T["pages_sans_publication"] += (len(pubs_S) == 0)
        if a is not None:
            T["abonnes"] += a
            T["pages_avec_abonnes"] += 1
            if a_prec:
                T["abonnes_paires"] += a
                T["abonnes_prec_paires"] += a_prec

    return {
        "etat": "ok" if temoin else "partielle",
        "programme": f"calcul_facebook v{VERSION}",
        "semaine": S,
        "temoin_fin": temoin,
        "pages": len(numeros),
        "totaux": T,
        "controles": controles,
        "structures": struct,
    }


# ---------------------------------------------------------------- phrases (écrites par le programme)
def phrase_structure(e: dict) -> str:
    if e["publications"] is None:
        return ""
    morceaux = []
    if e["publications"] == 0:
        morceaux.append("لم تنشر صفحة القطاع على فيسبوك أي منشور خلال الأسبوع.")
    else:
        t = f"نشرت صفحة القطاع على فيسبوك {nombre_objet(e['publications'], 'منشور')} خلال الأسبوع"
        if e["interactions"] is not None:
            t += f"، وسجلت {nombre_objet(e['interactions'], 'تفاعل')} عند إغلاق الأسبوع (قيمة مؤقتة)"
        morceaux.append(t + ".")
    if e["abonnes"] is not None:
        t = f"وكان عدد متابعيها {milliers(e['abonnes'])} عند الإغلاق"
        morceaux.append(t + (f"، بتغير أسبوعي قدره {e['variation']}." if e["variation"] != NAQ else "."))
    return " ".join(morceaux)


def phrases_resume(fb: dict) -> dict:
    """Phrases chiffrées Facebook du résumé exécutif."""
    if fb.get("etat") == NAQ:
        return {}
    T, total = fb["totaux"], fb["pages"]
    p = {}
    if T["pages_avec_abonnes"]:
        t = f"الجمهور: يتابع الصفحات الرسمية للقطاعات على فيسبوك {nombre_objet(T['abonnes'], 'متابع')} عند إغلاق الأسبوع"
        if T["abonnes_prec_paires"]:
            t += f"، بتغير أسبوعي قدره {pourcent(100 * (T['abonnes_paires'] - T['abonnes_prec_paires']) / T['abonnes_prec_paires'], 2, signe=True)}"
        if T["pages_avec_abonnes"] < total:
            t += f"، وذلك على أساس {nombre_nom(T['pages_avec_abonnes'], 'صفحة')} من أصل {total}"
        p["facebook_audience"] = t + "."
    if T["pages_avec_donnees"]:
        t = f"الإنتاج: نشرت الصفحات الرسمية للقطاعات {nombre_objet(T['publications'], 'منشور')} على فيسبوك خلال الأسبوع"
        if T["pages_sans_publication"]:
            t += f"، ولم تنشر {nombre_nom(T['pages_sans_publication'], 'صفحة')} أي منشور"
        if T["pages_avec_donnees"] < total:
            t += f"، وذلك على أساس {nombre_nom(T['pages_avec_donnees'], 'صفحة')} من أصل {total}"
        p["facebook_production"] = t + "."
        p["facebook_interaction"] = f"التفاعل: سجلت منشورات الأسبوع {nombre_objet(T['interactions'], 'تفاعل')} عند إغلاق الأسبوع (قيمة مؤقتة)."
    if fb.get("etat") == "partielle":
        p["facebook_reserve"] = "لم تكتمل عملية الرصد الختامية لصفحات فيسبوك هذا الأسبوع، وتُعرض المعطيات المتاحة كما هي."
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
