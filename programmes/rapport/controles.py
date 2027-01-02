#!/usr/bin/env python3
"""Contrôles du brouillon Word avant remise (programme figé).

Usage : python3 controles.py BROUILLON.docx CALCULS.json TEXTES.json
Affiche une ligne par contrôle (OK / ECHEC) et sort avec le code 1 si un contrôle échoue.
Les lignes AVIS (même moule de phrase repris dans beaucoup de paragraphes) n'ont pas d'effet sur le
résultat : elles signalent des passages à relire pour le Standard d'humanisation des livrables.
"""
from __future__ import annotations

import json
import re
import sys
import zipfile

VERSION = "1.7.0"  # 1.7.0 : sous-ligne « منها اجتماعات للجان وزارية » vérifiée (présence, « لا ينطبق », nombre égal aux calculs) (décision du 2027/01/02) ; 1.6.0 : année écrite une fois dans toute période dont les deux dates sont de la même année, en-tête des pages compris (décision du 2027/01/01) ; 1.5.0 : règles du rapport 0005 envoyé (décisions du 2027/01/01) : dates en chiffres au format aaaa/mm/jj, écrites de gauche à droite ; « فاتح » pour le premier jour du mois ; année écrite une fois dans les périodes de la couverture et du tableau d'identification ; libellés d'identification ; « لا ينطبق » dans la sous-ligne des autorités locales ; tournures corrigées (« تم نشر منشور واحد »، « دون احتساب منشور واحد »، « منشورا على صفحة القطاع »، « فيما تم رصد مشاكل »، « كالاجتماع… »، « كالتفاعلات… ») ; 1.4.0 : « مقابل » autorisé (décision du 25/12/2026) ; contrôles des chiffres (totaux = sommes ; phrases chiffrées et paragraphes des fiches présents tels quels dans le document)
POLICES = {"Louguiya", "LouguiyaFR"}
APPRECIATION = ["ارتفاع", "انخفاض", "تراجع", "تحسن", "ضعف", "قوة", "ملحوظ", "لافت", "ممتاز", "استقرار",
                "أفضل", "أسوأ", "مميز", "متميز", "جيد", "سيئ", "ضعيف", "قوي", "كبير", "هام", "مهم"]
STRUCTURES = 32


def main() -> int:
    docx, calc, textes = sys.argv[1:4]
    z = zipfile.ZipFile(docx)
    xml = z.read("word/document.xml").decode("utf-8")
    entete = "".join(z.read(n).decode("utf-8") for n in z.namelist() if re.match(r"word/(header|footer)\d*\.xml", n))
    texte = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))
    paragraphes = ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p)) for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)]
    C = json.load(open(calc, encoding="utf-8"))
    T = json.load(open(textes, encoding="utf-8"))
    redige = " ".join([T.get("resume", "")] + list(T.get("notes", {}).values()))
    res = []

    def ctl(nom, ok, detail=""):
        res.append((nom, ok, detail))

    polices = set(re.findall(r'w:(?:ascii|hAnsi|cs|eastAsia)="([^"]+)"', xml + entete))
    ctl("polices Louguiya / LouguiyaFR seules", polices <= POLICES, ", ".join(sorted(polices - POLICES)))
    interdits = [c for c in texte + entete if "٠" <= c <= "٩" or "۰" <= c <= "۹"]
    ctl("aucun chiffre ٠-٩ / ۰-۹", not interdits, f"{len(interdits)} trouvé(s)")
    ctl("aucun paragraphe commençant par « و »", not [p for p in paragraphes if re.match(r"\s*و\s", p)])
    ctl("aucun caractère de contrôle de direction", not re.search(r"[‪-‮⁦-⁩]", texte + redige)
        and not re.search(r"[\u200e\u200f\u061c]", redige))
    # Règle arabe des signes : « + » / « - » devant le nombre (à sa droite), « % » après (à sa gauche).
    # Le générateur écrit chaque nombre signé ou en pourcentage sous la forme RLM, signe, nombre, RLM.
    mal = re.findall(r"(?<![\u200f+\-])%[0-9][0-9.,]*|[0-9][+\-](?![0-9])|(?<!\u200f)[+\-]%[0-9]", "\n".join(paragraphes))
    ctl("signes + / - devant le nombre et % après, selon la règle arabe", not mal, "، ".join(sorted(set(mal))[:5]))
    ctl("aucun —, · ou | dans le texte", not re.search(r"[—·|]", texte))
    ctl("aucun « بلغ / يبلغ / ما عدده » dans le document",
        not re.search(r"(?<![\u0600-\u06FF])(?:بلغ|يبلغ|بلغت|تبلغ|ما عدده)(?![\u0600-\u06FF])", texte))
    comptes = re.findall(r"(?<![0-9.,%])[012] (?:منشور|تفاعل|تغطي|صفح|موقع|قطاع|متابع)", texte)
    ctl("aucun « 0 », « 1 » ou « 2 » en chiffre devant un nom compté", not comptes, "، ".join(sorted(set(comptes))))
    ctl("signature « محمد المشري الرباني »", "محمد المشري الرباني" in texte)
    ctl("numéro du rapport en page de garde", C["numero"] in texte, C["numero"])
    fiches = re.findall(r"بطاقة (.+?)(?=المحور)", texte)
    ctl(f"{STRUCTURES} fiches de structure", len(fiches) == STRUCTURES, f"{len(fiches)} trouvée(s)")
    ctl("aucun chiffre dans les textes rédigés", not re.search(r"[0-9٠-٩۰-۹]", redige))
    mots = [m for m in APPRECIATION if re.search(rf"(?<![؀-ۿ]){m}(?![؀-ۿ])", redige)]
    ctl("aucun mot d'appréciation dans les textes rédigés", not mots, "، ".join(mots))
    ctl("aucune mention de Rimnow ou d'automatisation dans le document",
        not re.search(r"[Rr]imnow|موريتانيا الآن|الذكاء الاصطناعي|ذكاء اصطناعي|(?<![\u0600-\u06FF])(?:آلي|آليا|الآلي)(?![\u0600-\u06FF])", texte + redige))

    # 1.4.0 (décision du 25/12/2026) : contrôles des chiffres
    def sans_marques(x: str) -> str:
        return re.sub(r"\s+", " ", x.replace("\u200f", "")).strip()
    def ordre_signe(x: str) -> str:              # « %0,46+ » (notation des programmes) -> « +%0,46 » (document)
        return re.sub(r"(%\d[\d.,]*|(?<![\d.,%])\d[\d.,]*)([+\-])(?!\d)", r"\2\1", x)
    doc = sans_marques(" ".join(paragraphes))
    fb = C.get("facebook") or {}
    if fb.get("etat") != "ناقصة" and fb.get("structures"):
        S, Tt = fb["structures"].values(), fb.get("totaux", {})
        somme = lambda k: sum(v.get(k) or 0 for v in S)
        ctl("Facebook : totaux = somme des pages (publications, interactions, abonnés)",
            somme("publications") == Tt.get("publications") and somme("interactions") == Tt.get("interactions")
            and somme("abonnes") == Tt.get("abonnes"))
        if "interactions_finales" in Tt:
            ctl("Facebook : total définitif = somme des pages", somme("interactions_precedent") == Tt["interactions_finales"])
    pr = C.get("presse") or {}
    if pr.get("etat") == "ok":
        ctl("presse : activités communes = somme du registre",
            sum(a["couvertures"] for a in pr.get("activites", [])) == pr.get("articles_communs"))
        cs = pr.get("conseil") or {}
        ctl("presse : Conseil des ministres = somme des séances",
            sum(x["couvertures"] for x in cs.get("seances", [])) == cs.get("couvertures", 0))
    absentes = [k for k, ph in (C.get("phrases") or {}).items() if ph and sans_marques(ordre_signe(ph)) not in doc]
    ctl("phrases chiffrées du résumé présentes telles quelles", not absentes, ", ".join(absentes))
    absentes = [n for n, ph in (C.get("legendes") or {}).items() if ph and sans_marques(ordre_signe(ph)) not in doc]
    ctl("paragraphes chiffrés des fiches présents tels quels", not absentes, "fiches " + ", ".join(absentes))

    # 1.5.0 (décisions du 2027/01/01, rapport 0005 envoyé)
    tout = texte + " " + "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", entete))
    dates_num = re.findall(r"(?<![\d/])\d+(?:/\d+)+(?![\d/])|(?<![\d-])\d+-\d+-\d+(?![\d-])", tout)
    mauvaises = [d for d in dates_num if not re.fullmatch(r"\d{4}/\d{2}/\d{2}", d)]
    ctl("dates en chiffres au format aaaa/mm/jj", not mauvaises, "، ".join(sorted(set(mauvaises))[:5]))
    inversables = []
    for r in re.findall(r"<w:r>.*?</w:r>|<w:r [^>]*>.*?</w:r>", xml + entete, re.S):
        t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", r))
        if re.search(r"\d{4}/\d{2}/\d{2}", t) and (re.search(r"<w:rtl/>|<w:rtl w:val=\"(?:1|true)\"/>", r) or re.search(r"[^\d/]", t.strip())):
            inversables.append(t)
    ctl("dates aaaa/mm/jj écrites seules, de gauche à droite (Word ne les inverse pas)", not inversables, "، ".join(inversables[:3]))
    MOIS = "يناير|فبراير|مارس|أبريل|مايو|يونيو|يوليو|أغشت|سبتمبر|أكتوبر|نوفمبر|دجمبر"
    ctl("« فاتح » pour le premier jour du mois", not re.search(rf"(?<![\d.,])0?1 (?:{MOIS})", tout))
    ctl("libellés d'identification « الفترة المرجعية للرصد » et « وجهة التقرير »",
        "الفترة المرجعية للرصد" in texte and "وجهة التقرير" in texte and "الجهة المرسل إليها" not in texte)
    jour = rf"(?:\d{{1,2}}|فاتح) (?:{MOIS})"
    doubles = [m.group(0) for m in re.finditer(rf"{jour} (\d{{4}}) إلى {jour} (\d{{4}})", tout) if m.group(1) == m.group(2)]
    ctl("année écrite une fois dans les périodes d'une même année (tout le document, en-tête compris)", not doubles,
        "، ".join(sorted(set(doubles))[:3]))
    fautes = [f for f in ("تم نشر منشورا", "احتساب منشورا واحدا", "منشورا واحدا على صفحة القطاع", "رُصدت مشاكل",
                          "كما في أسطر الاجتماع", "كما في التفاعلات") if f in texte]
    ctl("tournures du rapport 0005 envoyé", not fautes, "، ".join(fautes))
    ligne_al = next((r for r in re.findall(r"<w:tr[ >].*?</w:tr>", xml, re.S) if "منها أنشطة للسلطات المحلية" in r), None)
    if ligne_al:
        cases = ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", c)).strip() for c in re.findall(r"<w:tc>.*?</w:tc>", ligne_al, re.S)]
        ctl("« لا ينطبق » dans la sous-ligne des autorités locales", all(cases[1:]), f"{cases.count('') - 1} case(s) vide(s)")
    ligne_cm = next((r for r in re.findall(r"<w:tr[ >].*?</w:tr>", xml, re.S) if "منها اجتماعات للجان وزارية" in r), None)
    ctl("sous-ligne « منها اجتماعات للجان وزارية » sous la ligne du Premier Ministère", ligne_cm is not None)
    if ligne_cm:
        cases = ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", c)).strip() for c in re.findall(r"<w:tc>.*?</w:tc>", ligne_cm, re.S)]
        ctl("« لا ينطبق » dans la sous-ligne des comités interministériels", all(cases[1:]), f"{cases.count('') - 1} case(s) vide(s)")
        p1 = (C.get("presse") or {}).get("structures", {}).get("1") or {}
        if (C.get("presse") or {}).get("etat") != "ناقصة" and "comites_ministeriels" in p1:
            att = p1["comites_ministeriels"]
            ctl("sous-ligne des comités interministériels = calculs, au plus les couvertures de la Primature",
                str(att) in cases and att <= p1.get("couvertures", 0), f"attendu {att}")

    # Avis (sans effet sur le résultat) : même moule de phrase repris dans beaucoup de fiches. Les chiffres
    # sont neutralisés pour comparer les moules ; la phrase imposée « لم تُرصد معطيات كافية » est exclue.
    moules = {}
    for ph in re.split(r"(?<=[.؛])\s+", " ".join(paragraphes)):
        m = re.sub(r"[0-9][0-9.,]*", "#", ph.strip())
        if len(m) > 30 and "معطيات كافية" not in m and not m.startswith(("بطاقة", "المحور")):
            moules[m] = moules.get(m, 0) + 1
    avis = [(k, m) for m, k in moules.items() if k >= 6]

    echec = False
    for nom, ok, detail in res:
        print(("OK     " if ok else "ECHEC  ") + nom + (f" ({detail})" if detail and not ok else ""))
        echec |= not ok
    for k, m in sorted(avis, reverse=True):
        print(f"AVIS   même moule de phrase dans {k} paragraphes : « {m[:90]} »")
    print(f"CONTROLES v{VERSION} : {'ECHEC' if echec else 'TOUS OK'}" + (f" ({len(avis)} avis de répétition)" if avis else ""))
    return 1 if echec else 0


if __name__ == "__main__":
    sys.exit(main())
