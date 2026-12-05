# monitoring-hebdomadaire

Collectes automatiques alimentant le rapport hebdomadaire « المرصد ».

| Collecte | Programme | Fréquence (UTC) | Sortie |
|---|---|---|---|
| Rimnow (arabe et français) | `collecte/collecte_rimnow.py` | minutes 7 et 37 | `data/lots/AAAA-MM-JJ/HHMMSS.jsonl` |
| 30 sites institutionnels | `collecte/collecte_sites.py` | minute 23 | `data/sites/mesures/…` et `data/sites/publications/…` |

Médias publics exclus : AMI, TVM, Radio Mauritanie.
Les données Facebook, les rapports et les documents internes ne sont jamais déposés ici.
