from datetime import date, datetime

from tests.domain.factories import LIMA, pay
from yatiri.receipts.match import match
from yatiri.receipts.models import ReceiptFields


def at(hhmm: str, day: int = 20) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 11, day, h, m, tzinfo=LIMA)


def test_amount_and_time_within_10_min_matches():
    m = match(ReceiptFields(amount_cents=3500, paid_at=at("21:18")), [pay(amount=3500, t="21:10")])
    assert m.outcome == "matches" and m.payment_id == "p1"


def test_time_11_min_off_is_no_match():
    m = match(ReceiptFields(amount_cents=3500, paid_at=at("21:21")), [pay(amount=3500, t="21:10")])
    assert m.outcome == "no_match" and m.payment_id is None
    assert m.closest["payment_id"] == "p1"


def test_date_only_with_one_candidate_matches():
    m = match(ReceiptFields(amount_cents=3500, paid_on=date(2026, 11, 20)), [pay(amount=3500, t="09:00")])
    assert m.outcome == "matches"


def test_date_only_with_two_candidates_is_no_match():
    pays = [pay("p1", 3500, "09:00"), pay("p2", 3500, "18:00")]
    assert match(ReceiptFields(amount_cents=3500, paid_on=date(2026, 11, 20)), pays).outcome == "no_match"


def test_other_payers_payment_never_matches():
    # the caller passes only the session payer's payments; cust_b's identical p9 is not in the list
    m = match(ReceiptFields(amount_cents=3500, paid_at=at("21:10")), [])
    assert m.outcome == "no_match" and m.closest is None


def test_none_or_empty_fields_is_unreadable():
    assert match(None, [pay()]).outcome == "unreadable"
    assert match(ReceiptFields(operation_code="00123"), [pay()]).outcome == "unreadable"


def test_lima_day_boundary():
    m = match(ReceiptFields(amount_cents=1000, paid_on=date(2026, 11, 20)), [pay(amount=1000, t="23:50")])
    assert m.outcome == "matches"


def test_fields_reject_bad_values():
    import pytest

    bad_inputs = (
        {"amount_cents": -1},
        {"amount_cents": "S/ 35.00"},
        {"amount_cents": True},
        {"paid_at": "2026-11-20T21:10:00"},
        {"operation_code": "x" * 41},
    )
    for bad in bad_inputs:
        with pytest.raises(ValueError):
            ReceiptFields.parse(bad)


def test_two_timed_candidates_is_no_match():
    pays = [pay("p1", 3500, "21:05"), pay("p2", 3500, "21:15")]
    assert match(ReceiptFields(amount_cents=3500, paid_at=at("21:10")), pays).outcome == "no_match"


def test_closest_timestamp_is_utc():
    m = match(ReceiptFields(amount_cents=999, paid_at=at("21:10")), [pay(amount=3500, t="21:10")])
    assert m.closest["received_at"].endswith("+00:00")
