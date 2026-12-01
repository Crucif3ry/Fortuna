import re
import unicodedata


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def normalize_name(s: str) -> str:
    """'  Nancy  PELOSI ' -> 'nancy pelosi' (sans accents ni ponctuation)."""
    s = strip_accents(s).lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def slugify(s: str) -> str:
    return normalize_name(s).replace(" ", "-")


def title_name(s: str) -> str:
    """'PELOSI' -> 'Pelosi', "o'rourke" -> "O'Rourke", 'jean-luc' -> 'Jean-Luc'."""
    s = re.sub(r"\s+", " ", s.strip())
    return re.sub(r"[A-Za-zÀ-ÿ]+", lambda m: m.group(0).capitalize(), s.lower())
