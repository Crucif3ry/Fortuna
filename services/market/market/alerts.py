"""Alertes temps réel (Pro) : toutes les ALERTS_EVERY_MINUTES, envoie les nouvelles opérations déclarées des
personnalités suivies (insérées depuis le dernier passage) sur les canaux choisis."""
from __future__ import annotations

import logging
import os

from sqlalchemy import text

from fortuna_common import notify
from fortuna_common.db import fetch_all, transaction

log = logging.getLogger("market.alerts")
APP_URL = os.environ.get("PUBLIC_URL", "http://localhost:8080")


def format_message(person: str, slug: str, txs: list[dict]) -> str:
    lines = [f"Fortuna — {person} : {len(txs)} nouvelle(s) opération(s) déclarée(s)"]
    for t in txs[:10]:
        what = t["ticker"] or (t["asset_description"] or "?")[:40]
        sign = "▲ Achat" if t["tx_type"] == "BUY" else "▼ Vente"
        amount = t["amount"] or t["amount_max"]
        amt = f" — {amount:,.0f} {t['currency']}".replace(",", " ") if amount else ""
        conv = f" — convergence {t['convergence']:.0f}" if t.get("convergence") else ""
        com = f" — secteur de sa commission « {t['committee']} »" if t.get("committee") else ""
        lines.append(f"{sign} {what} le {t['tx_date']:%d/%m/%Y}{amt}{conv}{com}")
    if len(txs) > 10:
        lines.append(f"… et {len(txs) - 10} autre(s)")
    lines.append(f"{APP_URL}/personne/{slug}")
    return "\n".join(lines)


def _deliver(alert_id: int, channel: str, fn, n: int) -> None:
    try:
        fn()
        status, detail = "sent", None
    except notify.NotConfigured as e:
        status, detail = "not_configured", str(e)
    except Exception as e:  # noqa: BLE001 — un canal en échec ne bloque pas les autres
        status, detail = "failed", str(e)[:300]
        log.warning("Alerte %s via %s : %s", alert_id, channel, detail)
    with transaction() as c:
        c.execute(text("""INSERT INTO alert_deliveries (alert_id, channel, status, detail, n_transactions)
                          VALUES (:a, :c, :s, :d, :n)"""), {"a": alert_id, "c": channel, "s": status, "d": detail, "n": n})


# opération sur un titre d'un secteur régulé par une commission de l'élu (market/committees.py)
COMMITTEE_FILTER = """AND EXISTS (SELECT 1 FROM person_committees pc JOIN committees c ON c.id = pc.committee_id
                                  WHERE pc.person_id = t.person_id AND s.sector = ANY(c.sectors))"""


def dispatch() -> int:
    with transaction() as c:
        alerts = fetch_all(c, """
            SELECT a.id, a.person_id, a.by_email, a.discord_webhook, a.sms_number, a.only_buys, a.only_open_market, a.min_convergence, a.only_committee, a.last_checked_at,
                   u.email, p.full_name, p.slug, now() AS checked
            FROM user_alerts a JOIN users u ON u.id = a.user_id JOIN persons p ON p.id = a.person_id
            WHERE u.plan IN ('pro', 'business')""")
    sent = 0
    for a in alerts:
        with transaction() as c:
            txs = fetch_all(c, f"""
                SELECT t.tx_date, t.tx_type, t.amount::float, t.amount_max::float, t.currency, t.asset_description,
                       s.ticker, cs.score::float AS convergence,
                       (SELECT COALESCE(c.label_fr, c.name) FROM person_committees pc JOIN committees c ON c.id = pc.committee_id
                        WHERE pc.person_id = t.person_id AND s.sector = ANY(c.sectors)
                        ORDER BY pc.rank NULLS LAST LIMIT 1) AS committee
                FROM transactions t LEFT JOIN securities s ON s.id = t.security_id
                LEFT JOIN convergence_scores cs ON cs.security_id = t.security_id
                WHERE t.person_id = :p AND t.created_at > :since AND t.created_at <= :now
                  AND t.tx_type {"= 'BUY'" if a["only_buys"] else "IN ('BUY', 'SELL')"}
                  {"AND t.open_market" if a["only_open_market"] else ""}
                  {COMMITTEE_FILTER if a["only_committee"] else ""}
                  AND (:minc = 0 OR COALESCE(cs.score, 0) >= :minc)
                ORDER BY t.tx_date DESC""", p=a["person_id"], since=a["last_checked_at"], now=a["checked"],
                minc=a["min_convergence"])
            c.execute(text("UPDATE user_alerts SET last_checked_at = :now WHERE id = :id"), {"now": a["checked"], "id": a["id"]})
        if not txs:
            continue
        msg = format_message(a["full_name"], a["slug"], txs)
        n = len(txs)
        if a["by_email"]:
            _deliver(a["id"], "email", lambda: notify.send_email(a["email"], f"Fortuna — {a['full_name']}", msg), n)
        if a["discord_webhook"]:
            _deliver(a["id"], "discord", lambda: notify.send_discord(a["discord_webhook"], msg), n)
        if a["sms_number"]:
            _deliver(a["id"], "sms", lambda: notify.send_sms(a["sms_number"], msg), n)
        sent += 1
    if sent:
        log.info("Alertes envoyées : %d", sent)
    return sent
