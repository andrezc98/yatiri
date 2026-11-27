"""Domain types. Money is integer céntimos; datetimes are timezone-aware."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Channel = Literal["in_store", "online"]
OrderStatus = Literal["open", "paid", "cancelled"]
ClaimReason = Literal[
    "paid_twice", "overpaid", "order_cancelled", "sent_by_mistake", "not_received", "payment_missing"
]
Outcome = Literal["auto_refund", "handoff", "refuse"]


def _aware(dt: datetime, field: str) -> None:
    if dt.tzinfo is None:
        raise ValueError(f"{field} must be timezone-aware")


@dataclass(frozen=True)
class Payment:
    payment_id: str
    shop_id: str
    payer_token: str
    amount_cents: int
    received_at: datetime
    message: str
    order_ref: str | None

    def __post_init__(self) -> None:
        if self.amount_cents <= 0:
            raise ValueError("amount_cents must be positive")
        _aware(self.received_at, "received_at")


@dataclass(frozen=True)
class Order:
    order_id: str
    shop_id: str
    payer_token: str | None
    channel: Channel
    total_cents: int
    created_at: datetime
    status: OrderStatus
    payment_id: str | None

    def __post_init__(self) -> None:
        _aware(self.created_at, "created_at")


@dataclass(frozen=True)
class ShopConfig:
    shop_id: str
    auto_cap_cents: int = 5000
    urgent_cents: int = 20000
    refund_window_days: int = 7
    duplicate_window_min: int = 10
    instore_match_window_min: int = 5
    daily_auto_cap_cents: int = 30000
    in_store: bool = True  # False only for online-only shops


@dataclass(frozen=True)
class RefundDecision:
    outcome: Outcome
    reason_code: str
    amount_cents: int
    payment_id: str | None
    payer_token: str
    urgent: bool
