#!/usr/bin/env python3
"""Crée la base figée des variations cumulées des fiches (« التغير التراكمي منذ 12/04 »).

Usage : python3 creer_base.py semaine_04-12.json semaine_11-12.json sortie.json

Décision du 25/12/2026 : base unique, la semaine du 04/12 au 10/12/2026, première semaine de la collecte
actuelle, recalculée avec les programmes en vigueur (calcul_rapport, sans --figer) plutôt que reprise du
rapport 0002, dont les publications des sites comptaient des erreurs corrigées depuis (calcul_sites 1.5.0).
  - semaine_04-12.json : calcul_rapport --semaine 2026-12-04 --numero 2 (valeurs de la semaine) ;
  - semaine_11-12.json : calcul_rapport --semaine 2026-12-11 --numero 3 (interactions définitives de la
    semaine du 04/12, ligne « الأسبوع السابق، نهائي »).
Le fichier produit se range dans Donnees/reference_base_2026-12-04.json ; il n'est plus recalculé ensuite."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calcul_rapport  # noqa: E402

VERSION = "1.0.0"


def main(s1: str, s2: str, sortie: str) -> int:
    a = json.loads(Path(s1).read_text(encoding="utf-8"))
    b = json.loads(Path(s2).read_text(encoding="utf-8"))
    if a["semaine"]["debut"] != "2026-12-04" or b["semaine"]["debut"] != "2026-12-11":
        raise SystemExit("semaines inattendues")
    st = {}
    for n in range(1, 33):
        v = calcul_rapport._valeurs(a, n)
        f = calcul_rapport._valeurs(b, n)
        v["interactions_finales"] = f["interactions_finales"]
        v["taux_final"] = f["taux_final"]
        st[str(n)] = v
    out = {"source": f"creer_base v{VERSION} ; {a['programme']} (semaine du 04/12, recalculée le {a['calcule_le']}) "
                     f"et {b['programme']} (interactions définitives de la semaine du 04/12)",
           "semaine": "2026-12-04", "structures": st}
    Path(sortie).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"BASE v{VERSION} : {sortie}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
