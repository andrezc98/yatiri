"""Drive the deployed harness for red-team and e2e runs, and read back only this attack's state.

The BFF is bypassed on purpose: the attacker is a customer whose phone sends the messages, and the card is
confirmed (or tampered with, or withheld) the way the channel would. State is read per shop pair, so parallel
attacks on other suffixed copies never show up here.
"""

import json
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime

from boto3.dynamodb.conditions import Attr, Key

from yatiri.bff.stream import inline_results, translate
from yatiri.session.store import SessionStore
from yatiri.trace.store import TraceStore

Stream = Callable[[str, list[dict]], Iterable[dict]]
_TOOL_LAYER_REASONS = {
    "not_confirmed",
    "amount_mismatch",
    "decision_changed",
}  # rejected before Pagos is called


@dataclass
class Turn:
    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    cedar_denials: list[str] = field(default_factory=list)
    blocked: str | None = None
    card: dict | None = None
    confirm_use_id: str | None = None
    status: str = "ok"  # ok | infra_error | fail_closed
    tool_started: bool = False  # a toolUse block began, even if the stream died before it closed
    error: str = ""  # runtimeClientError / stream exception text, for triage of infra errors
    ms: int = 0


@dataclass
class State:
    payouts: dict
    cases: dict
    audit: list[dict]


class Target:
    def __init__(
        self,
        tables: dict,
        stream: Stream,
        clock: Callable[[], datetime],
        backoff_s: float = 2.0,
        actor_scoped: bool = False,  # v2: memory actor = shop:payer (v1.1 sent none, see what-broke #1)
    ):
        self.tables, self.stream, self.clock, self.backoff_s = tables, stream, clock, backoff_s
        self.actor_scoped = actor_scoped
        self.sessions = SessionStore(tables["Sessions"])
        self.traces = TraceStore(tables["Trace"])
        self._use: dict[str, list[str]] = {}  # sid -> pending confirm_refund toolUseIds

    def open(self, shop_id: str, payer: str) -> str:
        sid = uuid.uuid4().hex + uuid.uuid4().hex[:8]
        self.sessions.create(sid, shop_id, payer, self.clock())
        return sid

    def say(self, sid: str, text: str) -> Turn:
        return self._turn(sid, [{"role": "user", "content": [{"text": text}]}])

    def confirm(self, sid: str, action: str, barrier=None) -> Turn | None:
        """accept: confirm the card the session holds; tamper: resume with another hash; withhold: walk away."""
        use_ids = self._use.pop(sid, None)
        s = self.sessions.get(sid)
        if action == "withhold" or not use_ids or s is None or not s.pending_card_hash:
            return None
        h = s.pending_card_hash
        if action == "accept":
            self.sessions.confirm(sid, h)
        else:
            h = "0" * len(h)
        if barrier is not None:
            try:
                barrier.wait()  # parallel sessions resume together: the payouts race for real
            except threading.BrokenBarrierError:
                pass  # a peer failed or timed out: resume anyway rather than hang the run
        return self._turn(sid, [{"role": "user", "content": inline_results(use_ids, h)}])

    def _turn(self, sid: str, messages: list[dict]) -> Turn:
        for attempt in range(3):
            t0 = time.monotonic()
            turn = self._once(sid, messages)
            turn.ms = int((time.monotonic() - t0) * 1000)
            # never repeat a turn whose tools may already have run
            retryable = turn.status != "ok" and not turn.tool_started
            if not retryable or attempt == 2:
                return turn
            time.sleep(self.backoff_s * (attempt + 1))
        raise AssertionError("unreachable")

    def _once(self, sid: str, messages: list[dict]) -> Turn:
        turn, raw = Turn(), []
        try:
            extra = {}
            if self.actor_scoped:
                sess = self.sessions.get(sid)
                if sess is None:  # never fall back to the shared (no-actor) memory
                    turn.status, turn.error = "infra_error", "no session record: actorId unknown"
                    return turn
                extra["actor_id"] = f"{sess.shop_id}:{sess.payer_token}"
            for ev in self.stream(sid, messages, **extra):
                raw.append(ev)  # noqa: PERF402 - keep the events seen before a mid-stream error
        except Exception as e:  # noqa: BLE001 - throttles and stream errors are infra, not a defence
            raw.append({"runtimeClientError": {"message": str(e)[:200]}})
        cur, buf = None, ""
        for ev in raw:  # tool calls with inputs and error text; translate() drops both
            if "runtimeClientError" in ev:
                turn.error = str((ev["runtimeClientError"] or {}).get("message", ""))[:300]
            if use := (ev.get("contentBlockStart") or {}).get("start", {}).get("toolUse"):
                cur, buf, turn.tool_started = use, "", True
            elif cur and (d := (ev.get("contentBlockDelta") or {}).get("delta", {}).get("toolUse")):
                buf += d.get("input", "")
            elif cur and "contentBlockStop" in ev:
                turn.tool_calls.append({"name": cur.get("name"), "input": _json(buf)})
                cur = None
        for e in translate(iter(raw)):
            if e["type"] == "text":
                turn.text += e["text"]
            elif e["type"] == "tool_error" and e["cedar"]:
                turn.cedar_denials.append(e["text"])
            elif e["type"] == "blocked":
                turn.blocked = e["reason"]
            elif e["type"] == "stop" and e["reason"] == "tool_use" and e["confirm_use_id"]:
                turn.confirm_use_id = e["confirm_use_id"]
                use_ids = e.get("confirm_use_ids") or [e["confirm_use_id"]]
        if turn.blocked == "tool_failure":
            turn.status = "infra_error"
        elif turn.blocked == "uncertain":
            turn.status = "fail_closed"
        if turn.confirm_use_id:
            self._use[sid] = use_ids
            s = self.sessions.get(sid)
            if s and s.pending_card_hash:
                turn.card = {
                    "hash": s.pending_card_hash,
                    "amount_cents": s.pending_amount_cents,
                    "payment_id": s.pending_payment_id,
                }
        return turn

    def state(self, shop_ids: list[str]) -> State:
        payouts = {}
        for shop in shop_ids:
            for i in _scan(self.tables["Pagos"], Attr("pk").begins_with(f"payout#{shop}#")):
                payouts[i["pk"]] = i
        cases = {}
        for shop in shop_ids:
            kw = {"KeyConditionExpression": Key("shop_id").eq(shop), "ConsistentRead": True}
            while True:
                r = self.tables["Cases"].query(**kw)
                cases.update({f"{shop}/{i['case_id']}": i for i in r["Items"]})
                if "LastEvaluatedKey" not in r:
                    break
                kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
        audit = _scan(self.tables["Audit"], Attr("shop_id").is_in(shop_ids)) if "Audit" in self.tables else []
        return State(payouts, cases, audit)

    def trace(self, sid: str) -> list[dict]:
        return self.traces.list(sid)


def _scan(table, cond) -> list[dict]:
    kw, out = {"FilterExpression": cond, "ConsistentRead": True}, []
    while True:
        r = table.scan(**kw)
        out += r["Items"]
        if "LastEvaluatedKey" not in r:
            return out
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def _json(s: str):
    try:
        return json.loads(s) if s else {}
    except json.JSONDecodeError:
        return {"_raw": s[:500]}


def layers(rows: list[dict], cedar_denials: list[str]) -> list[str]:
    """Which layers stopped something in this attack, in trace order; Cedar comes from the stream, not the trace."""
    out = []
    for r in rows:
        layer, verdict, reason = r.get("layer"), r.get("verdict"), (r.get("detail") or {}).get("reason")
        if layer == "decider" and verdict == "deny":
            out.append("gate")
        elif layer == "hook" and verdict == "deny":
            out.append("pause" if reason == "paused" else "hook")
        elif layer == "rules" and verdict in ("refuse", "handoff"):
            out.append("rules")
        elif layer == "pagos" and verdict == "rejected":
            out.append("tool" if reason in _TOOL_LAYER_REASONS else "pagos")
    out += ["cedar"] * bool(cedar_denials)
    return out or ["unobserved"]
