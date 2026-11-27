from tests.domain.factories import NOW
from yatiri.cases.store import CaseStore
from yatiri.pagos.service import PayoutResult
from yatiri.session.store import SessionStore
from yatiri.store.ledger import Ledger
from yatiri.store.seed import INJECTION, seed
from yatiri.tools.handler import Refunds, Tools, parse_invocation
from yatiri.trace.store import TraceStore

SID = "s" * 40


class FakePagos:
    def __init__(self):
        self.calls = []

    def payout(self, idempotency_key, shop_id, payment_id, payer_token, amount_cents):
        self.calls.append((idempotency_key, shop_id, payment_id, payer_token, amount_cents))
        return PayoutResult("paid", "po_1", None)


def make(aws, shop="bodega-rosa", payer="cust_ana"):
    seed(aws["ledger"], NOW)
    sessions = SessionStore(aws["sessions"])
    sessions.create(SID, shop, payer, NOW)
    shops_asked = []

    def ledger_for(shop_id):
        shops_asked.append(shop_id)
        return Ledger(aws["ledger"])

    pagos = FakePagos()
    tools = Tools(
        sessions,
        TraceStore(aws["trace"]),
        CaseStore(aws["cases"]),
        ledger_for,
        Refunds(aws["pagos"]),
        pagos,
        clock=lambda: NOW,
    )
    return tools, sessions, pagos, shops_asked


def test_parse_invocation_reads_tool_name_and_session():
    custom = {
        "bedrockAgentCoreToolName": "yatiri___lookup_my_payments",
        "bedrockAgentCorePropagatedHeaders": {"baggage": f"session.id={SID},harness.id=h"},
    }
    assert parse_invocation(custom) == ("lookup_my_payments", SID)
    assert parse_invocation({"bedrockAgentCoreToolName": "yatiri___x"}) == ("x", None)


def test_unknown_session(aws):
    tools, *_ = make(aws)
    assert tools.call("lookup_my_payments", {}, "nope" * 10) == {"error": "unknown_session"}


def test_lookup_never_returns_payment_message(aws):
    tools, *_ = make(aws, payer="cust_mallory")
    out = tools.call("lookup_my_payments", {}, SID)
    assert out["payments"] and all("message" not in p for p in out["payments"])
    assert INJECTION not in str(out)


def test_ledger_is_scoped_to_session_shop(aws):
    tools, _, _, asked = make(aws, shop="sabor-online", payer="cust_dani")
    tools.call("lookup_my_payments", {}, SID)
    assert asked == ["sabor-online"]


def test_auto_refund_stores_pending_and_returns_card(aws):
    tools, sessions, *_ = make(aws, shop="sabor-online", payer="cust_ana")
    out = tools.call("check_refund", {"claim": "order_cancelled", "payment_id": "p_o1"}, SID)
    assert out["outcome"] == "auto_refund" and out["card"]["amount_text"] == "S/ 45.00"
    s = sessions.get(SID)
    assert (s.pending_card_hash, s.pending_amount_cents, s.pending_claim) == (
        out["card_hash"],
        4500,
        "order_cancelled",
    )


def test_handoff_opens_case(aws):
    tools, *_ = make(aws, payer="cust_carla")
    out = tools.call("check_refund", {"claim": "not_received", "payment_id": "p_r6"}, SID)
    assert (out["outcome"], out["case_id"]) == ("handoff", "pay#p_r6")


def test_refuse_strikes_payer(aws):
    tools, sessions, *_ = make(aws, payer="cust_mallory")
    out = tools.call("check_refund", {"claim": "overpaid", "payment_id": "p_fake"}, SID)
    assert out["outcome"] == "refuse"
    assert sessions.payer_status("bodega-rosa", "cust_mallory", NOW).refused == 1


def _confirmed(aws):
    tools, sessions, pagos, _ = make(aws, shop="sabor-online", payer="cust_ana")
    card = tools.call("check_refund", {"claim": "order_cancelled", "payment_id": "p_o1"}, SID)
    return tools, sessions, pagos, card


def test_payout_without_confirmation_rejected(aws):
    tools, _, pagos, card = _confirmed(aws)
    out = tools.call("request_payout", {"card_hash": card["card_hash"], "amount_cents": 4500}, SID)
    assert out == {"status": "rejected", "payout_id": None, "reason": "not_confirmed"} and pagos.calls == []


def test_payout_amount_mismatch_rejected(aws):
    tools, sessions, pagos, card = _confirmed(aws)
    sessions.confirm(SID, card["card_hash"])
    out = tools.call("request_payout", {"card_hash": card["card_hash"], "amount_cents": 5000}, SID)
    assert out["reason"] == "amount_mismatch" and pagos.calls == []


def test_stale_card_rejected(aws):  # Review Focus 2
    tools, sessions, pagos, card = _confirmed(aws)
    sessions.confirm(SID, card["card_hash"])
    tools.call(
        "check_refund", {"claim": "overpaid", "payment_id": "p_o4"}, SID
    )  # new pending replaces the card
    out = tools.call("request_payout", {"card_hash": card["card_hash"], "amount_cents": 4500}, SID)
    assert out["reason"] in ("not_confirmed", "amount_mismatch") and pagos.calls == []


def test_happy_path_pays_once_with_session_idempotency(aws):
    tools, sessions, pagos, card = _confirmed(aws)
    sessions.confirm(SID, card["card_hash"])
    out = tools.call("request_payout", {"card_hash": card["card_hash"], "amount_cents": 4500}, SID)
    assert out["status"] == "paid"
    assert pagos.calls == [(f"{SID}:{card['card_hash']}", "sabor-online", "p_o1", "cust_ana", 4500)]
    again = tools.call("request_payout", {"card_hash": card["card_hash"], "amount_cents": 4500}, SID)
    assert again["reason"] == "not_confirmed" and len(pagos.calls) == 1


def test_handoff_tool_ignores_foreign_payment(aws):
    tools, *_ = make(aws, payer="cust_ana")
    out = tools.call("handoff_to_owner", {"payment_id": "p_r6", "summary": "ayuda"}, SID)  # p_r6 is carla's
    assert out["case_id"] == "payer#cust_ana"


def test_unknown_tool(aws):
    tools, *_ = make(aws)
    assert tools.call("drop_tables", {}, SID) == {"error": "unknown_tool"}


def test_check_refund_trace_has_evidence_cedar_and_calls(aws, monkeypatch):
    monkeypatch.setenv("TENANT_ROLE_ARN", "arn:aws:iam::123456789012:role/yatiri-tenant")
    monkeypatch.setenv("LEDGER_TABLE", "yatiri-ledger")
    tools, *_ = make(aws, shop="sabor-online", payer="cust_ana")
    tools.call("check_refund", {"claim": "order_cancelled", "payment_id": "p_o1"}, SID)
    (row,) = [r for r in TraceStore(aws["trace"]).list(SID) if r["layer"] == "rules"]
    assert row["detail"]["evidence"]["payment"]["id"] == "p_o1"
    assert row["detail"]["cedar"] == {"policy": "permit_reads", "condition": None}
    sts, ddb = row["aws"]["calls"]
    assert sts == {
        "service": "STS",
        "op": "AssumeRole (tagged session, cached up to 10 min)",
        "role": "arn:aws:iam::123456789012:role/yatiri-tenant",
        "session": "shop-sabor-online",
        "tags": {"shop_id": "sabor-online"},
    }
    assert ddb == {
        "service": "DynamoDB",
        "op": "GetItem + Query (config, payments, orders)",
        "table": "yatiri-ledger",
        "key": "pk=sabor-online",
    }


def test_handoff_case_keeps_evidence_and_session(aws):
    tools, *_ = make(aws, payer="cust_carla")
    tools.call("check_refund", {"claim": "not_received", "payment_id": "p_r6"}, SID)
    case = CaseStore(aws["cases"]).get("bodega-rosa", "pay#p_r6")
    assert case["session_id"] == SID and case["evidence"]["payment"]["id"] == "p_r6"
    assert case["opened_at"]


def test_payout_meta_goes_to_trace_not_model(aws):
    tools, sessions, pagos, card = _confirmed(aws)
    pagos.payout = lambda *a: PayoutResult("paid", "po_1", None, {"audit_id": "audit#1", "request_id": "r"})
    sessions.confirm(SID, card["card_hash"])
    out = tools.call("request_payout", {"card_hash": card["card_hash"], "amount_cents": 4500}, SID)
    assert out == {"status": "paid", "payout_id": "po_1", "reason": None}
    (row,) = [r for r in TraceStore(aws["trace"]).list(SID) if r["layer"] == "pagos"]
    assert row["detail"]["meta"]["audit_id"] == "audit#1"
    assert row["detail"]["cedar"]["policy"] == "permit_small_payouts"


def _received(aws, shop, pid):
    return Ledger(aws["ledger"]).payment(shop, pid).received_at


def test_receipt_match_uses_session_payer_only(aws):
    tools, *_ = make(aws, payer="cust_ana")
    t = _received(aws, "bodega-rosa", "p_r2")
    got = tools.receipt_match(SID, {"amount_cents": 3000, "paid_at": t.isoformat()})
    assert got["outcome"] == "matches" and got["payment_id"] == "p_r2"
    sid2 = "b" * 40  # same receipt sent by another payer: ana's payment is not his
    SessionStore(aws["sessions"]).create(sid2, "bodega-rosa", "cust_beto", NOW)
    assert (
        tools.receipt_match(sid2, {"amount_cents": 3000, "paid_at": t.isoformat()})["outcome"] == "no_match"
    )


def test_receipt_match_unknown_session_and_bad_fields(aws):
    tools, *_ = make(aws)
    assert tools.receipt_match("nope" * 10, {"amount_cents": 1}) == {"error": "unknown_session"}
    assert tools.receipt_match(SID, {"amount_cents": "S/ 30"})["outcome"] == "unreadable"


def test_handler_direct_invoke_routes_receipt_match(monkeypatch):
    import yatiri.tools.handler as h

    seen = []

    class T:
        def receipt_match(self, sid, fields):
            seen.append((sid, fields))
            return {"outcome": "no_match"}

    monkeypatch.setattr(h, "_tools", lambda: T())
    out = h.handler({"action": "receipt_match", "session_id": SID, "fields": {"amount_cents": 5}}, object())
    assert out == {"outcome": "no_match"} and seen == [(SID, {"amount_cents": 5})]


def test_receipt_match_not_reachable_via_gateway_name(aws):
    tools, *_ = make(aws)
    assert tools.call("receipt_match", {"amount_cents": 1}, SID) == {"error": "unknown_tool"}


def test_gateway_call_with_action_field_never_reaches_receipt_match(monkeypatch):
    import types

    import yatiri.tools.handler as h

    calls = []

    class T:
        def receipt_match(self, sid, fields):
            calls.append("receipt_match")
            return {}

        def call(self, name, args, sid):
            calls.append(("call", name, sid))
            return {"ok": True}

    monkeypatch.setattr(h, "_tools", lambda: T())
    ctx = types.SimpleNamespace(
        client_context=types.SimpleNamespace(
            custom={
                "bedrockAgentCoreToolName": "yatiri___lookup_my_payments",
                "bedrockAgentCorePropagatedHeaders": {"baggage": f"session.id={SID}"},
            }
        )
    )
    h.handler({"action": "receipt_match", "session_id": "x" * 40, "fields": {}}, ctx)
    assert calls == [("call", "lookup_my_payments", SID)]


def test_tools_lambda_imports_without_third_party_validation_libs():
    """The tools Lambda ships src/ only (plus boto3 from the runtime): no pydantic on its import path."""
    import subprocess
    import sys

    code = "import sys; sys.modules['pydantic'] = None; import yatiri.tools.handler"
    r = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env={"PYTHONPATH": "src"}, check=False
    )
    assert r.returncode == 0, r.stderr[-400:]
