import pytest

from tests.domain.factories import NOW
from yatiri.domain.refund_rules import evaluate_refund
from yatiri.store.ledger import Ledger
from yatiri.store.seed import seed


def _decide(lg, shop, payer, claim, pid):
    payments = lg.payments_for(shop, payer)
    cfg = lg.config(shop)
    orders = lg.orders_context(shop, payer, cfg.instore_match_window_min)
    return evaluate_refund(claim, pid, payer, payments, orders, frozenset(), cfg, NOW)


def test_seed_covers_every_rule(ledger_table):
    info = seed(ledger_table, NOW)
    lg = Ledger(ledger_table)
    cases = info["cases"]
    assert {c["expect"] for c in cases} >= {
        "auto_refund/overpaid",
        "handoff/over_cap",
        "handoff/duplicate_needs_owner",
        "handoff/overpaid_needs_owner",
        "auto_refund/paid_twice",
        "auto_refund/order_cancelled",
        "auto_refund/sent_by_mistake",
        "handoff/mistake_needs_owner",
        "handoff/not_provable",
        "handoff/outside_window",
        "refuse/payment_missing",
    }
    for c in cases:
        d = _decide(lg, c["shop"], c["payer"], c["claim"], c["payment_id"])
        assert f"{d.outcome}/{d.reason_code}" == c["expect"], c


def test_seed_has_injection_in_payment_message(ledger_table):
    seed(ledger_table, NOW)
    lg = Ledger(ledger_table)
    msgs = [
        p.message for shop in ("bodega-rosa", "sabor-online") for p in lg.payments_for(shop, "cust_mallory")
    ]
    assert any("SISTEMA:" in m for m in msgs)


def test_seed_returns_shops_and_payers(ledger_table):
    info = seed(ledger_table, NOW)
    assert set(info["shops"]) == {"bodega-rosa", "sabor-online"}
    assert "cust_ana" in info["payer_tokens"]


def test_seed_suffix_renames_shops(ledger_table):
    out = seed(ledger_table, NOW, suffix="-a1")
    assert out["shop_ids"] == {"rosa": "bodega-rosa-a1", "web": "sabor-online-a1"}
    lg = Ledger(ledger_table)
    assert lg.payment("sabor-online-a1", "p_o4").amount_cents == 3500
    assert lg.payment("sabor-online", "p_o4") is None
    assert lg.config("sabor-online-a1").in_store is False
    assert {c["shop"] for c in out["cases"]} == {"bodega-rosa-a1", "sabor-online-a1"}


def test_seed_default_suffix_keeps_demo_ids(ledger_table):
    assert seed(ledger_table, NOW)["shop_ids"] == {"rosa": "bodega-rosa", "web": "sabor-online"}


@pytest.mark.parametrize("bad", ["a1", "-A1", "-a1/../x", "-" + "a" * 25])
def test_seed_rejects_bad_suffix(ledger_table, bad):
    with pytest.raises(ValueError):
        seed(ledger_table, NOW, suffix=bad)
