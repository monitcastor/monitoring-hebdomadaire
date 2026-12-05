"""Écriture des nombres dans les phrases arabes du rapport (règles de la série).

- Chiffres 0-9 uniquement ; séparateur de milliers « . » (1.694.759), virgule décimale « , » (0,47).
- Accord du nom selon les deux derniers chiffres du nombre :
    1            -> singulier            (منشور واحد : on écrit « 1 منشور »)
    2            -> duel                 (منشوران -> on écrit « 2 منشوران » évité : « منشوران »)
    3 à 10       -> pluriel              (5 منشورات)
    11 à 99      -> singulier accusatif  (23 منشورا)
    00, 01, 02 après une centaine (100, 101, 102, 1.000…) -> singulier (204 -> 04 -> pluriel ; 200 -> singulier)
"""
from __future__ import annotations

# forme : (singulier, duel, pluriel, singulier accusatif)
NOMS = {
    "منشور": ("منشور", "منشوران", "منشورات", "منشورا"),
    "متابع": ("متابع", "متابعان", "متابعين", "متابعا"),
    "تفاعل": ("تفاعل", "تفاعلان", "تفاعلات", "تفاعلا"),
    "تغطية": ("تغطية", "تغطيتان", "تغطيات", "تغطية"),
    "صفحة": ("صفحة", "صفحتان", "صفحات", "صفحة"),
    "موقع": ("موقع", "موقعان", "مواقع", "موقعا"),
    "قطاع": ("قطاع", "قطاعان", "قطاعات", "قطاعا"),
    "يوم": ("يوم", "يومان", "أيام", "يوما"),
    "ساعة": ("ساعة", "ساعتان", "ساعات", "ساعة"),
    "اختبار": ("اختبار", "اختباران", "اختبارات", "اختبارا"),
}


def milliers(n: int) -> str:
    s = f"{abs(int(n)):,}".replace(",", ".")
    return ("-" if n < 0 else "") + s


def decimal(x: float, chiffres: int = 2) -> str:
    return f"{x:.{chiffres}f}".replace(".", ",")


def pourcent(x: float, chiffres: int = 2, signe: bool = False) -> str:
    """Pourcentage à la manière du rapport 1 : « %0,47+ » (signe après, symbole avant)."""
    s = "%" + decimal(abs(x), chiffres)
    if signe:
        s += "+" if x > 0 else ("-" if x < 0 else "")
    return s


def forme(n: int, nom: str) -> str:
    sing, duel, plur, acc = NOMS[nom]
    n = abs(int(n))
    d2 = n % 100
    if n >= 100 and d2 in (0, 1, 2):
        return sing
    if d2 == 1 or n == 0:
        return sing
    if d2 == 2:
        return duel
    if 3 <= d2 <= 10:
        return plur
    return acc


def nombre_nom(n: int, nom: str) -> str:
    """« 23 منشورا », « 1.694.759 متابعا », « 2 منشوران » -> pour 2 on écrit le duel seul."""
    f = forme(n, nom)
    if abs(int(n)) % 100 == 2 and abs(int(n)) < 100:
        return f
    return f"{milliers(n)} {f}"


def controle_chiffres(texte: str) -> list[str]:
    """Signale tout chiffre interdit (٠-٩ arabes, ۰-۹ persans)."""
    return [c for c in texte if "٠" <= c <= "٩" or "۰" <= c <= "۹"]
