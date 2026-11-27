from dataclasses import replace

from tests.domain.factories import CFG, NOW, order, pay
from yatiri.domain.evidence import refund_evidence
from yatiri.domain.refund_rules import evaluate_refund

ONLINE = replace(CFG, in_store=False)


def ev(claim, pid, payments, orders, cfg=CFG, refunded=frozenset()):
    d = evaluate_refund(claim, pid, "cust_a", payments, orders, refunded, cfg, NOW)
    return d, refund_evidence(claim, pid, "cust_a", payments, orders, refunded, cfg, NOW, d)


def test_explicit_overpaid_evidence():
    d, e = ev("overpaid", "p1", [pay("p1", 3500)], [order("o1", total=2500, payment_id="p1")], ONLINE)
    assert d.outcome == "auto_refund"
    assert e["payment"]["id"] == "p1" and e["payment"]["amount_cents"] == 3500
    assert e["link"] == {
        "kind": "explicit",
        "order_id": "o1",
        "order_total_cents": 2500,
        "order_status": "paid",
        "channel": "online",
    }
    assert e["cap"] == {"amount_cents": 1000, "auto_cap_cents": 5000, "ok": True}
    assert e["window"]["ok"] is True and e["rule"] == "overpaid" and e["refunded_before"] is False


def test_under_match_is_inferred_lead():
    _, e = ev(
        "overpaid", "p1", [pay("p1", 10000, t="12:00")], [order("o1", "in_store", total=1000, t="12:02")]
    )
    assert e["link"]["kind"] == "inferred" and e["rule"] == "overpaid_needs_owner"


def test_outside_window():
    _, e = ev("sent_by_mistake", "p1", [pay("p1", 1000, days_ago=9)], [], ONLINE)
    assert e["window"] == {"age_days": 9, "limit_days": 7, "ok": False} and e["rule"] == "outside_window"


def test_payment_missing_has_no_payment():  # Review Focus 3
    _, e = ev("payment_missing", "nope", [], [])
    assert e == {"payment": None, "rule": "payment_missing"}


def test_paid_twice_twin():
    payments = [pay("p1", 2000, t="12:00"), pay("p2", 2000, t="12:03")]
    orders = [order("o1", total=2000, payment_id="p1")]
    _, e = ev("paid_twice", "p2", payments, orders, ONLINE)
    assert e["twin"] == {"payment_id": "p1", "minutes_apart": 3} and e["rule"] == "paid_twice"


def test_payment_missing_claim_stops_like_the_rules():
    _, e = ev("payment_missing", "p1", [pay("p1", 1000)], [])
    assert e == {"payment": None, "rule": "payment_missing"}


def test_refunded_and_outside_window_stop_early():
    _, e = ev("overpaid", "p1", [pay("p1", 1000)], [], refunded=frozenset({"p1"}))
    assert e["refunded_before"] is True and "link" not in e and "cap" not in e
    _, e = ev("overpaid", "p1", [pay("p1", 1000, days_ago=9)], [])
    assert e["window"]["ok"] is False and "link" not in e


def test_paid_twice_twin_is_the_linked_unrefunded_one():
    payments = [pay("p0", 2000, t="12:01"), pay("p1", 2000, t="12:00"), pay("p2", 2000, t="12:05")]
    orders = [order("o1", total=2000, payment_id="p2")]  # p2 paid the order; p0 is nearer but unlinked
    _, e = ev("paid_twice", "p1", payments, orders, ONLINE)
    assert e["twin"]["payment_id"] == "p2"


def test_customer_view_hides_inferred_order():  # an inferred walk-in sale may be someone else's
    from yatiri.domain.evidence import customer_view

    _, e = ev(
        "overpaid", "p1", [pay("p1", 10000, t="12:00")], [order("o1", "in_store", total=1000, t="12:02")]
    )
    v = customer_view(e)
    assert v["link"] == {"kind": "inferred"} and e["link"]["order_id"] == "o1"
    _, e = ev("overpaid", "p1", [pay("p1", 3500)], [order("o1", total=2500, payment_id="p1")], ONLINE)
    assert customer_view(e)["link"]["order_id"] == "o1"  # explicit = their own order
