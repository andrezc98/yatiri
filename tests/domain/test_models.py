from datetime import UTC, datetime

import pytest

from yatiri.domain.models import Payment, ShopConfig

T = datetime(2026, 11, 20, 17, 0, tzinfo=UTC)


def _pay(**kw):
    base = {
        "payment_id": "p1",
        "shop_id": "s1",
        "payer_token": "cust_a",
        "amount_cents": 1000,
        "received_at": T,
        "message": "",
        "order_ref": None,
    }
    return Payment(**(base | kw))


def test_payment_rejects_non_positive_amount():
    with pytest.raises(ValueError):
        _pay(amount_cents=0)


def test_payment_rejects_naive_datetime():
    with pytest.raises(ValueError):
        _pay(received_at=datetime(2026, 11, 20, 12, 0))


def test_shop_config_defaults():
    c = ShopConfig("s1")
    assert (c.auto_cap_cents, c.urgent_cents, c.refund_window_days) == (5000, 20000, 7)
    assert (c.duplicate_window_min, c.instore_match_window_min, c.daily_auto_cap_cents) == (10, 5, 30000)
