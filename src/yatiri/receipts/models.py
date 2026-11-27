"""What a receipt image claims, as typed fields. Read from an image by a model, so treated as untrusted input.

Standard library only: the tools Lambda ships src/ without third-party packages.
"""

from dataclasses import asdict, dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class ReceiptFields:
    amount_cents: int | None = None
    paid_at: datetime | None = None
    paid_on: date | None = None  # the receipt shows a date but no time
    operation_code: str | None = None
    payee_name: str | None = None

    @classmethod
    def parse(cls, d: dict) -> "ReceiptFields":
        """Validate untrusted input; raises ValueError on anything off."""
        if not isinstance(d, dict):
            raise ValueError("fields must be an object")  # noqa: TRY004 - one error type for all untrusted input
        amount = d.get("amount_cents")
        if amount is not None and (type(amount) is not int or amount <= 0):
            raise ValueError("amount_cents must be a positive integer")
        paid_at = d.get("paid_at")
        if paid_at is not None:
            paid_at = paid_at if isinstance(paid_at, datetime) else datetime.fromisoformat(str(paid_at))
            if paid_at.utcoffset() is None:
                raise ValueError("paid_at needs a timezone")
        paid_on = d.get("paid_on")
        if paid_on is not None and not isinstance(paid_on, date):
            paid_on = date.fromisoformat(str(paid_on))
        return cls(
            amount, paid_at, paid_on, _text(d.get("operation_code"), 40), _text(d.get("payee_name"), 80)
        )

    def to_dict(self) -> dict:
        """JSON-ready, without empty fields."""
        return {
            k: v.isoformat() if isinstance(v, (date, datetime)) else v
            for k, v in asdict(self).items()
            if v is not None
        }

    def is_empty(self) -> bool:
        return not self.to_dict()


def _text(v, limit: int) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > limit:
        raise ValueError(f"text field must be a string of at most {limit} characters")
    return v
