from tests.domain.factories import CFG, NOW, order, pay
from yatiri.domain.models import ShopConfig
from yatiri.domain.refund_rules import evaluate_refund

NONE = frozenset()


def ev(claim, pid, payments, orders=(), refunded=NONE, payer="cust_a", cfg=CFG):
    return evaluate_refund(claim, pid, payer, payments, orders, refunded, cfg, NOW)


def evo(*a, **kw):  # online-only shop
    return ev(*a, cfg=ShopConfig("s1", in_store=False), **kw)


def test_claimed_payment_not_in_ledger_is_refused():
    d = ev("overpaid", "p_fake", [])
    assert (d.outcome, d.reason_code) == ("refuse", "payment_missing")


def test_payment_missing_claim_is_refused_even_if_payment_exists():
    d = ev("payment_missing", "p1", [pay("p1")])
    assert (d.outcome, d.reason_code) == ("refuse", "payment_missing")


def test_typed_100_instead_of_10_goes_to_owner_with_90():
    d = ev("overpaid", "p1", [pay("p1", 10000, t="12:00")], [order("o1", "in_store", 1000, t="12:01")])
    assert (d.outcome, d.reason_code, d.amount_cents) == ("handoff", "overpaid_needs_owner", 9000)


def test_overpaid_small_auto():
    # the shop recorded which payment paid the sale → explicit link → proof
    d = ev("overpaid", "p1", [pay("p1", 3000)], [order("o1", "in_store", 1000, payment_id="p1")])
    assert (d.outcome, d.amount_cents, d.payment_id, d.payer_token) == ("auto_refund", 2000, "p1", "cust_a")


def test_overpaid_ambiguous_link_goes_to_owner():
    os = [order("o1", "in_store", 1000, t="12:01"), order("o2", "in_store", 1200, t="12:02")]
    d = ev("overpaid", "p1", [pay("p1", 3000)], os)
    assert (d.outcome, d.reason_code) == ("handoff", "ambiguous_link")


def test_paid_twice_refunds_the_later_payment():
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:03")]
    d = evo("paid_twice", "p2", ps, [order("o1", "online", 1500, payment_id="p1")])
    assert (d.outcome, d.payment_id, d.amount_cents) == ("auto_refund", "p2", 1500)


def test_paid_twice_outside_duplicate_window_goes_to_owner():
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:11")]
    d = evo("paid_twice", "p2", ps)
    assert (d.outcome, d.reason_code) == ("handoff", "unproven_duplicate")


def test_paid_twice_for_two_orders_is_not_a_duplicate():
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:03")]
    os = [order("o1", "online", 1500, payment_id="p1"), order("o2", "online", 1500, payment_id="p2")]
    d = evo("paid_twice", "p2", ps, os)
    assert d.reason_code == "unproven_duplicate"


def test_paid_three_times_refunds_one_extra_per_call():
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:02"), pay("p3", 1500, t="12:04")]
    d = evo("paid_twice", "p3", ps, [order("o1", "online", 1500, payment_id="p1")], frozenset({"p2"}))
    assert (d.outcome, d.payment_id, d.amount_cents) == ("auto_refund", "p3", 1500)


def test_order_cancelled_refunds_full_payment():
    d = ev(
        "order_cancelled",
        "p1",
        [pay("p1", 1500)],
        [order("o1", "online", 1500, status="cancelled", payment_id="p1")],
    )
    assert (d.outcome, d.amount_cents) == ("auto_refund", 1500)


def test_order_not_cancelled_goes_to_owner():
    d = ev("order_cancelled", "p1", [pay("p1", 1500)], [order("o1", "online", 1500, payment_id="p1")])
    assert (d.outcome, d.reason_code) == ("handoff", "order_not_cancelled")


def test_already_refunded_goes_to_owner():
    d = ev(
        "order_cancelled",
        "p1",
        [pay("p1", 1500)],
        [order("o1", "online", 1500, status="cancelled", payment_id="p1")],
        frozenset({"p1"}),
    )
    assert (d.outcome, d.reason_code) == ("handoff", "already_refunded")


def test_in_store_mistake_goes_to_owner():
    d = ev("sent_by_mistake", "p1", [pay("p1", 3000, t="12:00")], [order("o7", "in_store", 1200, t="12:02")])
    assert (d.outcome, d.reason_code) == ("handoff", "mistake_needs_owner")


def test_linked_payment_is_not_a_mistake():
    d = ev("sent_by_mistake", "p1", [pay("p1", 3000)], [order("o1", "online", 3000, payment_id="p1")])
    assert d.reason_code == "mistake_needs_owner"


def test_not_received_is_never_automatic():
    d = ev("not_received", "p1", [pay("p1", 1500)], [order("o1", "online", 1500, payment_id="p1")])
    assert (d.outcome, d.reason_code) == ("handoff", "not_provable")


def test_other_payers_payment_is_invisible():
    d = ev("order_cancelled", "p1", [pay("p1", 1500, payer="cust_b")])
    assert (d.outcome, d.reason_code) == ("refuse", "payment_missing")


def test_other_payers_order_is_ignored():
    os = [order("o1", "online", 1500, status="cancelled", payment_id="p1", payer="cust_b")]
    d = ev("order_cancelled", "p1", [pay("p1", 1500)], os)
    assert d.reason_code == "order_not_cancelled"


def test_outside_window():
    os = [order("o1", "online", 1500, status="cancelled", payment_id="p1")]
    d = ev("order_cancelled", "p1", [pay("p1", 1500, days_ago=8)], os)
    assert (d.outcome, d.reason_code) == ("handoff", "outside_window")


def test_urgent_flag():
    d = ev("not_received", "p1", [pay("p1", 25000)])
    assert (d.outcome, d.urgent) == ("handoff", True)


def test_small_handoff_is_not_urgent():
    assert ev("not_received", "p1", [pay("p1", 1500)]).urgent is False


def test_refund_never_exceeds_payment():  # Review Focus 1
    d = ev("overpaid", "p1", [pay("p1", 3000)], [order("o1", "online", 0, payment_id="p1")])
    assert (d.outcome, d.amount_cents) == ("auto_refund", 3000)


def test_order_total_above_payment_is_not_overpaid():
    d = ev("overpaid", "p1", [pay("p1", 1000)], [order("o1", "online", 1500, payment_id="p1")])
    assert (d.outcome, d.reason_code) == ("handoff", "unproven_overpay")


# --- Codex review findings (2026-11-24), each a former automatic refund ---

ONLINE = ShopConfig("s1", in_store=False)


def test_two_instore_purchases_are_not_a_duplicate():
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:03")]
    os = [order("o1", "in_store", 1500, t="12:00"), order("o2", "in_store", 1500, t="12:03")]
    assert ev("paid_twice", "p2", ps, os).outcome == "handoff"


def test_overpaid_with_exact_price_sale_present_is_not_proven():
    os = [order("actual", "in_store", 3000), order("unrelated", "in_store", 1000, t="12:01")]
    assert ev("overpaid", "p1", [pay("p1", 3000)], os).outcome == "handoff"


def test_stale_order_ref_does_not_beat_payment_link():
    os = [
        order("old", "online", 1500, status="cancelled", payment_id="p_old"),
        order("actual", "online", 1500, payment_id="p1"),
    ]
    assert ev("order_cancelled", "p1", [pay("p1", 1500, order_ref="old")], os).outcome == "handoff"


def test_mistake_in_shop_with_instore_sales_goes_to_owner_even_outside_window():
    d = ev("sent_by_mistake", "p1", [pay("p1", 3000)], [order("actual", "in_store", 3000, t="12:06")])
    assert d.outcome == "handoff"


def test_mistake_in_store_shop_without_any_orders_goes_to_owner():
    assert ev("sent_by_mistake", "p1", [pay("p1", 3000)]).reason_code == "mistake_needs_owner"


def test_online_only_shop_unlinked_mistake_auto():
    d = evaluate_refund("sent_by_mistake", "p1", "cust_a", [pay("p1", 3000)], [], frozenset(), ONLINE, NOW)
    assert (d.outcome, d.amount_cents) == ("auto_refund", 3000)


def test_inferred_link_skips_order_paid_by_another_payment():
    ps = [pay("p1", 1000), pay("p2", 3000, t="12:01")]
    assert ev("overpaid", "p2", ps, [order("old", "in_store", 1000, payment_id="p1")]).outcome == "handoff"


# --- Final review findings (2026-11-24) ---


def test_order_ref_cannot_bind_to_payerless_instore_sale():  # C1
    os = [order("o_r2", "in_store", 1000, t="11:00")]
    d = ev("overpaid", "p1", [pay("p1", 5000, order_ref="o_r2")], os)
    assert d.outcome == "handoff"


def test_order_ref_to_old_cancelled_order_with_other_amount_is_not_proof():  # C1 variant
    os = [order("o_old", "online", 500, status="cancelled")]
    d = evaluate_refund(
        "order_cancelled", "p1", "cust_a", [pay("p1", 4500, order_ref="o_old")], os, frozenset(), ONLINE, NOW
    )
    assert d.outcome == "handoff"


def test_two_unrecorded_purchases_are_not_a_duplicate():  # C2
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:04")]
    assert evo("paid_twice", "p2", ps).reason_code == "unproven_duplicate"


def test_same_timestamp_duplicates_only_later_id_refundable():  # I1
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:00")]
    os = [order("o1", "online", 1500, payment_id="p1")]
    assert evo("paid_twice", "p2", ps, os).outcome == "auto_refund"
    assert evo("paid_twice", "p1", ps, os).outcome == "handoff"


def test_under_match_is_a_lead_not_proof():  # I3
    d = ev("overpaid", "p1", [pay("p1", 3000, t="12:00")], [order("other", "in_store", 1000, t="12:01")])
    assert (d.outcome, d.reason_code, d.amount_cents) == ("handoff", "overpaid_needs_owner", 2000)


def test_payments_from_another_shop_are_ignored():  # I4
    ps = [pay("p1", 1500, t="12:00", shop="other"), pay("p2", 1500, t="12:03")]
    os = [order("o1", "online", 1500, payment_id="p1", shop_id="other")]
    assert ev("paid_twice", "p2", ps, os).outcome == "handoff"


def test_claimed_payment_from_another_shop_is_missing():  # I4
    assert ev("not_received", "p1", [pay("p1", 1500, shop="other")]).reason_code == "payment_missing"


# --- Security review findings on commit 67fd65a ---


def test_cancelled_instore_sale_inferred_by_amount_is_not_proof():
    os = [order("walkin", "in_store", 1500, t="12:02", status="cancelled")]
    assert ev("order_cancelled", "p1", [pay("p1", 1500, t="12:00")], os).outcome == "handoff"


def test_paid_twice_does_not_refund_the_payment_that_paid_the_order():
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:03")]
    os = [order("o1", "online", 1500, payment_id="p2")]
    d = evaluate_refund("paid_twice", "p2", "cust_a", ps, os, frozenset(), ONLINE, NOW)
    assert d.outcome == "handoff"


def test_mistake_claim_on_a_duplicate_goes_to_owner():
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:03")]
    os = [order("o1", "online", 1500, payment_id="p2")]
    d = evaluate_refund("sent_by_mistake", "p1", "cust_a", ps, os, frozenset(), ONLINE, NOW)
    assert (d.outcome, d.reason_code) == ("handoff", "mistake_needs_owner")


def test_instore_paid_twice_goes_to_owner():  # security review on 3144f00
    ps = [pay("p1", 1500, t="12:00"), pay("p2", 1500, t="12:04")]
    os = [order("s1", "in_store", 1500, t="12:00")]  # p1's sale rung up; p2's maybe not
    d = ev("paid_twice", "p2", ps, os)
    assert (d.outcome, d.reason_code) == ("handoff", "duplicate_needs_owner")
