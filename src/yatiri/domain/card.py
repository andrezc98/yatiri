"""Confirmation card: built in code; its hash binds the customer's 'sí' to exactly this refund."""

import hashlib
import json

from yatiri.domain.models import RefundDecision

_REASON_TEXT = {
    "paid_twice": "Pago duplicado",
    "overpaid": "Pagaste de más",
    "order_cancelled": "Pedido cancelado por la tienda",
    "sent_by_mistake": "Pago enviado por error",
}


def card_hash(decision: RefundDecision, session_id: str) -> str:
    payload = {
        "outcome": decision.outcome,
        "reason_code": decision.reason_code,
        "amount_cents": decision.amount_cents,
        "payment_id": decision.payment_id,
        "payer_token": decision.payer_token,
        "session_id": session_id,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def soles(cents: int) -> str:
    return f"S/ {cents // 100:,}.{cents % 100:02d}"


def render_card(decision: RefundDecision) -> dict:
    return {
        "title": "Confirma tu devolución",
        "amount_text": soles(decision.amount_cents),
        "payment_id": decision.payment_id,
        "reason_text": _REASON_TEXT.get(decision.reason_code, decision.reason_code),
    }
