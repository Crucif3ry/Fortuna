"""« Le Récap des Insiders » : newsletter hebdomadaire construite uniquement à partir des données (aucun texte généré).

Semaine couverte = lundi → dimanche précédents, selon la date de **publication** des déclarations (ce que le public a
pu apprendre cette semaine-là). Contenu : top 5 des plus gros achats au marché libre (personne + titre, montants
cumulés), chiffres de la semaine, titres au plus fort score de convergence. Un numéro par semaine (`digest_issues`),
envoyé une fois à chaque abonné confirmé (`digest_subscribers.last_sent_week`), lien de désinscription en un clic.
"""
from __future__ import annotations

import html
import json
import logging
import os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text

from fortuna_common import notify, outbox
from fortuna_common.db import fetch_all, fetch_one, transaction
from fortuna_common.sqlfrag import TX_USD

log = logging.getLogger("market.digest")
APP_URL = os.environ.get("PUBLIC_URL", "http://localhost:8080").rstrip("/")
TZ = ZoneInfo(os.environ.get("DIGEST_TZ", "Europe/Paris"))
SEND_HOUR = int(os.environ.get("DIGEST_HOUR", "7"))       # lundi 7 h (heure de Paris)
SEND_WINDOW_HOURS = 48                                      # passé ce délai, le numéro n'est plus envoyé
PUBLISHED = "COALESCE(t.filed_date, t.tx_date)"


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def covered_week(now: datetime) -> date:
    """Lundi de la dernière semaine complète (lundi → dimanche) avant `now`."""
    return week_start(now.astimezone(TZ).date()) - timedelta(days=7)


def collect(conn, week: date) -> dict:
    end = week + timedelta(days=7)
    p = {"a": week, "b": end}
    top = fetch_all(conn, f"""
        SELECT p.full_name, p.slug, p.category, p.country, p.role, p.organization, s.ticker, s.market_symbol,
               s.name AS security_name, s.isin, s.sector, count(*)::int AS n, sum({TX_USD})::float AS usd,
               max(t.tx_date) AS last_tx, max(t.source) AS source, max(cs.score)::float AS convergence
        FROM transactions t JOIN persons p ON p.id = t.person_id JOIN securities s ON s.id = t.security_id
        LEFT JOIN convergence_scores cs ON cs.security_id = t.security_id
        WHERE t.tx_type = 'BUY' AND t.open_market AND {PUBLISHED} >= :a AND {PUBLISHED} < :b
        GROUP BY p.id, s.id HAVING sum({TX_USD}) > 0
        ORDER BY usd DESC LIMIT 5""", **p)
    stats = fetch_one(conn, f"""
        SELECT count(*)::int AS n_filings,
               count(DISTINCT t.person_id) FILTER (WHERE t.tx_type = 'BUY' AND t.open_market)::int AS n_buyers,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'BUY' AND t.open_market), 0)::float AS buy_usd,
               COALESCE(sum({TX_USD}) FILTER (WHERE t.tx_type = 'SELL' AND t.open_market), 0)::float AS sell_usd
        FROM transactions t WHERE {PUBLISHED} >= :a AND {PUBLISHED} < :b""", **p)
    sector = fetch_one(conn, f"""
        SELECT s.sector, sum({TX_USD})::float AS usd FROM transactions t JOIN securities s ON s.id = t.security_id
        WHERE t.tx_type = 'BUY' AND t.open_market AND s.sector IS NOT NULL AND {PUBLISHED} >= :a AND {PUBLISHED} < :b
        GROUP BY 1 ORDER BY 2 DESC NULLS LAST LIMIT 1""", **p)
    conv = fetch_all(conn, """
        SELECT s.ticker, s.market_symbol, s.name, cs.score::float AS score
        FROM convergence_scores cs JOIN securities s ON s.id = cs.security_id
        WHERE cs.score >= 5 ORDER BY cs.score DESC, s.name LIMIT 3""")
    for r in top:
        r["last_tx"] = r["last_tx"].isoformat() if r["last_tx"] else None
    return {"week": week.isoformat(), "end": (end - timedelta(days=1)).isoformat(), "top": top, "stats": stats,
            "top_sector": sector, "convergence": conv}


# --------------------------------------------------------------------------------------------- gabarits
T = {
    "fr": {"title": "Le Récap des Insiders", "week": "Semaine du {a} au {b}", "top": "Les 5 plus gros achats de la semaine",
           "none": "Aucun achat au marché libre publié cette semaine.", "filings": "déclarations publiées",
           "buyers": "acheteurs", "bought": "achetés", "sold": "vendus", "sector": "Secteur le plus acheté",
           "conv": "Convergence (élus + dirigeants)", "see": "Voir la fiche", "unsub": "Se désinscrire",
           "why": "Vous recevez ce récap car vous vous y êtes inscrit sur Fortuna.",
           "disclaimer": "Données issues des déclarations officielles (STOCK Act, SEC, AMF, BaFin, CNMV…). Montants parfois "
                         "déclarés par fourchette : estimations. Ceci n'est pas un conseil en investissement.",
           "kicker": "Hebdo", "subject": "Le Récap des Insiders — semaine du {a}"},
    "en": {"title": "The Insiders Recap", "week": "Week of {a} to {b}", "top": "This week's 5 largest buys",
           "none": "No open-market buy filed this week.", "filings": "filings published",
           "buyers": "buyers", "bought": "bought", "sold": "sold", "sector": "Most bought sector",
           "conv": "Convergence (politicians + insiders)", "see": "See profile", "unsub": "Unsubscribe",
           "why": "You get this recap because you signed up on Fortuna.",
           "disclaimer": "Data from official filings (STOCK Act, SEC, AMF, BaFin, CNMV…). Some amounts are filed as "
                         "ranges: estimates. This is not investment advice.",
           "kicker": "Weekly", "subject": "The Insiders Recap — week of {a}"},
}
MONTHS = {"fr": ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."],
          "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]}


def _d(iso: str, lang: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {MONTHS[lang][d.month - 1]}" if lang == "fr" else f"{MONTHS[lang][d.month - 1]} {d.day}"


def _usd(v: float | None, lang: str) -> str:
    from fortuna_common.cards import compact

    return compact(v or 0, "USD", lang)


def render(data: dict, lang: str = "fr", unsubscribe_url: str | None = None) -> tuple[str, str, str]:
    """(objet, texte, HTML) du numéro ; HTML simple (tableaux, styles en ligne) lisible par les clients de messagerie."""
    lang = lang if lang in T else "fr"
    t, e = T[lang], html.escape
    week = t["week"].format(a=_d(data["week"], lang), b=_d(data["end"], lang))
    subject = t["subject"].format(a=_d(data["week"], lang))
    st = data["stats"] or {}
    figures = (f"{st.get('n_filings', 0)} {t['filings']} · {st.get('n_buyers', 0)} {t['buyers']} · "
               f"{_usd(st.get('buy_usd'), lang)} {t['bought']} · {_usd(st.get('sell_usd'), lang)} {t['sold']}")
    lines = [t["title"], week, "", figures, "", t["top"]]
    rows_html = []
    for i, r in enumerate(data["top"], 1):
        who = r["full_name"] + (f" ({r['organization']})" if r.get("organization") else "")
        sym = r["ticker"] or r["market_symbol"] or ""
        conv = f" · convergence {r['convergence']:.0f}" if r.get("convergence") else ""
        lines.append(f"{i}. {sym} {r['security_name'] or ''} — {who} — {_usd(r['usd'], lang)}{conv}")
        lines.append(f"   {APP_URL}/personne/{r['slug']}")
        conv_html = f'<span style="color:#9a7a2e;font-size:13px">{e(conv)}</span>' if conv else ""
        rows_html.append(
            f'<tr><td style="padding:10px 0;border-bottom:1px solid #e5e8ef;color:#0b1628;font-size:15px">'
            f'<b style="color:#1a8f55">▲ {e(sym)}</b> {e(r["security_name"] or "")}<br>'
            f'<a href="{APP_URL}/personne/{e(r["slug"])}" style="color:#4a5568;text-decoration:none;font-size:13px">{e(who)}</a>'
            f'{conv_html}</td>'
            f'<td style="padding:10px 0;border-bottom:1px solid #e5e8ef;text-align:right;font-weight:700;color:#0b1628;'
            f'white-space:nowrap">{e(_usd(r["usd"], lang))}</td></tr>')
    if not data["top"]:
        lines.append(t["none"])
    extra_html = ""
    if data.get("top_sector"):
        lines += ["", f"{t['sector']} : {data['top_sector']['sector']}"]
        extra_html += f'<p style="margin:16px 0 0;color:#4a5568">{e(t["sector"])} : <b>{e(data["top_sector"]["sector"])}</b></p>'
    if data.get("convergence"):
        conv_txt = ", ".join(f"{c['ticker'] or c['name']} ({c['score']:.0f})" for c in data["convergence"])
        lines += [f"{t['conv']} : {conv_txt}"]
        extra_html += f'<p style="margin:8px 0 0;color:#4a5568">{e(t["conv"])} : <b>{e(conv_txt)}</b></p>'
    lines += ["", t["disclaimer"], t["why"]]
    if unsubscribe_url:
        lines.append(f"{t['unsub']} : {unsubscribe_url}")
    body_html = f"""<!doctype html><html lang="{lang}"><body style="margin:0;background:#f3f4f7;font-family:-apple-system,Segoe UI,Inter,Arial,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="600" cellspacing="0" cellpadding="0" style="max-width:600px;background:#ffffff;border-radius:14px;overflow:hidden">
<tr><td style="background:#0b1628;padding:22px 28px;border-top:6px solid #deb65c">
<div style="font-family:Georgia,serif;font-size:26px;color:#e8ecf4">fortuna<span style="color:#deb65c">.</span></div>
<div style="color:#e8ecf4;font-size:22px;font-weight:700;margin-top:10px">{e(t['title'])}</div>
<div style="color:#96a2b8;font-size:14px;margin-top:4px">{e(week)}</div></td></tr>
<tr><td style="padding:22px 28px">
<p style="margin:0 0 14px;color:#4a5568;font-size:14px">{e(figures)}</p>
<h2 style="font-size:16px;margin:0 0 4px;color:#0b1628">{e(t['top'])}</h2>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{''.join(rows_html) or f'<tr><td style="color:#4a5568">{e(t["none"])}</td></tr>'}</table>
{extra_html}
<p style="margin:22px 0 0;color:#8a94a6;font-size:12px">{e(t['disclaimer'])}</p>
<p style="margin:8px 0 0;color:#8a94a6;font-size:12px">{e(t['why'])}{f' <a href="{e(unsubscribe_url)}" style="color:#8a94a6">{e(t["unsub"])}</a>' if unsubscribe_url else ''}</p>
</td></tr></table></td></tr></table></body></html>"""
    return subject, "\n".join(lines), body_html


# mention courte de la carte PNG (une ligne entière, jamais tronquée)
CARD_NOTE = {"fr": "Déclarations officielles · montants estimés · pas un conseil en investissement.",
             "en": "Official filings · estimated amounts · not investment advice."}


def card(data: dict, lang: str = "fr") -> bytes:
    """Carte PNG du numéro (archive publique, partage)."""
    from fortuna_common.cards import CardRow, render_card

    t = T[lang]
    rows = [CardRow("BUY", f"{r['ticker'] or r['market_symbol'] or '?'} · {r['full_name']}", _usd(r["usd"], lang),
                    "", f"Convergence {r['convergence']:.0f}" if r.get("convergence") else "") for r in data["top"]]
    st = data["stats"] or {}
    return render_card(title=t["title"], subtitle=t["week"].format(a=_d(data["week"], lang), b=_d(data["end"], lang)),
                       rows=rows, kicker=t["kicker"],
                       footer=f"{st.get('n_filings', 0)} {t['filings']} · {_usd(st.get('buy_usd'), lang)} {t['bought']}",
                       disclaimer=CARD_NOTE[lang])


# --------------------------------------------------------------------------------------------- envoi
def issue(week: date) -> dict:
    """Numéro de la semaine (créé une fois, puis relu : tous les abonnés reçoivent le même contenu)."""
    with transaction() as c:
        row = fetch_one(c, "SELECT data FROM digest_issues WHERE week = :w", w=week)
        if row:
            return row["data"]
        data = collect(c, week)
        try:
            img = card(data)
        except Exception:  # noqa: BLE001
            log.exception("Carte du récap")
            img = None
        c.execute(text("""INSERT INTO digest_issues (week, data, image) VALUES (:w, CAST(:d AS jsonb), :i)
                          ON CONFLICT (week) DO NOTHING"""), {"w": week, "d": json.dumps(data, default=str), "i": img})
    return data


def send_weekly(now: datetime | None = None, force: bool = False) -> int:
    """Envoie le numéro de la semaine écoulée aux abonnés confirmés qui ne l'ont pas encore reçu. Planifié toutes les
    heures : n'agit que dans les 48 h qui suivent le lundi `DIGEST_HOUR` h (heure de Paris), sauf `force`."""
    now = now or datetime.now(TZ)
    week = covered_week(now)
    opens = datetime.combine(week + timedelta(days=7), time(SEND_HOUR), TZ)
    if not force and not (opens <= now.astimezone(TZ) < opens + timedelta(hours=SEND_WINDOW_HOURS)):
        return 0
    data = issue(week)
    with transaction() as c:
        subs = fetch_all(c, """SELECT id, email, user_id, lang, token FROM digest_subscribers
                               WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL
                                 AND last_sent_week IS DISTINCT FROM :w ORDER BY id""", w=week)
    n = 0
    for s in subs:
        unsub = f"{APP_URL}/auth/digest/unsubscribe?token={s['token']}"
        subject, body, body_html = render(data, s["lang"], unsub)
        headers = {"List-Unsubscribe": f"<{unsub}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
        status, _ = outbox.deliver("email", lambda: notify.send_email(s["email"], subject, body, body_html, headers),
                                   recipient=s["email"], body=body, html=body_html, subject=subject, user_id=s["user_id"],
                                   kind="digest")
        if status != "failed":
            n += 1
            with transaction() as c:
                c.execute(text("UPDATE digest_subscribers SET last_sent_week = :w WHERE id = :i"), {"w": week, "i": s["id"]})
    with transaction() as c:
        c.execute(text("UPDATE digest_issues SET n_sent = n_sent + :n WHERE week = :w"), {"n": n, "w": week})
    if n:
        log.info("Récap des Insiders (semaine du %s) : %d envoi(s)", week, n)
    return n
