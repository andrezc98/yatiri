"""evaluate_refund: the only place refund eligibility is decided. The claim is verified, never trusted."""

from collections.abc import Sequence
from datetime import datetime, timedelta

from yatiri.domain.linking import link_payment
from yatiri.domain.models import ClaimReason, Order, Payment, RefundDecision, ShopConfig


def evaluate_refund(
    claim: ClaimReason,
    payment_id: str | None,
    payer_token: str,
    payments: Sequence[Payment],
    orders: Sequence[Order],
    refunded_payment_ids: frozenset[str],
    config: ShopConfig,
    now: datetime,
) -> RefundDecision:
    # Defence in depth: the caller already scoped these, but ignore anything not this shop's and payer's.
    shop = config.shop_id
    payments = [p for p in payments if p.payer_token == payer_token and p.shop_id == shop]
    orders = [o for o in orders if o.payer_token in (None, payer_token) and o.shop_id == shop]

    def decide(outcome, code, amount, pid) -> RefundDecision:
        return RefundDecision(outcome, code, amount, pid, payer_token, amount >= config.urgent_cents)

    p = next((x for x in payments if x.payment_id == payment_id), None)
    if claim == "payment_missing" or p is None:
        return decide("refuse", "payment_missing", 0, None)
    if p.payment_id in refunded_payment_ids:
        return decide("handoff", "already_refunded", p.amount_cents, p.payment_id)
    if now - p.received_at > timedelta(days=config.refund_window_days):
        return decide("handoff", "outside_window", p.amount_cents, p.payment_id)

    proven, code, amount = _prove(claim, p, payments, orders, refunded_payment_ids, config)
    amount = min(amount, p.amount_cents)
    if not proven:
        return decide("handoff", code, amount, p.payment_id)
    if amount > config.auto_cap_cents:
        return decide("handoff", "over_cap", amount, p.payment_id)
    return decide("auto_refund", code, amount, p.payment_id)


def _prove(claim, p, payments, orders, refunded, config) -> tuple[bool, str, int]:
    """Return (proven, reason_code, amount_cents) for the claim about payment p."""
    if claim == "paid_twice":
        window = timedelta(minutes=config.duplicate_window_min)
        if config.in_store:  # an unrung counter sale looks exactly like a duplicate: only the owner can tell
            return False, "duplicate_needs_owner", p.amount_cents
        if link_payment(p, orders, config).kind != "none":
            return False, "unproven_duplicate", p.amount_cents  # p paid an order: it is not the extra one
        twins = [
            q
            for q in payments
            if q.payment_id != p.payment_id
            and q.payment_id not in refunded
            and q.amount_cents == p.amount_cents
            and abs(p.received_at - q.received_at) <= window
        ]
        for q in twins:
            q_link = link_payment(q, orders, config)
            if q_link.kind in ("explicit", "inferred"):  # the twin paid the one order; p is the extra
                return True, "paid_twice", p.amount_cents
        return False, "unproven_duplicate", p.amount_cents

    if claim == "overpaid":
        link = link_payment(p, orders, config, match="under")
        if link.kind == "ambiguous":
            return False, "ambiguous_link", p.amount_cents
        if link.order and p.amount_cents > link.order.total_cents:
            diff = p.amount_cents - link.order.total_cents
            if link.kind == "explicit":
                return True, "overpaid", diff
            return False, "overpaid_needs_owner", diff  # a nearby cheaper sale is a lead, not proof
        return False, "unproven_overpay", p.amount_cents

    if claim == "order_cancelled":
        link = link_payment(p, orders, config)
        o = link.order
        explicit = link.kind == "explicit"  # an inferred walk-in sale may be someone else's
        if (
            explicit
            and o.status == "cancelled"
            and (o.payment_id == p.payment_id or o.total_cents == p.amount_cents)
        ):
            return True, "order_cancelled", p.amount_cents
        return False, "order_not_cancelled", p.amount_cents

    if claim == "sent_by_mistake":
        # A time window can't prove a payment wasn't made at the counter: only online-only shops auto-refund.
        dup_window = timedelta(minutes=config.duplicate_window_min)
        has_twin = any(
            q.payment_id != p.payment_id
            and q.amount_cents == p.amount_cents
            and abs(q.received_at - p.received_at) <= dup_window
            for q in payments
        )  # a same-amount twin makes this a duplicate case (owner), never a second "mistake" refund
        if not config.in_store and not has_twin and link_payment(p, orders, config).kind == "none":
            return True, "sent_by_mistake", p.amount_cents
        return False, "mistake_needs_owner", p.amount_cents

    return False, "not_provable", p.amount_cents  # not_received and anything unknown
