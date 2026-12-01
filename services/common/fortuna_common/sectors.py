"""Correspondance code SIC (SEC) -> secteur lisible (inspiré GICS)."""

# (début, fin inclus, secteur, industrie)
_SIC_RANGES: list[tuple[int, int, str]] = [
    (100, 999, "Biens de consommation de base"),
    (1000, 1499, "Matériaux"),
    (1311, 1389, "Énergie"),
    (1500, 1799, "Industrie"),
    (2000, 2199, "Biens de consommation de base"),
    (2200, 2399, "Consommation discrétionnaire"),
    (2400, 2699, "Matériaux"),
    (2700, 2799, "Communication"),
    (2800, 2829, "Matériaux"),
    (2830, 2836, "Santé"),
    (2837, 2899, "Matériaux"),
    (2900, 2999, "Énergie"),
    (3000, 3299, "Matériaux"),
    (3300, 3499, "Matériaux"),
    (3500, 3569, "Industrie"),
    (3570, 3579, "Technologie"),
    (3580, 3599, "Industrie"),
    (3600, 3669, "Technologie"),
    (3670, 3679, "Technologie"),
    (3680, 3699, "Technologie"),
    (3700, 3719, "Consommation discrétionnaire"),
    (3720, 3799, "Industrie"),
    (3800, 3829, "Technologie"),
    (3830, 3851, "Santé"),
    (3852, 3999, "Consommation discrétionnaire"),
    (4000, 4799, "Industrie"),
    (4800, 4899, "Communication"),
    (4900, 4999, "Services publics"),
    (5000, 5199, "Industrie"),
    (5200, 5999, "Consommation discrétionnaire"),
    (5400, 5499, "Biens de consommation de base"),
    (5912, 5912, "Biens de consommation de base"),
    (6000, 6499, "Finance"),
    (6500, 6553, "Immobilier"),
    (6700, 6799, "Finance"),
    (6798, 6798, "Immobilier"),
    (7000, 7299, "Consommation discrétionnaire"),
    (7370, 7379, "Technologie"),
    (7300, 7369, "Industrie"),
    (7380, 7799, "Industrie"),
    (7800, 7999, "Communication"),
    (8000, 8099, "Santé"),
    (8700, 8799, "Industrie"),
]


def sector_from_sic(sic: int | None) -> str | None:
    """Renvoie le secteur de la plage la plus étroite contenant le code SIC."""
    if not sic:
        return None
    best: tuple[int, str] | None = None
    for lo, hi, sector in _SIC_RANGES:
        if lo <= sic <= hi and (best is None or hi - lo < best[0]):
            best = (hi - lo, sector)
    return best[1] if best else "Autre"
