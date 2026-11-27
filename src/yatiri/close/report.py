"""The owner's end-of-day close: pure aggregation over what the stores already hold. No model, no writes."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from yatiri.domain.card import soles

LIMA = ZoneInfo("America/Lima")


def _lima_day(iso: str | None) -> date | None:
    return datetime.fromisoformat(iso).astimezone(LIMA).date() if iso else None


def close_report(
    shop_id: str,
    shop_name: str,
    day: date,
    audit_items: list[dict],
    open_cases: list[dict],
    decided: list[dict],
    counts: dict,
) -> dict:
    paid = sorted(
        (
            {
                "payout_id": a.get("payout_id"),
                "payment_id": a["payment_id"],
                "amount_cents": int(a["amount_cents"]),
                "approver": a.get("approved_by"),
                "at": a["at"],
            }
            for a in audit_items
            if a.get("result") == "paid" and _lima_day(a.get("at")) == day and a.get("shop_id") == shop_id
        ),
        key=lambda p: p["at"],
    )
    waiting = sorted(open_cases, key=lambda c: not c.get("urgent"))
    decided_today = [c for c in decided if _lima_day(c.get("resolved_at")) == day]
    flagged = sum(
        1
        for c in open_cases + decided
        if c["case_id"].startswith("receipt#") and _lima_day(c.get("opened_at")) == day
    )
    total = sum(p["amount_cents"] for p in paid)
    auto = sum(1 for p in paid if p["approver"] == "agent")
    urgent = sum(1 for c in waiting if c.get("urgent"))
    refused = int(counts.get("refused", 0)) + int(counts.get("injection", 0))
    lines = [
        f"Cierre del {day.strftime('%d/%m/%Y')} en {shop_name}",
        (
            f"Devuelto: {soles(total)} en {len(paid)} devolu{'ción' if len(paid) == 1 else 'ciones'} ({auto} automática{'s' if auto != 1 else ''}, "
            f"{len(paid) - auto} aprobada{'s' if len(paid) - auto != 1 else ''} por ti)"
        ),
        f"Casos esperando: {len(waiting)} ({urgent} urgente{'s' if urgent != 1 else ''})",
        f"Intentos rechazados: {refused}",
        f"Comprobantes sin pago que coincida: {flagged}",
    ]
    return {
        "paid": paid,
        "paid_total_cents": total,
        "open_cases": waiting,
        "decided_today": decided_today,
        "refused": int(counts.get("refused", 0)),
        "injection": int(counts.get("injection", 0)),
        "receipts_flagged": flagged,
        "message": "\n".join(lines),
    }
