from datetime import UTC, timedelta

from tests.domain.factories import NOW
from yatiri.cases.store import CaseStore
from yatiri.domain.models import RefundDecision
from yatiri.pagos.service import PayoutResult

BIG = RefundDecision("handoff", "not_provable", 25000, "p9", "cust_c", True)
SMALL = RefundDecision("handoff", "mistake_needs_owner", 2000, "p1", "cust_a", False)


def test_one_case_per_payment(cases_table):
    cs = CaseStore(cases_table)
    a = cs.open_or_update("rosa", "cust_a", "p1", SMALL, "sent_by_mistake", "me equivoqué", NOW)
    b = cs.open_or_update(
        "rosa", "cust_a", "p1", SMALL, "sent_by_mistake", "otra vez", NOW + timedelta(minutes=1)
    )
    assert a == b == "pay#p1"
    (case,) = cs.list("rosa")
    assert case["updates"] == 2 and case["summary"] == "otra vez"


def test_case_without_payment_keyed_by_payer(cases_table):
    assert (
        CaseStore(cases_table).open_or_update("rosa", "cust_m", None, None, "injection", "x", NOW)
        == "payer#cust_m"
    )


def test_urgent_first_then_newest(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "s", NOW + timedelta(minutes=5))
    cs.open_or_update("rosa", "cust_c", "p9", BIG, "c", "s", NOW)
    cs.open_or_update("rosa", "cust_b", "p2", SMALL, "c", "s", NOW + timedelta(minutes=9))
    assert [c["case_id"] for c in cs.list("rosa")] == ["pay#p9", "pay#p2", "pay#p1"]


def test_approve_twice_pays_once(cases_table):  # Review Focus 5
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "s", NOW)
    calls = []

    def payer(idempotency_key, case):
        calls.append(idempotency_key)
        return PayoutResult("paid", "po_1", None)

    first = cs.resolve("rosa", "pay#p1", "approve", payer, NOW, seen_updates=1)
    second = cs.resolve("rosa", "pay#p1", "approve", payer, NOW, seen_updates=1)
    assert calls == ["pay#p1"]
    assert first["status"] == second["status"] == "approved"


def test_reject_then_approve_pays_nothing(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "s", NOW)
    calls = []
    cs.resolve("rosa", "pay#p1", "reject", lambda k, c: calls.append(k), NOW, seen_updates=1)
    assert (
        cs.resolve("rosa", "pay#p1", "approve", lambda k, c: calls.append(k), NOW, seen_updates=1)["status"]
        == "rejected"
    )
    assert calls == []


def test_failed_payout_keeps_case_open(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "s", NOW)
    r = cs.resolve(
        "rosa",
        "pay#p1",
        "approve",
        lambda k, c: PayoutResult("rejected", None, "daily_cap"),
        NOW,
        seen_updates=1,
    )
    assert (r["status"], r["payout_reason"]) == ("open", "daily_cap")


def test_resolved_case_reopens_on_new_message(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "s", NOW)
    cs.resolve("rosa", "pay#p1", "reject", lambda k, c: None, NOW, seen_updates=1)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "again", NOW)
    assert cs.list("rosa", status="rejected")[0]["updates"] == 2  # stays resolved; owner already decided


# --- security review on 41185bf/cases: bind approvals to what the owner saw; no case overwrite ---
OTHER = RefundDecision("handoff", "not_provable", 4900, "p1", "cust_a", False)


def test_other_payer_cannot_update_case(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "mine", NOW)
    cs.open_or_update("rosa", "cust_b", "p1", OTHER, "c", "hijack", NOW)
    (case,) = cs.list("rosa")
    assert (case["payer_token"], case["summary"], case["updates"]) == ("cust_a", "mine", 1)


def test_decision_frozen_once_resolved(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "s", NOW)
    cs.resolve("rosa", "pay#p1", "reject", lambda k, c: None, NOW, seen_updates=1)
    cs.open_or_update("rosa", "cust_a", "p1", OTHER, "c", "s2", NOW)
    (case,) = cs.list("rosa", status="rejected")
    assert case["decision"]["amount_cents"] == 2000


def test_stale_approval_is_refused(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "s", NOW)
    seen = cs.list("rosa")[0]["updates"]
    cs.open_or_update("rosa", "cust_a", "p1", OTHER, "c", "changed", NOW)
    calls = []
    r = cs.resolve("rosa", "pay#p1", "approve", lambda k, c: calls.append(c), NOW, seen_updates=seen)
    assert (r["status"], r.get("stale"), calls) == ("open", True, [])


def test_payout_receives_the_approved_snapshot(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_a", "p1", SMALL, "c", "s", NOW)
    got = []
    cs.resolve(
        "rosa",
        "pay#p1",
        "approve",
        lambda k, c: got.append(c) or PayoutResult("paid", "po", None),
        NOW,
        seen_updates=1,
    )
    assert got[0]["decision"]["amount_cents"] == 2000 and got[0]["status"] == "approving"


def test_follow_up_without_decision_keeps_urgency_and_decision(cases_table):
    """Live bug: the agent's handoff_to_owner (no decision) after check_refund cleared `urgent`."""
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_c", "p9", BIG, "not_received", "no llegó", NOW)
    cs.open_or_update("rosa", "cust_c", "p9", None, "not_received", "resumen", NOW + timedelta(minutes=1))
    (case,) = cs.list("rosa")
    assert case["urgent"] is True and case["decision"]["amount_cents"] == 25000
    assert case["summary"] == "resumen" and case["updates"] == 2


def test_case_keeps_evidence_session_and_opened_at(cases_table):
    cs = CaseStore(cases_table)
    cs.open_or_update("rosa", "cust_c", "p9", BIG, "c", "s", NOW, evidence={"rule": "x"}, session_id="s1")
    cs.open_or_update("rosa", "cust_c", "p9", None, "c", "s2", NOW + timedelta(minutes=3), session_id="s2")
    case = cs.get("rosa", "pay#p9")
    assert case["evidence"] == {"rule": "x"} and case["session_id"] == "s2"
    assert case["opened_at"] == NOW.astimezone(UTC).isoformat()
    assert cs.get("rosa", "pay#nope") is None


def test_receipt_case_is_its_own_card_with_evidence(cases_table):
    s = CaseStore(cases_table)
    s.open_or_update("bodega-rosa", "cust_a", None, None, "payment_missing", "no aparece", NOW)
    cid = s.open_receipt_case(
        "bodega-rosa", "cust_a", {"amount_cents": 4000}, {"payment_id": "p1", "amount_cents": 500}, NOW, "sid"
    )
    assert cid.startswith("receipt#cust_a#20261120180000-")
    case = s.get("bodega-rosa", cid)
    assert case["claim"] == "receipt_mismatch" and case["status"] == "open" and case["urgent"] is False
    assert case["evidence"] == {
        "receipt": {"amount_cents": 4000},
        "closest": {"payment_id": "p1", "amount_cents": 500},
    }
    assert s.get("bodega-rosa", "payer#cust_a")["claim"] == "payment_missing"  # the other card is untouched


def test_two_receipts_in_the_same_second_are_two_cases(cases_table):
    s = CaseStore(cases_table)
    a = s.open_receipt_case("bodega-rosa", "cust_a", {"amount_cents": 1}, None, NOW, "sid")
    b = s.open_receipt_case("bodega-rosa", "cust_a", {"amount_cents": 2}, None, NOW, "sid")
    assert a != b and len(s.list("bodega-rosa")) == 2
