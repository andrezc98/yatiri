"""Test factories. Times are Lima-local 'HH:MM' on 2026-11-20 (or N days before NOW)."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from yatiri.domain.models import Order, Payment, ShopConfig

LIMA = ZoneInfo("America/Lima")
CFG = ShopConfig("s1")
NOW = datetime(2026, 11, 20, 18, 0, tzinfo=LIMA)


def at(hhmm: str = "12:00", days_ago: int = 0) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 11, 20, h, m, tzinfo=LIMA) - timedelta(days=days_ago)


def pay(pid="p1", amount=1000, t="12:00", payer="cust_a", shop="s1", order_ref=None, message="", days_ago=0):
    return Payment(pid, shop, payer, amount, at(t, days_ago), message, order_ref)


def order(
    oid="o1",
    channel="online",
    total=1000,
    t="12:00",
    status="paid",
    payment_id=None,
    payer="cust_a",
    shop_id="s1",
):
    payer_token = None if channel == "in_store" and payer == "cust_a" else payer
    return Order(oid, shop_id, payer_token, channel, total, at(t), status, payment_id)
