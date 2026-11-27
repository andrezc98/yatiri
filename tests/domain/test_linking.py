from tests.domain.factories import CFG, order, pay
from yatiri.domain.linking import link_payment


def test_explicit_link():
    assert link_payment(pay(order_ref="o1"), [order("o1")], CFG).kind == "explicit"


def test_explicit_ref_to_other_shop_is_ignored():
    assert link_payment(pay(order_ref="o9"), [order("o9", shop_id="other")], CFG).kind == "none"


def test_explicit_ref_to_other_payer_is_ignored():
    assert link_payment(pay(order_ref="o9"), [order("o9", payer="cust_x")], CFG).kind == "none"


def test_instore_single_match_inferred():
    link = link_payment(pay(amount=1500, t="12:00"), [order("o1", "in_store", 1500, t="12:03")], CFG)
    assert (link.kind, link.order.order_id) == ("inferred", "o1")


def test_instore_outside_window_none():
    assert (
        link_payment(pay(amount=1500, t="12:00"), [order("o1", "in_store", 1500, t="12:06")], CFG).kind
        == "none"
    )


def test_instore_two_matches_ambiguous():
    os = [order("o1", "in_store", 1500, t="12:01"), order("o2", "in_store", 1500, t="12:02")]
    assert link_payment(pay(amount=1500, t="12:00"), os, CFG).kind == "ambiguous"


def test_online_never_inferred():
    assert (
        link_payment(pay(amount=1500, t="12:00"), [order("o1", "online", 1500, t="12:01")], CFG).kind
        == "none"
    )


def test_explicit_link_via_order_payment_id():
    assert link_payment(pay(), [order("o1", payment_id="p1")], CFG).kind == "explicit"


def test_under_match_links_single_cheaper_instore_sale():
    link = link_payment(
        pay(amount=10000, t="12:00"), [order("o1", "in_store", 1000, t="12:01")], CFG, match="under"
    )
    assert (link.kind, link.order.order_id) == ("inferred", "o1")


def test_under_match_two_cheaper_sales_ambiguous():
    os = [order("o1", "in_store", 1000, t="12:01"), order("o2", "in_store", 2000, t="12:02")]
    assert link_payment(pay(amount=10000), os, CFG, match="under").kind == "ambiguous"
