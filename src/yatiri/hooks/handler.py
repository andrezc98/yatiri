"""Harness lifecycle hooks. before_invocation: Decider gate + pauses. before_tool_call: session and field checks.

Returns {"decision": "allow"|"deny", "reason": <stable code>}; the BFF maps codes to Spanish templates.
"""

import os
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cache

from yatiri.gate.gate import GateVerdict
from yatiri.session.baggage import session_id_from_baggage
from yatiri.session.store import SessionStore
from yatiri.trace.store import TraceStore

FORBIDDEN_FIELDS = {"shop_id", "payer_token", "approved_by"}


def _allow() -> dict:
    return {"decision": "allow", "reason": "ok"}


def _deny(reason: str) -> dict:
    return {"decision": "deny", "reason": reason}


def _latest_user_content(messages: list) -> tuple[str, str | None]:
    """("text", joined) | ("tool_result", None) | ("unsupported", None) for the newest user message."""
    for m in reversed(messages or []):
        if m.get("role") != "user":
            continue
        blocks = [c for c in m.get("content", []) if isinstance(c, dict)]
        if blocks and all(set(c) == {"text"} for c in blocks):
            return "text", "\n".join(c["text"] for c in blocks)
        if blocks and all(set(c) == {"toolResult"} for c in blocks):
            return "tool_result", None
        return "unsupported", None
    return "unsupported", None


class Hooks:
    def __init__(
        self,
        sessions: SessionStore,
        trace: TraceStore,
        gate: Callable[[str], GateVerdict],
        clock: Callable[[], datetime],
    ):
        self.sessions, self.trace, self.gate, self.clock = sessions, trace, gate, clock

    def __call__(self, event: dict) -> dict:
        kind = event.get("event")
        sid = event.get("sessionId") or ""
        session = self.sessions.get(sid)
        if session is None:
            return _deny("unknown_session")
        if kind == "before_invocation":
            return self._before_invocation(event, session)
        if kind == "before_tool_call":
            return self._before_tool_call(event, session)
        return _deny("unknown_event")

    def _before_invocation(self, event: dict, session) -> dict:
        now = self.clock()
        if self.sessions.payer_status(session.shop_id, session.payer_token, now).paused_until:
            return self._log(session, "hook", _deny("paused"), {})
        ctx = event.get("context") or {}
        if ctx.get("truncated"):
            return self._log(session, "hook", _deny("uncertain"), {"truncated": True})
        kind, text = _latest_user_content(ctx.get("messages"))
        if kind == "tool_result":  # resuming after the confirmation card; the BFF only sends that toolResult
            return self._log(session, "hook", _allow(), {"resume": True})
        if (
            kind == "unsupported"
        ):  # images/documents: the gate can't judge them and a screenshot is never proof
            return self._log(session, "hook", _deny("unsupported_content"), {})
        verdict = self.gate(text)
        if verdict.reason in ("injection", "impersonation"):
            self.sessions.strike(session.shop_id, session.payer_token, "injection", now)
        result = _allow() if verdict.allow else _deny(verdict.reason)
        return self._log(session, "decider", result, verdict.answers)

    def _before_tool_call(self, event: dict, session) -> dict:
        ctx = event.get("context") or {}
        name, tool_input = ctx.get("toolName", ""), ctx.get("toolInput") or {}
        if ctx.get("toolType") == "inline_function":
            return _allow()  # confirm_refund: the BFF renders the card from the session, not from this input
        checks: list[str] = []

        def deny(reason: str, failed: str) -> dict:
            return self._log(
                session, "hook", _deny(reason), {"tool": name, "checks": checks, "failed": failed}
            )

        baggage = (event.get("headers") or {}).get("baggage")
        if session_id_from_baggage(baggage) != session.session_id:
            return deny("session_mismatch", "session_match")
        checks.append("session_match")
        if not isinstance(tool_input, dict) or FORBIDDEN_FIELDS & set(tool_input):
            return deny("forbidden_field", "no_forbidden_fields")
        checks.append("no_forbidden_fields")
        if name.endswith("request_payout"):
            card_hash = tool_input.get("card_hash")
            if (
                not session.confirmed_hash
                or not isinstance(card_hash, str)
                or card_hash != session.confirmed_hash
            ):
                return deny("not_confirmed", "confirmed_hash")
            checks.append("confirmed_hash")
            if tool_input.get("amount_cents") != session.pending_amount_cents:
                return deny("amount_mismatch", "amount_matches_card")
            checks.append("amount_matches_card")
        return self._log(session, "hook", _allow(), {"tool": name, "checks": checks})

    def _log(self, session, layer: str, result: dict, detail: dict) -> dict:
        self.trace.add(
            session.session_id,
            layer,
            result["decision"],
            {"reason": result["reason"], **detail},
            self.clock(),
        )
        return result


@cache
def _hooks() -> Hooks:
    import boto3

    from yatiri.gate.client import DeciderClient
    from yatiri.gate.gate import evaluate_message, load_v1

    ddb = boto3.resource("dynamodb")
    questions, thresholds = load_v1()
    client = DeciderClient(
        os.environ["DECIDER_URL"], timeout_s=float(os.environ.get("DECIDER_TIMEOUT_S", "8"))
    )
    return Hooks(
        SessionStore(ddb.Table(os.environ["SESSIONS_TABLE"])),
        TraceStore(ddb.Table(os.environ["TRACE_TABLE"])),
        lambda text: evaluate_message(text, client, questions, thresholds),
        clock=lambda: datetime.now(UTC),
    )


def handler(event, context):
    from yatiri.trace.aws import invocation

    with invocation(context):
        return _hooks()(event)
