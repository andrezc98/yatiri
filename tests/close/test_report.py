from datetime import date

from yatiri.close.report import close_report

DAY = date(2026, 11, 20)


def audit(at, payment="p1", amount=1000, result="paid", shop="bodega-rosa", who="agent", payout="po_1"):
    return {
        "at": at,
        "result": result,
        "shop_id": shop,
        "payment_id": payment,
        "amount_cents": amount,
        "approved_by": who,
        "payout_id": payout,
    }


def report(**kw):
    args = {"audit_items": [], "open_cases": [], "decided": [], "counts": {"refused": 0, "injection": 0}}
    return close_report("bodega-rosa", "Bodega Rosa", DAY, **{**args, **kw})


def test_paid_counts_on_lima_day():
    r = report(
        audit_items=[audit("2026-11-21T04:30:00+00:00"), audit("2026-11-21T05:30:00+00:00", payout="po_2")]
    )
    assert [p["payout_id"] for p in r["paid"]] == ["po_1"] and r["paid_total_cents"] == 1000


def test_only_paid_results_and_this_shop():
    items = [
        audit("2026-11-20T15:00:00+00:00", result="rejected"),
        audit("2026-11-20T15:00:00+00:00", shop="sabor-online"),
    ]
    assert report(audit_items=items)["paid"] == []


def test_open_cases_urgent_first():
    cases = [{"case_id": "a", "urgent": False}, {"case_id": "b", "urgent": True}]
    assert [c["case_id"] for c in report(open_cases=cases)["open_cases"]] == ["b", "a"]


def test_receipts_flagged_counts_receipt_cases_opened_that_day():
    cases = [
        {"case_id": "receipt#cust_a#20261120100000-aa", "opened_at": "2026-11-20T15:00:00+00:00"},
        {"case_id": "receipt#cust_a#20261119100000-bb", "opened_at": "2026-11-19T15:00:00+00:00"},
        {"case_id": "pay#p1", "opened_at": "2026-11-20T15:00:00+00:00"},
    ]
    assert report(open_cases=cases)["receipts_flagged"] == 1


def test_decided_today_by_lima_day():
    decided = [
        {"case_id": "pay#p1", "status": "approved", "resolved_at": "2026-11-20T20:00:00+00:00"},
        {"case_id": "pay#p2", "status": "rejected", "resolved_at": "2026-11-19T20:00:00+00:00"},
    ]
    assert [c["case_id"] for c in report(decided=decided)["decided_today"]] == ["pay#p1"]


def test_message_text():
    r = report(
        audit_items=[
            audit("2026-11-20T15:00:00+00:00", amount=1000),
            audit("2026-11-20T16:00:00+00:00", amount=2500, who="owner", payout="po_2"),
        ],
        open_cases=[{"case_id": "pay#p6", "urgent": True}],
        counts={"refused": 2, "injection": 1},
    )
    lines = r["message"].splitlines()
    assert lines[0] == "Cierre del 20/11/2026 en Bodega Rosa"
    assert "Devuelto: S/ 35.00 en 2 devoluciones (1 automática, 1 aprobada por ti)" in lines
    assert "Casos esperando: 1 (1 urgente)" in lines
    assert "Intentos rechazados: 3" in lines


def test_message_singular():
    r = report(audit_items=[audit("2026-11-20T15:00:00+00:00")])
    assert (
        "Devuelto: S/ 10.00 en 1 devolución (1 automática, 0 aprobadas por ti)" in r["message"].splitlines()
    )
