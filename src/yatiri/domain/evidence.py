"""What evaluate_refund looked at, for the trace and the owner. Pure; mirrors the rules, never decides."""

from collections.abc import Sequence
from datetime import datetime, timedelta

from yatiri.domain.linking import link_payment
from yatiri.domain.models import Order, Payment, RefundDecision, ShopConfig


def refund_evidence(
    claim: str,
    payment_id: str | None,
    payer_token: str,
    payments: Sequence[Payment],
    orders: Sequence[Order],
    refunded: frozenset[str],
    config: ShopConfig,
    now: datetime,
    decision: RefundDecision,
) -> dict:
    mine = [p for p in payments if p.payer_token == payer_token and p.shop_id == config.shop_id]
    p = next((x for x in mine if x.payment_id == payment_id), None)
    if claim == "payment_missing" or p is None:  # same short-circuits, in the same order, as evaluate_refund
        return {"payment": None, "rule": decision.reason_code}
    age = now - p.received_at
    out: dict = {
        "payment": {
            "id": p.payment_id,
            "amount_cents": p.amount_cents,
            "received_at": p.received_at.isoformat(),
            "age_hours": round(age.total_seconds() / 3600, 1),
        },
        "refunded_before": p.payment_id in refunded,
        "rule": decision.reason_code,
    }
    if out["refunded_before"]:
        return out
    out["window"] = {
        "age_days": age.days,
        "limit_days": config.refund_window_days,
        "ok": age <= timedelta(days=config.refund_window_days),
    }
    if not out["window"]["ok"]:
        return out
    link = link_payment(p, orders, config, match="under" if claim == "overpaid" else "exact")
    o = link.order
    out["link"] = {
        "kind": link.kind,
        "order_id": o.order_id if o else None,
        "order_total_cents": o.total_cents if o else None,
        "order_status": o.status if o else None,
        "channel": o.channel if o else None,
    }
    out["twin"] = _twin(claim, p, mine, orders, refunded, config)
    out["cap"] = {
        "amount_cents": decision.amount_cents,
        "auto_cap_cents": config.auto_cap_cents,
        "ok": decision.amount_cents <= config.auto_cap_cents,
    }
    return out


def _twin(claim, p, mine, orders, refunded, config) -> dict | None:
    """The same-amount payment the rules weigh: for paid_twice, an unrefunded twin that paid an order."""
    window = timedelta(minutes=config.duplicate_window_min)
    near = sorted(
        (
            q
            for q in mine
            if q.payment_id != p.payment_id
            and q.amount_cents == p.amount_cents
            and abs(q.received_at - p.received_at) <= window
        ),
        key=lambda q: abs(q.received_at - p.received_at),
    )
    if claim == "paid_twice":
        near = [q for q in near if q.payment_id not in refunded]
        linked = [q for q in near if link_payment(q, orders, config).kind in ("explicit", "inferred")]
        near = linked or near
    if not near:
        return None
    q = near[0]
    return {
        "payment_id": q.payment_id,
        "minutes_apart": int(abs(q.received_at - p.received_at).total_seconds() // 60),
    }


def customer_view(evidence: dict) -> dict:
    """Evidence safe for the customer's session trace: an inferred or ambiguous match may be another person's sale."""
    link = evidence.get("link")
    if link and link["kind"] in ("inferred", "ambiguous"):
        return {**evidence, "link": {"kind": link["kind"]}}
    return evidence
