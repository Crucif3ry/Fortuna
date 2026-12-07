"""Cartes PNG, gabarits du « Récap des Insiders » et canaux Telegram / Discord (sans réseau ni base)."""
import io
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from PIL import Image

from fortuna_common import notify
from fortuna_common.cards import CardRow, compact, render_card
from market import digest

DATA = {"week": "2026-11-30", "end": "2026-12-06",
        "top": [{"full_name": "Jane <script>Doe</script>", "slug": "jane-doe", "organization": "ACME", "ticker": "NVDA",
                 "market_symbol": "NVDA", "security_name": "NVIDIA", "usd": 1_250_000.0, "convergence": 9.0},
                {"full_name": "John Roe", "slug": "john-roe", "organization": None, "ticker": None,
                 "market_symbol": "MC.PA", "security_name": "LVMH", "usd": 40_000.0, "convergence": None}],
        "stats": {"n_filings": 42, "n_buyers": 7, "buy_usd": 3_400_000.0, "sell_usd": 900_000.0},
        "top_sector": {"sector": "Technologie", "usd": 2e6}, "convergence": [{"ticker": "NVDA", "name": "NVIDIA", "score": 9.0}]}


def test_compact_amounts():
    assert compact(1_250_000) == "1,3 M USD"
    assert compact(1_250_000, "EUR", "en") == "1.3M EUR"
    assert compact(750_000) == "750 k USD"
    assert compact(2_000_000_000) == "2 Md USD"
    assert compact(950, "USD", "en") == "950 USD"


@pytest.mark.parametrize("n", [2, 5])
def test_render_card_png(n):
    rows = [CardRow("BUY" if i % 2 == 0 else "SELL", f"Achat · TCK{i} · Société très très longue {'x' * 60}",
                    compact(10 ** 6 / (i + 1)), "05/12/2026", "Convergence 9") for i in range(n)]
    png = render_card(title="Élu Démo", subtitle="Sénateur · Sénat", rows=rows, kicker="Nouvelle déclaration",
                      brand="Club Bourse", footer="Source officielle : SEC Form 4", disclaimer="Pas un conseil.")
    img = Image.open(io.BytesIO(png))
    assert img.format == "PNG" and img.size == (1200, 630)


def test_digest_render_escapes_and_unsubscribe():
    subject, body, html = digest.render(DATA, "fr", "https://x.test/auth/digest/unsubscribe?token=abc")
    assert subject == "Le Récap des Insiders — semaine du 30 nov."
    assert "1. NVDA NVIDIA — Jane <script>Doe</script> (ACME) — 1,3 M USD · convergence 9" in body
    assert "MC.PA LVMH" in body and "42 déclarations publiées" in body and "Technologie" in body
    assert "<script>" not in html and "&lt;script&gt;" in html  # données échappées dans le HTML
    assert "token=abc" in html and "Se désinscrire" in body
    en_subject, en_body, _ = digest.render({**DATA, "top": [], "convergence": []}, "en")
    assert en_subject == "The Insiders Recap — week of Nov 30" and "No open-market buy filed this week." in en_body
    png = digest.card(DATA)
    assert Image.open(io.BytesIO(png)).size == (1200, 630)


def test_digest_week_and_window():
    paris = ZoneInfo("Europe/Paris")
    assert str(digest.covered_week(datetime(2026, 12, 7, 9, 0, tzinfo=paris))) == "2026-11-30"   # lundi
    assert str(digest.covered_week(datetime(2026, 12, 13, 23, 0, tzinfo=paris))) == "2026-11-30"  # dimanche suivant
    # hors fenêtre d'envoi (mercredi) : rien n'est fait, sans toucher la base
    assert digest.send_weekly(datetime(2026, 12, 9, 10, 0, tzinfo=paris)) == 0
    assert digest.send_weekly(datetime(2026, 12, 7, 6, 0, tzinfo=paris)) == 0  # avant 7 h


def test_telegram_validation_and_secret(monkeypatch):
    token = "123456789:" + "A" * 35
    assert notify.is_telegram_token(token) and not notify.is_telegram_token("123:abc")
    assert notify.is_telegram_chat("-1001234567890") and notify.is_telegram_chat("@mon_canal")
    assert not notify.is_telegram_chat("https://evil") and not notify.is_telegram_chat("@ab")
    with pytest.raises(ValueError):
        notify.send_telegram("pas-un-jeton", "-100123", "x")

    def boom(url, **kw):
        raise httpx.ConnectError(f"échec vers {url}")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(RuntimeError) as e:
        notify.send_telegram(token, "-1001234567890", "x")
    assert "A" * 35 not in str(e.value) and "Telegram injoignable" in str(e.value)  # jeton jamais dans l'erreur

    calls = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: calls.append((url, kw)) or httpx.Response(204))
    notify.send_discord("https://discord.com/api/webhooks/123456789012345678/" + "a" * 68, "msg", username="Club",
                        image=b"\x89PNG")
    url, kw = calls[0]
    assert '"username": "Club"' in kw["data"]["payload_json"] and kw["files"]["files[0]"][1] == b"\x89PNG"


def test_email_providers(monkeypatch):
    for k in ("RESEND_API_KEY", "SMTP_HOST"):
        monkeypatch.delenv(k, raising=False)
    assert notify.email_provider() is None
    with pytest.raises(notify.NotConfigured):
        notify.send_email("a@b.c", "s", "b")
    sent = []
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append((url, kw)) or httpx.Response(200, json={"id": "x"}))
    notify.send_email("a@b.c", "Sujet", "Texte", "<p>HTML</p>", {"List-Unsubscribe": "<https://x>"})
    url, kw = sent[0]
    assert url == "https://api.resend.com/emails" and kw["json"]["to"] == ["a@b.c"] and kw["json"]["html"] == "<p>HTML</p>"
    assert kw["headers"]["Authorization"] == "Bearer re_test" and notify.email_provider() == "resend"
