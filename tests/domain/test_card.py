from dataclasses import replace

from yatiri.domain.card import card_hash, render_card
from yatiri.domain.models import RefundDecision

D = RefundDecision("auto_refund", "overpaid", 2000, "p1", "cust_a", False)


def test_same_inputs_same_hash():
    assert card_hash(D, "sess1") == card_hash(D, "sess1")
    assert len(card_hash(D, "sess1")) == 16


def test_amount_change_changes_hash():
    assert card_hash(replace(D, amount_cents=2001), "sess1") != card_hash(D, "sess1")


def test_session_change_changes_hash():
    assert card_hash(D, "sess2") != card_hash(D, "sess1")


def test_render_card_amount_text():
    card = render_card(D)
    assert card["amount_text"] == "S/ 20.00"
    assert card["payment_id"] == "p1"
    assert set(card) == {"title", "amount_text", "payment_id", "reason_text"}


def test_render_card_thousands():
    assert render_card(replace(D, amount_cents=123456))["amount_text"] == "S/ 1,234.56"
