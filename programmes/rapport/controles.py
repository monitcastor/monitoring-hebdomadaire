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

VERSION = "1.3.0"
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
    ctl("aucun « بلغ / يبلغ / ما عدده / مقابل » dans le document",
        not re.search(r"(?<![\u0600-\u06FF])(?:بلغ|يبلغ|بلغت|تبلغ|ما عدده|مقابل)(?![\u0600-\u06FF])", texte))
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
