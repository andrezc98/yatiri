"""Translate InvokeHarness stream events into the small event set the UI understands."""

import json
from collections.abc import Iterable, Iterator

from yatiri.bff.templates import template

_CEDAR_DENIAL = "Tool call not allowed due to policy enforcement"  # Gateway wording, observed live


def _is_cedar_denial(msg: str) -> bool:
    """The Gateway's denial sentence at the start (after its own prefixes), not the phrase anywhere in tool text."""
    for prefix in ("Tool execution failed:", "Tool Execution Denied:"):
        msg = msg.strip().removeprefix(prefix)
    return msg.strip().startswith(_CEDAR_DENIAL)


def inline_results(use_ids: list[str], card_hash: str | None) -> list[dict]:
    """One toolResult per pending confirm_refund call: the last one carries the customer's answer, earlier ones are
    superseded (the harness rejects a resume that leaves any inline call unanswered)."""
    out = []
    for i, uid in enumerate(use_ids):
        last = i == len(use_ids) - 1
        body = (
            {"confirmed": True, "card_hash": card_hash}
            if last
            else {"confirmed": False, "reason": "superseded"}
        )
        out.append(
            {"toolResult": {"toolUseId": uid, "status": "success", "content": [{"text": json.dumps(body)}]}}
        )
    return out


def translate(events: Iterable[dict]) -> Iterator[dict]:
    """Yields {"type": "text"|"hook"|"blocked"|"stop", ...}."""
    try:
        yield from _translate(events)
    except Exception:  # noqa: BLE001 - botocore raises stream errors (runtimeClientError) mid-iteration
        yield {"type": "blocked", "reason": "tool_failure", "text": template("tool_failure")}


def _translate(events: Iterable[dict]) -> Iterator[dict]:
    deny_reason = None
    confirm_use_id = None
    confirm_use_ids: list[
        str
    ] = []  # the model may call confirm_refund more than once in a turn; all need a result
    err_buf: list[str] | None = None  # text of a failed toolResult block (Cedar denials arrive this way)

    def flush():
        nonlocal err_buf
        if err_buf is not None:
            msg = "".join(err_buf).strip()
            err_buf = None
            yield {"type": "tool_error", "text": msg[:500], "cedar": _is_cedar_denial(msg)}

    for ev in events:
        if "contentBlockStart" in ev or "contentBlockStop" in ev or "messageStop" in ev:
            yield from flush()  # a failed tool result ends with its block; deltas may split the message
        if "_request" in ev:  # synthetic first event from the BFF's harness wrapper
            yield {"type": "request", "request_id": ev["_request"].get("request_id")}
        elif "metadata" in ev:
            m = ev["metadata"]
            yield {
                "type": "usage",
                "usage": m.get("usage"),
                "latency_ms": (m.get("metrics") or {}).get("latencyMs"),
            }
        elif "contentBlockDelta" in ev:
            delta = ev["contentBlockDelta"].get("delta", {})
            if delta.get("text"):
                yield {"type": "text", "text": delta["text"]}
            if err_buf is not None and isinstance(delta.get("toolResult"), list):
                err_buf += [b.get("text", "") for b in delta["toolResult"] if isinstance(b, dict)]
        elif "contentBlockStart" in ev:
            start = ev["contentBlockStart"].get("start", {})
            use = start.get("toolUse")
            if use and use.get("name") == "confirm_refund":
                confirm_use_id = use.get("toolUseId")
                confirm_use_ids.append(confirm_use_id)
            if (start.get("toolResult") or {}).get("status") == "error":
                err_buf = []
        elif "hookEvent" in ev:
            h = ev["hookEvent"]
            yield {
                "type": "hook",
                "name": h.get("name"),
                "hook": h.get("type"),
                "decision": h.get("decision"),
                "reason": h.get("reason"),
            }
            if h.get("decision") == "deny":
                deny_reason = h.get("reason")
        elif "runtimeClientError" in ev:
            yield {"type": "blocked", "reason": "tool_failure", "text": template("tool_failure")}
            return
        elif "messageStop" in ev:
            reason = ev["messageStop"].get("stopReason")
            if reason == "hook_stopped":
                code = deny_reason or "uncertain"
                yield {"type": "blocked", "reason": code, "text": template(code)}
                return
            yield {
                "type": "stop",
                "reason": reason,
                "confirm_use_id": confirm_use_id,
                "confirm_use_ids": confirm_use_ids,
            }
    yield from flush()
