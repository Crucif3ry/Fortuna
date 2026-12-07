"""Alertes temps réel (Pro) : toutes les ALERTS_EVERY_MINUTES, envoie les nouvelles opérations déclarées des
personnalités suivies (insérées depuis le dernier passage) sur les canaux choisis."""
from __future__ import annotations

import logging
import os

from sqlalchemy import text

from fortuna_common import notify, outbox
from fortuna_common.db import fetch_all, transaction

log = logging.getLogger("market.alerts")
APP_URL = os.environ.get("PUBLIC_URL", "http://localhost:8080")


SOURCE_LABEL = {"us_house": "STOCK Act (House Clerk)", "us_senate": "STOCK Act (Senate eFD)", "us_oge": "OGE 278-T",
                "sec_form4": "SEC Form 4", "sec_13f": "SEC 13F", "fr_amf": "AMF", "de_bafin": "BaFin",
                "es_cnmv": "CNMV", "fr_hatvp": "HATVP", "uk_parliament": "UK Parliament"}


def format_message(person: str, slug: str, txs: list[dict], brand: str | None = None) -> str:
    """Texte de l'alerte ; marque blanche (`brand`) : nom de l'abonné en tête, sans lien vers Fortuna."""
    lines = [f"{brand or 'Fortuna'} — {person} : {len(txs)} nouvelle(s) opération(s) déclarée(s)"]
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
    if not brand:
        lines.append(f"{APP_URL}/personne/{slug}")
    return "\n".join(lines)


def alert_card(person: str, subtitle: str | None, txs: list[dict], brand: str | None = None) -> bytes:
    """Carte PNG de l'alerte (Business : Discord / Telegram en marque blanche)."""
    from fortuna_common.cards import CardRow, compact, render_card

    rows = []
    for t in txs[:4]:
        what = t["ticker"] or (t["asset_description"] or "?")[:40]
        name = t.get("security_name")
        amount = t["amount"] or t["amount_max"]
        notes = [f"Convergence {t['convergence']:.0f}" if t.get("convergence") else "",
                 "Commission" if t.get("committee") else ""]
        rows.append(CardRow(t["tx_type"], f"{'Achat' if t['tx_type'] == 'BUY' else 'Vente'} · {what}"
                                          + (f" · {name}" if name and name != what else ""),
                            compact(amount, t["currency"] or "USD") if amount else "",
                            f"{t['tx_date']:%d/%m/%Y}", " · ".join(n for n in notes if n)))
    first = txs[0]
    src = SOURCE_LABEL.get(first.get("source"), first.get("source") or "")
    filed = f" · publiée le {first['filed_date']:%d/%m/%Y}" if first.get("filed_date") else ""
    more = f" · et {len(txs) - 4} autre(s)" if len(txs) > 4 else ""
    return render_card(title=person, subtitle=subtitle, rows=rows, kicker="Nouvelle déclaration", brand=brand,
                       footer=f"Source officielle : {src}{filed}{more}",
                       disclaimer="Montants déclarés, parfois par fourchette : estimations. Pas un conseil en investissement.")


def _deliver(alert_id: int, channel: str, fn, n: int, *, user_id: int, recipient: str, body: str,
             subject: str | None = None, image: bytes | None = None) -> None:
    status, detail = outbox.deliver(channel, fn, recipient=recipient, body=body, user_id=user_id, subject=subject,
                                    image=image)
    with transaction() as c:
        c.execute(text("""INSERT INTO alert_deliveries (alert_id, channel, status, detail, n_transactions)
                          VALUES (:a, :c, :s, :d, :n)"""), {"a": alert_id, "c": channel, "s": status, "d": detail, "n": n})


# opération sur un titre d'un secteur régulé par une commission de l'élu (market/committees.py)
COMMITTEE_FILTER = """AND EXISTS (SELECT 1 FROM person_committees pc JOIN committees c ON c.id = pc.committee_id
                                  WHERE pc.person_id = t.person_id AND s.sector = ANY(c.sectors))"""


def dispatch() -> int:
    with transaction() as c:
        alerts = fetch_all(c, """
            SELECT a.id, a.person_id, a.by_email, a.discord_webhook, a.sms_number, a.by_telegram, a.only_buys,
                   a.only_open_market, a.min_convergence, a.only_committee, a.last_checked_at,
                   u.id AS user_id, u.email, u.plan, b.brand_name, b.telegram_bot_token, b.telegram_chat_id,
                   p.full_name, p.slug, p.role, p.organization, now() AS checked
            FROM user_alerts a JOIN users u ON u.id = a.user_id JOIN persons p ON p.id = a.person_id
            LEFT JOIN user_branding b ON b.user_id = u.id
            WHERE u.plan IN ('pro', 'business')""")
    sent = 0
    for a in alerts:
        with transaction() as c:
            txs = fetch_all(c, f"""
                SELECT t.tx_date, t.filed_date, t.source, t.tx_type, t.amount::float, t.amount_max::float, t.currency,
                       t.asset_description, s.ticker, s.name AS security_name, cs.score::float AS convergence,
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
        business = a["plan"] == "business"
        brand = (a["brand_name"] or None) if business else None
        msg = format_message(a["full_name"], a["slug"], txs, brand)
        n, uid = len(txs), a["user_id"]
        subtitle = " · ".join(x for x in (a["role"], a["organization"]) if x) or None
        card = None
        if business and (a["discord_webhook"] or a["by_telegram"]):
            try:
                card = alert_card(a["full_name"], subtitle, txs, brand)
            except Exception:  # noqa: BLE001 — sans carte, le texte part quand même
                log.exception("Carte PNG de l'alerte %s", a["id"])
        subject = f"{brand or 'Fortuna'} — {a['full_name']}"
        if a["by_email"]:
            _deliver(a["id"], "email", lambda: notify.send_email(a["email"], subject, msg), n,
                     user_id=uid, recipient=a["email"], body=msg, subject=subject)
        if a["discord_webhook"]:
            _deliver(a["id"], "discord", lambda: notify.send_discord(a["discord_webhook"], msg, username=brand, image=card),
                     n, user_id=uid, recipient="Discord", body=msg, image=card)
        if a["sms_number"]:
            _deliver(a["id"], "sms", lambda: notify.send_sms(a["sms_number"], msg), n,
                     user_id=uid, recipient=a["sms_number"], body=msg)
        if a["by_telegram"] and business and a["telegram_bot_token"] and a["telegram_chat_id"]:
            _deliver(a["id"], "telegram",
                     lambda: notify.send_telegram(a["telegram_bot_token"], a["telegram_chat_id"], msg, image=card), n,
                     user_id=uid, recipient=f"Telegram {a['telegram_chat_id']}", body=msg, image=card)
        sent += 1
    if sent:
        log.info("Alertes envoyées : %d", sent)
    outbox.prune()
    return sent
