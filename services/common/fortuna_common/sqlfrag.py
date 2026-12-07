"""Fragments SQL partagés (api, market) : conversion en USD au taux du jour de l'opération, cours de clôture du jour,
montant estimé d'une opération. À insérer dans une requête où `t` désigne une ligne de `transactions`."""


def fx(cur: str) -> str:
    return f"""(CASE WHEN {cur} = 'USD' THEN 1 ELSE (SELECT f.rate_usd FROM fx_rates f WHERE f.currency = {cur}
               AND f.date <= t.tx_date ORDER BY f.date DESC LIMIT 1) END)"""


# cours de clôture du titre au jour de l'opération (ou le dernier connu avant), devise de cotation
# (à défaut, titre coté après l'opération : premier cours connu)
CLOSE_AT = """COALESCE((SELECT pr.close FROM prices pr WHERE pr.security_id = t.security_id AND pr.date <= t.tx_date
                        ORDER BY pr.date DESC LIMIT 1),
                       (SELECT pr.close FROM prices pr WHERE pr.security_id = t.security_id AND pr.date > t.tx_date
                        ORDER BY pr.date LIMIT 1))"""
SEC_CUR = "(SELECT sc.currency FROM securities sc WHERE sc.id = t.security_id)"
# montant estimé quand la déclaration ne donne ni montant ni prix (exercice, don, attribution, vente sans prix
# déclaré…) : quantité x cours de clôture du jour, comme pour les volumes calculés par market
EST_AMOUNT = f"""(CASE WHEN t.amount IS NULL AND t.price IS NULL AND t.shares IS NOT NULL
                 THEN t.shares * {CLOSE_AT} END)"""

# montant d'une opération en USD : montant déclaré (milieu de fourchette), sinon quantité x prix déclaré,
# sinon quantité x cours de clôture du jour
TX_USD = f"""COALESCE(COALESCE(t.amount, t.shares * t.price) * {fx('t.currency')},
                      t.shares * {CLOSE_AT} * {fx(SEC_CUR)})"""
