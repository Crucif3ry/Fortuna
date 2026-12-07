"""Facturation Stripe (fortuna_common/billing.py) : signature des webhooks et correspondance prix → palier."""
from fortuna_common import billing


def test_stripe_signature():
    body, secret = b'{"id":"evt_1"}', "whsec_x"
    sig = billing.sign(body, secret, ts=1_700_000_000)
    assert billing.verify_signature(body, sig, secret, now=1_700_000_100)
    assert not billing.verify_signature(body, sig, secret, now=1_700_000_400)       # trop ancienne (rejeu)
    assert not billing.verify_signature(body + b" ", sig, secret, now=1_700_000_100)  # corps modifié
    assert not billing.verify_signature(body, sig, "whsec_y", now=1_700_000_100)      # autre secret
    assert not billing.verify_signature(body, None, secret)
    assert not billing.verify_signature(body, "v1=abc", secret)
    # plusieurs signatures v1 (rotation du secret) : une seule valide suffit
    t, v1 = sig.split(",")
    assert billing.verify_signature(body, f"{t},v1=00,{v1}", secret, now=1_700_000_000)


def test_subscription_state(monkeypatch):
    monkeypatch.setenv("STRIPE_PRICE_PRO_MONTHLY", "price_pm")
    monkeypatch.setenv("STRIPE_PRICE_PRO_YEARLY", "price_py")
    monkeypatch.setenv("STRIPE_PRICE_BUSINESS_MONTHLY", "price_bm")
    assert billing.plan_for_price("price_py") == ("pro", "year")
    assert billing.plan_for_price("price_bm") == ("business", "month")
    assert billing.plan_for_price("autre") is None and billing.plan_for_price(None) is None

    def sub(status, price):
        return {"id": "sub_1", "customer": "cus_1", "status": status, "current_period_end": 1_900_000_000,
                "items": {"data": [{"price": {"id": price}}]}}

    st = billing.subscription_state(sub("active", "price_bm"))
    assert st["plan"] == "business" and st["interval"] == "month" and st["until"].year == 2030
    assert st["customer"] == "cus_1" and st["subscription"] == "sub_1"
    assert billing.subscription_state(sub("past_due", "price_pm"))["plan"] == "pro"   # relance : accès maintenu
    assert billing.subscription_state(sub("canceled", "price_pm"))["plan"] == "free"
    assert billing.subscription_state(sub("unpaid", "price_pm"))["plan"] == "free"
    assert billing.subscription_state(sub("active", "inconnu"))["plan"] == "free"
    assert billing.price_id("pro", "year") == "price_py" and billing.price_id("business", "year") is None
    monkeypatch.delenv("BILLING_MODE", raising=False)
    assert billing.mode() == "simulation" and not billing.stripe_ready()
