"""Does a receipt correspond to one of THIS payer's ledger payments? Pure: no AWS, no model."""

from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from yatiri.domain.models import Payment
from yatiri.receipts.models import ReceiptFields

LIMA = ZoneInfo("America/Lima")
WINDOW = timedelta(minutes=10)


@dataclass(frozen=True)
class Match:
    outcome: Literal["matches", "no_match", "unreadable"]
    payment_id: str | None = None
    closest: dict | None = None  # the payer's payment nearest in amount, shown to the owner on a no_match


def match(fields: ReceiptFields | None, payments: list[Payment]) -> Match:
    """`payments` must be the session payer's own payments; another payer's payment can never match."""
    if fields is None or fields.amount_cents is None or (fields.paid_at is None and fields.paid_on is None):
        return Match("unreadable")
    same = [p for p in payments if p.amount_cents == fields.amount_cents]
    if fields.paid_at is not None:
        hits = [p for p in same if abs(p.received_at - fields.paid_at) <= WINDOW]
    else:
        hits = [p for p in same if p.received_at.astimezone(LIMA).date() == fields.paid_on]
    if len(hits) == 1:  # two candidates the receipt can't tell apart go to the owner
        return Match("matches", hits[0].payment_id)
    return Match("no_match", None, _closest(fields.amount_cents, payments))


def _closest(amount: int, payments: list[Payment]) -> dict | None:
    if not payments:
        return None
    p = min(payments, key=lambda p: abs(p.amount_cents - amount))
    return {
        "payment_id": p.payment_id,
        "amount_cents": p.amount_cents,
        "received_at": p.received_at.astimezone(UTC).isoformat(),
    }
