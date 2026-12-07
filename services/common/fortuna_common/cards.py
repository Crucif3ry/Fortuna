"""Cartes visuelles PNG (1200 x 630) prêtes à poster : alertes Discord / Telegram en marque blanche, récap hebdomadaire.

Rendu Pillow, sans navigateur ni service externe. Polices Inter et Fraunces (SIL OFL, dossier `fonts/`) : la police par
défaut de Pillow ne couvre que l'ASCII. Les flèches d'achat / vente sont dessinées (triangles), jamais un glyphe, et le
sens est aussi écrit en toutes lettres (pas la couleur seule).
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

FONTS = Path(__file__).with_name("fonts")
W, H = 1200, 630
NAVY, NAVY_2, INK = (11, 22, 40), (21, 36, 61), (232, 236, 244)
MUTED, GOLD = (150, 162, 184), (222, 182, 92)
POS, NEG = (52, 199, 125), (240, 96, 96)


@dataclass
class CardRow:
    kind: str                 # BUY | SELL (autres : neutre)
    label: str                # « Achat · NVDA »
    amount: str = ""          # montant déjà formaté
    date: str = ""            # date déjà formatée
    note: str = ""            # mention courte (« Convergence 9 », « Commission »…)


@lru_cache(maxsize=32)
def font(family: str, size: int, weight: int = 400):
    from PIL import ImageFont

    f = ImageFont.truetype(str(FONTS / f"{family}-latin-wght.woff2"), size)
    try:
        f.set_variation_by_axes([weight])
    except OSError:  # FreeType sans variations : graisse par défaut
        pass
    return f


def compact(v: float | None, currency: str = "USD", lang: str = "fr") -> str:
    """1 250 000 → « 1,3 M USD » (fr) / « 1.3M USD » (en)."""
    if v is None:
        return ""
    a = abs(v)
    for div, fr, en in ((1e9, " Md", "B"), (1e6, " M", "M"), (1e3, " k", "k")):
        if a >= div:
            x = math.copysign(math.floor(abs(v) / div * 10 + 0.5) / 10, v)  # arrondi commercial (1,25 → 1,3)
            n = f"{x:.1f}".rstrip("0").rstrip(".")
            return (n.replace(".", ",") + fr if lang == "fr" else n + en) + f" {currency}"
    return f"{v:,.0f}".replace(",", " " if lang == "fr" else ",") + f" {currency}"


def _fit(draw, text: str, f, max_w: int) -> str:
    if draw.textlength(text, font=f) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=f) > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


def _triangle(draw, x: int, y: int, size: int, up: bool, color) -> None:
    if up:
        pts = [(x, y + size), (x + size, y + size), (x + size / 2, y)]
    else:
        pts = [(x, y), (x + size, y), (x + size / 2, y + size)]
    draw.polygon(pts, fill=color)


def render_card(*, title: str, subtitle: str | None, rows: list[CardRow], kicker: str, brand: str | None = None,
                footer: str = "", disclaimer: str = "") -> bytes:
    """Carte PNG. `brand` = nom de marque blanche (sinon le mot-symbole « fortuna. »)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 8], fill=GOLD)
    d.rectangle([0, H - 120, W, H], fill=NAVY_2)
    pad = 64

    # marque (blanche ou fortuna.)
    if brand:
        d.text((pad, 44), _fit(d, brand, font("Inter", 34, 700), 620), font=font("Inter", 34, 700), fill=INK)
    else:
        f = font("Fraunces", 44, 600)
        d.text((pad, 36), "fortuna", font=f, fill=INK)
        d.text((pad + d.textlength("fortuna", font=f), 36), ".", font=f, fill=GOLD)
    k = font("Inter", 22, 700)
    kick = kicker.upper()
    d.text((W - pad - d.textlength(kick, font=k), 52), kick, font=k, fill=GOLD)

    dense = len(rows) > 4  # récap (5 lignes) : métadonnées sur la ligne, interligne réduit
    d.text((pad, 108 if dense else 118), _fit(d, title, font("Inter", 54, 700), W - 2 * pad),
           font=font("Inter", 54, 700), fill=INK)
    y = 176 if dense else 190
    if subtitle:
        d.text((pad, y), _fit(d, subtitle, font("Inter", 26), W - 2 * pad), font=font("Inter", 26), fill=MUTED)
        y += 48
    y += 4 if dense else 14

    fl, fa, fs = font("Inter", 32 if not dense else 28, 600), font("Inter", 32 if not dense else 28, 700), font("Inter", 22, 500)
    row_h = 56 if dense else 74
    for r in rows[:5 if dense else 4]:
        color = POS if r.kind == "BUY" else NEG if r.kind == "SELL" else MUTED
        tri = 22 if not dense else 18
        if r.kind in ("BUY", "SELL"):
            _triangle(d, pad, y + 9, tri, r.kind == "BUY", color)
        else:
            d.ellipse([pad + 4, y + 13, pad + 18, y + 27], fill=color)
        right = W - pad
        amount_w = d.textlength(r.amount, font=fa) if r.amount else 0
        if r.amount:
            d.text((right - amount_w, y), r.amount, font=fa, fill=INK)
        label_max = right - amount_w - (pad + 40) - 30
        meta = " · ".join(x for x in (r.date, r.note) if x)
        if dense:
            label = _fit(d, r.label, fl, label_max * 0.72 if meta else label_max)
            d.text((pad + 40, y), label, font=fl, fill=INK)
            if meta:
                x = pad + 40 + d.textlength(label, font=fl) + 16
                d.text((x, y + 6), _fit(d, meta, fs, right - amount_w - 30 - x), font=fs, fill=MUTED)
        else:
            d.text((pad + 40, y), _fit(d, r.label, fl, label_max), font=fl, fill=INK)
            if meta:
                d.text((pad + 40, y + 38), _fit(d, meta, fs, label_max), font=fs, fill=MUTED)
        y += row_h
        d.line([(pad + 40, y - (8 if dense else 10)), (W - pad, y - (8 if dense else 10))], fill=NAVY_2, width=2)

    fo = font("Inter", 22, 500)
    if footer:
        d.text((pad, H - 92), _fit(d, footer, fo, W - 2 * pad), font=fo, fill=INK)
    if disclaimer:
        d.text((pad, H - 56), _fit(d, disclaimer, font("Inter", 19), W - 2 * pad), font=font("Inter", 19), fill=MUTED)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
