"""Link a payment to the order it paid for. Code decides; the model never does."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from yatiri.domain.models import Order, Payment, ShopConfig


@dataclass(frozen=True)
class Link:
    kind: Literal["explicit", "inferred", "none", "ambiguous"]
    order: Order | None


def link_payment(
    payment: Payment,
    orders: Sequence[Order],
    config: ShopConfig,
    match: Literal["exact", "under"] = "exact",
) -> Link:
    """`exact`: in-store sale with the same amount. `under`: in-store sale cheaper than the payment (overpaid).

    An order already tied to a *different* payment is never linked to this one, explicitly or by inference.
    """
    ours = [
        o for o in orders if o.shop_id == payment.shop_id and o.payer_token in (None, payment.payer_token)
    ]
    unclaimed = [o for o in ours if o.payment_id in (None, payment.payment_id)]
    for o in ours:  # the order's own record of its payment wins over the payment's free-text reference
        if o.payment_id == payment.payment_id:
            return Link("explicit", o)
    for o in unclaimed:  # a customer-typed ref only counts for this payer's own online order
        if (
            payment.order_ref
            and o.order_id == payment.order_ref
            and o.channel == "online"
            and o.payer_token == payment.payer_token
        ):
            return Link("explicit", o)
    window = timedelta(minutes=config.instore_match_window_min)
    nearby = [
        o for o in unclaimed if o.channel == "in_store" and abs(o.created_at - payment.received_at) <= window
    ]
    exact = [o for o in nearby if o.total_cents == payment.amount_cents]
    if match == "under" and exact:  # an exact-price sale explains the payment; no proof of overpaying
        return Link("ambiguous", None)
    matches = exact if match == "exact" else [o for o in nearby if o.total_cents < payment.amount_cents]
    if len(matches) == 1:
        return Link("inferred", matches[0])
    if len(matches) > 1:
        return Link("ambiguous", None)
    return Link("none", None)
