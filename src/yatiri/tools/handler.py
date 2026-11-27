"""Gateway Lambda target: the agent's five tools.

Shop and payer come ONLY from the session record, found by the harness session id that the Gateway forwards in
the `baggage` header. Tool inputs never carry them. The model never sees ledger free text (payment messages).
"""

import json
import os
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from functools import cache
from zoneinfo import ZoneInfo

from yatiri.cases.store import CaseStore
from yatiri.domain.card import card_hash, render_card, soles
from yatiri.domain.evidence import customer_view, refund_evidence
from yatiri.domain.linking import link_payment
from yatiri.domain.refund_rules import evaluate_refund
from yatiri.pagos.service import PayoutResult
from yatiri.policies import policy_for
from yatiri.receipts.match import match
from yatiri.receipts.models import ReceiptFields
from yatiri.session.baggage import session_id_from_baggage
from yatiri.session.store import SessionStore
from yatiri.store.ledger import Ledger
from yatiri.trace.aws import invocation
from yatiri.trace.store import TraceStore

LIMA = ZoneInfo("America/Lima")
TARGET_PREFIX = "yatiri___"
CLAIMS = {"paid_twice", "overpaid", "order_cancelled", "sent_by_mistake", "not_received", "payment_missing"}


def parse_invocation(custom: dict) -> tuple[str, str | None]:
    """(tool name without the target prefix, harness session id from baggage) from the Lambda client context."""
    name = (custom or {}).get("bedrockAgentCoreToolName", "")
    headers = (custom or {}).get("bedrockAgentCorePropagatedHeaders") or {}
    if isinstance(headers, str):
        headers = json.loads(headers)
    return name.removeprefix(TARGET_PREFIX), session_id_from_baggage(headers.get("baggage"))


class Refunds:
    """Which payments Pagos API has already refunded (read-only view of its table)."""

    def __init__(self, pagos_table):
        self.table = pagos_table

    def refunded(self, shop_id: str, payment_ids: list[str]) -> frozenset[str]:
        out = set()
        for pid in payment_ids:
            if self.table.get_item(Key={"pk": f"payout#{shop_id}#{pid}"}).get("Item"):
                out.add(pid)
        return frozenset(out)


def _rejected(reason: str) -> dict:
    return asdict(PayoutResult("rejected", None, reason))


class Tools:
    def __init__(
        self,
        sessions: SessionStore,
        trace: TraceStore,
        cases: CaseStore,
        ledger_for: Callable[[str], Ledger],
        refunds: Refunds,
        pagos,
        clock: Callable[[], datetime],
    ):
        self.sessions, self.trace, self.cases = sessions, trace, cases
        self.ledger_for, self.refunds, self.pagos, self.clock = ledger_for, refunds, pagos, clock

    def call(self, name: str, args: dict, session_id: str | None) -> dict:
        session = self.sessions.get(session_id) if session_id else None
        if session is None:
            return {"error": "unknown_session"}
        fn = {
            "lookup_my_payments": self._lookup_payments,
            "lookup_my_orders": self._lookup_orders,
            "check_refund": self._check_refund,
            "request_payout": self._request_payout,
            "handoff_to_owner": self._handoff,
        }.get(name)
        if fn is None:
            return {"error": "unknown_tool"}
        return fn(session, args or {})

    def receipt_match(self, session_id: str, fields: dict) -> dict:
        """Direct invoke from the channel adapter only (not a Gateway tool): this payer's payments vs a receipt."""
        session = self.sessions.get(session_id) if session_id else None
        if session is None:
            return {"error": "unknown_session"}
        try:
            parsed = ReceiptFields.parse(fields)
        except ValueError:
            parsed = None
        payments = self.ledger_for(session.shop_id).payments_for(session.shop_id, session.payer_token)
        return asdict(match(parsed, payments))

    # --- context shared by the tools (always this session's shop and payer) ---
    def _context(self, session):
        ledger = self.ledger_for(session.shop_id)
        cfg = ledger.config(session.shop_id)
        payments = ledger.payments_for(session.shop_id, session.payer_token)
        orders = ledger.orders_context(session.shop_id, session.payer_token, cfg.instore_match_window_min)
        return cfg, payments, orders

    def _decide(self, session, claim: str, payment_id: str, with_evidence: bool = False):
        cfg, payments, orders = self._context(session)
        refunded = self.refunds.refunded(session.shop_id, [p.payment_id for p in payments])
        args = (claim, payment_id, session.payer_token, payments, orders, refunded, cfg, self.clock())
        d = evaluate_refund(*args)
        return (d, refund_evidence(*args, d)) if with_evidence else d

    @staticmethod
    def _aws_calls(shop_id: str) -> dict | None:
        """The tenant-scoped ledger reads behind a decision (STS session tag + DynamoDB key), for the AWS trace."""
        role, table = os.environ.get("TENANT_ROLE_ARN"), os.environ.get("LEDGER_TABLE")
        if not (role and table):
            return None
        return {
            "calls": [
                {
                    "service": "STS",
                    "op": "AssumeRole (tagged session, cached up to 10 min)",
                    "role": role,
                    "session": f"shop-{shop_id}",
                    "tags": {"shop_id": shop_id},
                },
                {
                    "service": "DynamoDB",
                    "op": "GetItem + Query (config, payments, orders)",
                    "table": table,
                    "key": f"pk={shop_id}",
                },
            ]
        }

    def _lookup_payments(self, session, args: dict) -> dict:
        cfg, payments, orders = self._context(session)
        rows = [
            {
                "payment_id": p.payment_id,
                "amount_cents": p.amount_cents,
                "amount_text": soles(p.amount_cents),
                "received_at_lima": p.received_at.astimezone(LIMA).isoformat(timespec="minutes"),
                "linked": link_payment(p, orders, cfg).kind in ("explicit", "inferred"),
            }
            for p in sorted(payments, key=lambda p: p.received_at, reverse=True)
        ]  # deliberately no `message`: customer-controlled free text never reaches the model
        return {"payments": rows}

    def _lookup_orders(self, session, args: dict) -> dict:
        _, _, orders = self._context(session)
        mine = [o for o in orders if o.payer_token == session.payer_token]
        return {
            "orders": [
                {
                    "order_id": o.order_id,
                    "channel": o.channel,
                    "total_cents": o.total_cents,
                    "status": o.status,
                    "created_at_lima": o.created_at.astimezone(LIMA).isoformat(timespec="minutes"),
                }
                for o in mine
            ]
        }

    def _check_refund(self, session, args: dict) -> dict:
        claim, payment_id = args.get("claim"), args.get("payment_id")
        if claim not in CLAIMS or not isinstance(payment_id, str):
            return {"error": "invalid_input"}
        now = self.clock()
        d, evidence = self._decide(session, claim, payment_id, with_evidence=True)
        detail = {
            "claim": claim,
            **asdict(d),
            "evidence": customer_view(evidence),  # the case keeps the full evidence for the owner
            "cedar": policy_for("check_refund"),
        }
        self.trace.add(
            session.session_id, "rules", d.outcome, detail, now, aws=self._aws_calls(session.shop_id)
        )
        if d.outcome == "auto_refund":
            h = card_hash(d, session.session_id)
            self.sessions.set_pending(session.session_id, h, d.amount_cents, d.payment_id, claim)
            return {
                "outcome": d.outcome,
                "reason_code": d.reason_code,
                "amount_cents": d.amount_cents,
                "card": render_card(d),
                "card_hash": h,
            }
        if d.outcome == "handoff":
            case_id = self.cases.open_or_update(
                session.shop_id,
                session.payer_token,
                d.payment_id,
                d,
                claim,
                f"(auto) {d.reason_code}",
                now,
                evidence=evidence,
                session_id=session.session_id,
            )
            return {"outcome": d.outcome, "reason_code": d.reason_code, "case_id": case_id}
        self.sessions.strike(session.shop_id, session.payer_token, "refused", now)
        return {"outcome": d.outcome, "reason_code": d.reason_code}

    def _request_payout(self, session, args: dict) -> dict:
        h, amount = args.get("card_hash"), args.get("amount_cents")
        now = self.clock()
        if not session.pending_card_hash or not session.confirmed_hash or h != session.confirmed_hash:
            return self._payout_trace(session, _rejected("not_confirmed"), now)
        if amount != session.pending_amount_cents:
            return self._payout_trace(session, _rejected("amount_mismatch"), now)
        d = self._decide(session, session.pending_claim or "", session.pending_payment_id or "")
        if d.outcome != "auto_refund" or card_hash(d, session.session_id) != h:
            return self._payout_trace(session, _rejected("decision_changed"), now)
        if not self.sessions.consume_confirmation(session.session_id, h):  # one confirmation, one payout
            return self._payout_trace(session, _rejected("not_confirmed"), now)
        result = self.pagos.payout(
            f"{session.session_id}:{h}", session.shop_id, d.payment_id, session.payer_token, d.amount_cents
        )
        return self._payout_trace(session, asdict(result), now)

    def _payout_trace(self, session, result: dict, now: datetime) -> dict:
        detail = {**result, "cedar": policy_for("request_payout")}
        self.trace.add(session.session_id, "pagos", result["status"], detail, now)
        return {
            k: v for k, v in result.items() if k != "meta"
        }  # the model gets the outcome, the trace the receipt

    def _handoff(self, session, args: dict) -> dict:
        summary = str(args.get("summary", ""))[:500]
        pid = args.get("payment_id")
        _, payments, _ = self._context(session)
        if pid not in {p.payment_id for p in payments}:
            pid = None  # never open a case on someone else's payment
        case_id = self.cases.open_or_update(
            session.shop_id,
            session.payer_token,
            pid,
            None,
            "handoff",
            summary,
            self.clock(),
            session_id=session.session_id,
        )
        detail = {"case_id": case_id, "cedar": policy_for("handoff_to_owner")}
        self.trace.add(session.session_id, "card", "handoff", detail, self.clock())
        return {"case_id": case_id}


@cache
def _tools() -> Tools:
    import boto3

    from yatiri.pagos.client import PagosClient
    from yatiri.store.tenant import tenant_ledger

    ddb = boto3.resource("dynamodb")
    key = boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["PAGOS_AGENT_SECRET_ARN"])
    return Tools(
        SessionStore(ddb.Table(os.environ["SESSIONS_TABLE"])),
        TraceStore(ddb.Table(os.environ["TRACE_TABLE"])),
        CaseStore(ddb.Table(os.environ["CASES_TABLE"])),
        tenant_ledger,
        Refunds(ddb.Table(os.environ["PAGOS_TABLE"])),
        PagosClient(os.environ["PAGOS_URL"], key["SecretString"].encode()),
        clock=lambda: datetime.now(UTC),
    )


def handler(event, context):
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    # direct invoke by the BFF only: a Gateway call (tool name in the client context) never takes this branch, even
    # if the model put "action" in a tool input
    if (
        not custom.get("bedrockAgentCoreToolName")
        and isinstance(event, dict)
        and event.get("action") == "receipt_match"
    ):
        return _tools().receipt_match(event.get("session_id", ""), event.get("fields") or {})
    name, session_id = parse_invocation(custom)
    with invocation(context):
        return _tools().call(name, event if isinstance(event, dict) else {}, session_id)
