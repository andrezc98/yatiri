from tests.domain.factories import NOW, at, order, pay
from yatiri.domain.models import ShopConfig
from yatiri.store.ledger import Ledger


def test_roundtrip_and_payer_scoping(ledger_table):
    lg = Ledger(ledger_table)
    lg.put_payment(pay("p1", payer="cust_a", shop="rosa"))
    lg.put_payment(pay("p2", payer="cust_b", shop="rosa"))
    lg.put_payment(pay("p3", payer="cust_a", shop="otra"))
    got = lg.payments_for("rosa", "cust_a")
    assert [p.payment_id for p in got] == ["p1"]
    assert got[0] == pay("p1", payer="cust_a", shop="rosa")


def test_unknown_shop_is_empty(ledger_table):
    assert Ledger(ledger_table).payments_for("nope", "cust_a") == []


def test_orders_for_payer_and_instore_near(ledger_table):
    lg = Ledger(ledger_table)
    lg.put_order(order("o1", "online", 1000, payer="cust_a", shop_id="rosa"))
    lg.put_order(order("o2", "online", 1000, payer="cust_b", shop_id="rosa"))
    lg.put_order(order("o3", "in_store", 1000, t="12:04", shop_id="rosa"))
    lg.put_order(order("o4", "in_store", 1000, t="12:20", shop_id="rosa"))
    assert [o.order_id for o in lg.orders_for("rosa", "cust_a")] == ["o1"]
    assert [o.order_id for o in lg.instore_orders_near("rosa", at("12:00"), 5)] == ["o3"]


def test_payment_lookup_ignores_payer(ledger_table):
    lg = Ledger(ledger_table)
    lg.put_payment(pay("p1", payer="cust_b", shop="rosa"))
    assert lg.payment("rosa", "p1").payer_token == "cust_b"
    assert lg.payment("otra", "p1") is None


def test_config_default_and_stored(ledger_table):
    lg = Ledger(ledger_table)
    assert lg.config("rosa") == ShopConfig("rosa")
    lg.put_config(ShopConfig("web", in_store=False, auto_cap_cents=4000))
    assert lg.config("web") == ShopConfig("web", in_store=False, auto_cap_cents=4000)


def test_now_is_lima_aware():
    assert NOW.utcoffset() is not None


def test_stored_timestamps_are_utc(ledger_table):  # M5
    Ledger(ledger_table).put_payment(pay("p1", shop="rosa"))
    item = ledger_table.get_item(Key={"pk": "rosa", "sk": "pay#p1"})["Item"]
    assert item["received_at"].endswith("+00:00")


def test_orders_context_includes_sales_near_every_payment(ledger_table):  # I5
    lg = Ledger(ledger_table)
    lg.put_payment(pay("p1", 1500, t="12:00", shop="rosa"))
    lg.put_payment(pay("p2", 1500, t="12:08", shop="rosa"))
    lg.put_order(order("s1", "in_store", 1500, t="12:00", shop_id="rosa"))
    lg.put_order(order("s2", "in_store", 1500, t="12:08", shop_id="rosa"))
    lg.put_order(order("far", "in_store", 1500, t="15:00", shop_id="rosa"))
    ids = {o.order_id for o in lg.orders_context("rosa", "cust_a", minutes=5)}
    assert ids == {"s1", "s2"}
