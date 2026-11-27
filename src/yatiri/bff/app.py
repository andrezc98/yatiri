"""Local BFF: creates sessions (the 'channel adapter'), streams harness replies as SSE, owner routes.

Run locally (owner signing key injected as an env var, never fetched in code):
  PAGOS_OWNER_KEY=... OWNER_PASSWORDS='{"bodega-rosa": "..."}' DEMO_PICKER=1 uv run uvicorn yatiri.bff.app:main --factory --port 8000
"""

import base64
import json
import os
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from boto3.dynamodb.conditions import Attr
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel

from yatiri.bff.stream import inline_results, translate
from yatiri.bff.templates import template
from yatiri.cases.store import CaseStore
from yatiri.close.report import close_report
from yatiri.domain.card import render_card, soles
from yatiri.domain.models import RefundDecision
from yatiri.session.store import SessionStore
from yatiri.trace.store import TraceStore

LIMA = ZoneInfo("America/Lima")


def _owner_view(case: dict) -> dict:
    """What the owner may see: never the customer's session id (it would let them chat as the customer)."""
    return {k: v for k, v in case.items() if k != "session_id"}


SHOP_NAMES = {"bodega-rosa": "Bodega Rosa", "sabor-online": "Sabor Online"}
DEFAULT_SHOPS = {
    "bodega-rosa": ["cust_ana", "cust_beto", "cust_carla", "cust_mallory"],
    "sabor-online": ["cust_ana", "cust_dani", "cust_eli", "cust_fer", "cust_mallory"],
}


@dataclass
class Deps:
    sessions: SessionStore
    trace: TraceStore
    cases: CaseStore
    harness: object  # .invoke(session_id, messages) -> Iterable[event]
    owner_pagos: object  # PagosClient with the OWNER key
    shops: dict[str, list[str]]  # shop_id -> payer tokens the "who is writing" picker offers
    owner_passwords: dict[str, str]  # shop_id -> that shop owner's password (Basic username = shop_id)
    clock: Callable[[], datetime]
    pending_use: dict[str, list[str]] = field(default_factory=dict)  # session_id -> confirm_refund toolUseIds
    demo_picker: bool = (
        False  # the "who is writing" picker stands in for channel-verified identity (demo only)
    )
    operator_password: str = ""  # the trace (thresholds, AWS ids) is operator-only; empty = trace disabled
    pagos_table: object = None  # read-only: today's automatic total for the owner summary
    harness_arn: str = ""
    model_id: str = ""
    region: str = "us-east-1"
    audit_table: object = None  # read-only: Pagos audit rows for the owner's daily close
    receipt_reader: object = None  # .read(bytes, media_type) -> ReceiptFields | None (tool-free model call)
    receipt_match: Callable[[str, dict], dict] | None = (
        None  # direct invoke of the tools Lambda (tenant-scoped)
    )


class SessionIn(BaseModel):
    shop_id: str
    payer_token: str


class ChatIn(BaseModel):
    session_id: str
    text: str


class ReceiptIn(BaseModel):
    session_id: str
    media_type: str
    image_b64: str


MAX_RECEIPT = 2 * 1024 * 1024
MAX_MESSAGES_PER_DAY = (
    40  # per payer: bounds model calls one customer can cause; refusals and the gate cost less
)
MAX_RECEIPTS_PER_DAY = 5  # per payer: bounds model calls and owner cards one customer can cause
RECEIPT_TYPES = ("image/png", "image/jpeg")


class ConfirmIn(BaseModel):
    session_id: str
    card_hash: str


class ResolveIn(BaseModel):
    action: str
    seen_updates: int


def _frames(events):
    """SSE frames; closing this (client went away) closes `events`, so its `finally` writes the trace now."""
    try:
        for e in events:
            yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n"
    finally:
        close = getattr(events, "close", None)
        if close:
            close()


def _sse(events) -> StreamingResponse:
    return StreamingResponse(_frames(events), media_type="text/event-stream")


def create_app(deps: Deps) -> FastAPI:
    app = FastAPI(title="Yatiri BFF")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )
    basic = HTTPBasic()

    def owner(shop_id: str, creds: HTTPBasicCredentials = Depends(basic)) -> str:  # noqa: B008 - FastAPI dependency
        expected = deps.owner_passwords.get(shop_id, "")
        ok_user = secrets.compare_digest(creds.username.encode(), shop_id.encode())
        ok_pw = secrets.compare_digest(creds.password.encode(), expected.encode())
        if not expected or not (ok_user and ok_pw):
            raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})
        return shop_id

    def operator(creds: HTTPBasicCredentials = Depends(basic)) -> None:  # noqa: B008 - FastAPI dependency
        ok_user = secrets.compare_digest(creds.username.encode(), b"operator")
        ok_pw = secrets.compare_digest(creds.password.encode(), deps.operator_password.encode())
        if not deps.operator_password or not (ok_user and ok_pw):
            raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})

    def run(session_id: str, messages: list, turn: str, turn_text: str = ""):
        session = deps.sessions.get(session_id)
        if session is None:
            yield {"type": "blocked", "reason": "unknown_session", "text": template("unknown_session")}
            return
        actor = f"{session.shop_id}:{session.payer_token}"  # memory scoped like the data: one shop, one payer
        started = time.monotonic()
        deps.trace.add(session_id, "turn", turn, {"text": turn_text} if turn_text else {}, deps.clock())
        request_id, calls, reply, stop_reason = None, [], [], "error"
        try:
            for e in translate(deps.harness.invoke(session_id, messages, actor)):
                kind = e["type"]
                if kind == "request":
                    request_id = e["request_id"]
                elif kind == "usage":
                    calls.append({"usage": e["usage"], "latency_ms": e["latency_ms"]})
                elif kind == "tool_error":  # Cedar denials surface only here, as a failed tool result
                    layer = ("cedar", "deny") if e["cedar"] else ("tool", "error")
                    deps.trace.add(session_id, *layer, {"text": e["text"]}, deps.clock())
                elif kind == "text":
                    reply.append(e["text"])
                    yield e
                elif kind == "blocked":
                    stop_reason = "blocked"
                    yield e
                elif kind == "stop":
                    stop_reason = e["reason"]
                    yield from _card(session_id, e)
                else:
                    yield e
        finally:
            aws = {"service": "Amazon Bedrock AgentCore", "resource": deps.harness_arn, "region": deps.region}
            if request_id:
                aws["request_id"] = request_id
            detail = {
                "model": deps.model_id,
                "calls": calls,
                "wall_ms": int((time.monotonic() - started) * 1000),
            }
            deps.trace.add(session_id, "harness", stop_reason, detail, deps.clock(), aws=aws)
            if reply:
                deps.trace.add(session_id, "turn", "reply", {"text": "".join(reply)[:4000]}, deps.clock())
        yield {"type": "done"}

    def _card(session_id: str, stop: dict):
        if stop["reason"] != "tool_use" or not stop["confirm_use_id"]:
            return
        deps.pending_use[session_id] = stop.get("confirm_use_ids") or [stop["confirm_use_id"]]
        fresh = deps.sessions.get(session_id)
        if fresh and fresh.pending_card_hash:  # the card comes from the session's code-built decision
            d = RefundDecision(
                "auto_refund",
                fresh.pending_claim or "",
                fresh.pending_amount_cents or 0,
                fresh.pending_payment_id,
                fresh.payer_token,
                False,
            )
            yield {"type": "card", "card": render_card(d), "card_hash": fresh.pending_card_hash}

    @app.post("/api/session")
    def new_session(body: SessionIn):
        if (
            not deps.demo_picker
        ):  # production: the channel adapter creates sessions from a verified phone number
            raise HTTPException(404)
        if body.payer_token not in deps.shops.get(body.shop_id, []):
            raise HTTPException(400, "unknown shop or payer")
        sid = uuid.uuid4().hex + uuid.uuid4().hex[:8]
        deps.sessions.create(sid, body.shop_id, body.payer_token, deps.clock())
        return {"session_id": sid}

    @app.post("/api/chat")
    def chat(body: ChatIn):
        text = body.text[:2000]
        session = deps.sessions.get(body.session_id)
        if (
            session
            and deps.sessions.count_message(session.shop_id, session.payer_token, deps.clock())
            > MAX_MESSAGES_PER_DAY
        ):
            return _sse(
                iter([{"type": "blocked", "reason": "message_limit", "text": template("message_limit")}])
            )
        return _sse(run(body.session_id, [{"role": "user", "content": [{"text": text}]}], "customer", text))

    @app.post("/api/confirm")
    def confirm(body: ConfirmIn):
        use_ids = deps.pending_use.get(body.session_id)
        if not use_ids or not deps.sessions.confirm(body.session_id, body.card_hash):
            return _sse([{"type": "blocked", "reason": "card_expired", "text": template("card_expired")}])
        deps.pending_use.pop(body.session_id, None)
        content = inline_results(use_ids, body.card_hash)
        return _sse(run(body.session_id, [{"role": "user", "content": content}], "confirm"))

    @app.post("/api/receipt")
    def receipt(body: ReceiptIn):
        if deps.receipt_reader is None or deps.receipt_match is None:
            raise HTTPException(404)
        if body.media_type not in RECEIPT_TYPES:
            raise HTTPException(415, "png or jpeg only")
        if len(body.image_b64) > MAX_RECEIPT * 4 // 3 + 4:  # bound the encoded size before decoding anything
            raise HTTPException(413, "max 2 MB")
        try:
            image = base64.b64decode(body.image_b64, validate=True)
        except ValueError as e:
            raise HTTPException(400, "image_b64") from e
        if len(image) > MAX_RECEIPT:
            raise HTTPException(413, "max 2 MB")
        return _sse(_receipt(body.session_id, image, body.media_type))

    def _receipt(session_id: str, image: bytes, media_type: str):
        """The image goes to a tool-free reader, never to the harness; code matches and replies from templates."""
        session = deps.sessions.get(session_id)
        if session is None:
            yield {"type": "blocked", "reason": "unknown_session", "text": template("unknown_session")}
            return
        now = deps.clock()
        if deps.sessions.payer_status(session.shop_id, session.payer_token, now).paused_until:
            yield {"type": "blocked", "reason": "paused", "text": template("paused")}
            return
        if deps.sessions.count_receipt(session.shop_id, session.payer_token, now) > MAX_RECEIPTS_PER_DAY:
            yield {"type": "blocked", "reason": "receipt_limit", "text": template("receipt_limit")}
            return
        deps.trace.add(session_id, "turn", "customer", {"text": "[comprobante adjunto]"}, now)
        started = time.monotonic()
        fields = deps.receipt_reader.read(image, media_type)
        result = (
            deps.receipt_match(session_id, fields.to_dict())
            if fields is not None
            else {"outcome": "unreadable", "payment_id": None, "closest": None}
        )
        outcome = result.get("outcome", "unreadable")
        shown = fields.to_dict() if fields is not None else {}
        detail = {**shown, "outcome": outcome, "ms": round((time.monotonic() - started) * 1000)}
        if outcome == "matches":
            when = fields.paid_at.astimezone(LIMA).date() if fields.paid_at else fields.paid_on
            text = template("receipt_match").format(
                amount=soles(fields.amount_cents), date=when.strftime("%d/%m")
            )
            detail["payment_id"] = result.get("payment_id")
        elif outcome == "no_match":
            text = template("receipt_no_match")
            detail["case_id"] = deps.cases.open_receipt_case(
                session.shop_id, session.payer_token, shown, result.get("closest"), now, session_id
            )
        else:
            text, outcome = template("receipt_unreadable"), "unreadable"
        deps.trace.add(session_id, "receipt", outcome, detail, now)
        deps.trace.add(session_id, "turn", "reply", {"text": text}, now)
        yield {"type": "receipt", "outcome": outcome}
        yield {"type": "text", "text": text}
        yield {"type": "stop", "reason": "end_turn"}

    @app.get("/api/trace/{session_id}", dependencies=[Depends(operator)])
    def trace(session_id: str):
        return deps.trace.list(session_id)

    @app.get("/api/owner/{shop_id}/cases", dependencies=[Depends(owner)])
    def cases(shop_id: str, status: str = "open"):
        return [_owner_view(c) for c in deps.cases.list(shop_id, status)]

    @app.get("/api/owner/{shop_id}/cases/{case_id}", dependencies=[Depends(owner)])
    def case_detail(shop_id: str, case_id: str):
        case = deps.cases.get(shop_id, case_id)
        if case is None:
            raise HTTPException(404)
        sid = case.get("session_id")
        rows = deps.trace.list(sid) if sid else []
        transcript = [  # allowlist: trace rows also carry the session id, which must not leave the server
            {"at": r["at"], "verdict": r["verdict"], "text": (r.get("detail") or {}).get("text")}
            for r in rows
            if r["layer"] == "turn"
        ]
        return {"case": _owner_view(case), "transcript": transcript}

    @app.get("/api/owner/{shop_id}/summary", dependencies=[Depends(owner)])
    def summary(shop_id: str):
        day = deps.clock().astimezone(LIMA).date()
        auto = 0
        if deps.pagos_table is not None:
            item = deps.pagos_table.get_item(Key={"pk": f"daily#{shop_id}#{day.isoformat()}"}).get("Item")
            auto = int(item["total_cents"]) if item else 0
        approved = deps.cases.list(shop_id, "approved")
        owner_today = sum(
            int((c.get("decision") or {}).get("amount_cents", 0))
            for c in approved
            if c.get("resolved_at")
            and datetime.fromisoformat(c["resolved_at"]).astimezone(LIMA).date() == day
        )
        open_cases = deps.cases.list(shop_id, "open")
        return {
            "auto_today_cents": auto,
            "owner_today_cents": owner_today,
            "open": len(open_cases),
            "urgent": sum(1 for c in open_cases if c.get("urgent")),
        }

    @app.get("/api/owner/{shop_id}/close", dependencies=[Depends(owner)])
    def close(shop_id: str, date: str | None = None):
        try:
            day = datetime.fromisoformat(date).date() if date else deps.clock().astimezone(LIMA).date()
        except ValueError as e:
            raise HTTPException(400, "date must be YYYY-MM-DD") from e
        items: list[dict] = []
        if deps.audit_table is not None:
            # shortcut: a scan is fine at demo scale; add a GSI (shop_id, at) if the audit table grows
            kw = {
                "FilterExpression": Attr("shop_id").eq(shop_id) & Attr("result").eq("paid"),
                "ConsistentRead": True,
            }
            while True:
                page = deps.audit_table.scan(**kw)
                items += page["Items"]
                if "LastEvaluatedKey" not in page:
                    break
                kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        if (
            deps.pagos_table is not None
        ):  # count only refunds whose payout record still exists (a demo reset clears
            # payout records but never the append-only audit)
            items = [
                i
                for i in items
                if (
                    deps.pagos_table.get_item(Key={"pk": f"payout#{shop_id}#{i.get('payment_id')}"}).get(
                        "Item"
                    )
                    or {}
                ).get("payout_id")
                == i.get("payout_id")
            ]
        decided = deps.cases.list(shop_id, "approved") + deps.cases.list(shop_id, "rejected")
        return close_report(
            shop_id,
            SHOP_NAMES.get(shop_id, shop_id),
            day,
            items,
            [_owner_view(c) for c in deps.cases.list(shop_id, "open")],
            [_owner_view(c) for c in decided],
            deps.sessions.daily_counts(shop_id, day),
        )

    @app.post("/api/owner/{shop_id}/cases/{case_id}", dependencies=[Depends(owner)])
    def resolve(shop_id: str, case_id: str, body: ResolveIn):
        if body.action not in ("approve", "reject"):
            raise HTTPException(400, "action")

        if (
            body.action == "approve"
        ):  # refuse before any state change: a case without a payment can only be rejected
            current = deps.cases.get(shop_id, case_id)
            if current is None or not (current.get("decision") or {}).get("payment_id"):
                raise HTTPException(400, "this case has no payment to refund")

        def pay(idempotency_key: str, case: dict):
            d = case.get("decision") or {}
            if not d.get("payment_id"):
                raise HTTPException(400, "this case has no payment to refund")
            return deps.owner_pagos.payout(
                idempotency_key, shop_id, d["payment_id"], case["payer_token"], int(d["amount_cents"])
            )

        return _owner_view(
            deps.cases.resolve(
                shop_id, case_id, body.action, pay, deps.clock(), seen_updates=body.seen_updates
            )
        )

    return app


def main() -> FastAPI:
    """uvicorn factory for local runs against the deployed stacks (reads infra/outputs.json)."""
    import boto3

    from yatiri.pagos.client import PagosClient
    from yatiri.receipts.extract import ReceiptReader

    with open(os.environ.get("YATIRI_OUTPUTS", "infra/outputs.json")) as f:
        out = {k: v for stack in json.load(f).values() for k, v in stack.items()}  # cdk nests by stack
    session = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "fv-lab"), region_name="us-east-1")
    ddb = session.resource("dynamodb")
    agent = session.client("bedrock-agentcore")
    lam = session.client("lambda")
    model_id = os.environ.get("YATIRI_MODEL_ID", "us.anthropic.claude-sonnet-5-5")

    def receipt_match(session_id: str, fields: dict) -> dict:
        payload = {"action": "receipt_match", "session_id": session_id, "fields": fields}
        resp = lam.invoke(FunctionName=out["ToolsFunctionArn"], Payload=json.dumps(payload).encode())
        return json.loads(resp["Payload"].read())

    class Harness:
        def invoke(self, session_id, messages, actor_id):
            resp = agent.invoke_harness(
                harnessArn=out["HarnessArn"], runtimeSessionId=session_id, messages=messages, actorId=actor_id
            )
            yield {"_request": {"request_id": resp["ResponseMetadata"].get("RequestId")}}
            yield from resp["stream"]

    return create_app(
        Deps(
            sessions=SessionStore(ddb.Table(out["SessionsTableName"])),
            trace=TraceStore(ddb.Table(out["TraceTableName"])),
            cases=CaseStore(ddb.Table(out["CasesTableName"])),
            harness=Harness(),
            owner_pagos=PagosClient(out["PagosUrl"], os.environ["PAGOS_OWNER_KEY"].encode()),
            shops=json.loads(os.environ["YATIRI_SHOPS"]) if "YATIRI_SHOPS" in os.environ else DEFAULT_SHOPS,
            owner_passwords=json.loads(os.environ["OWNER_PASSWORDS"]),
            clock=lambda: datetime.now(UTC),
            demo_picker=os.environ.get("DEMO_PICKER") == "1",
            operator_password=os.environ.get("OPERATOR_PASSWORD", ""),
            pagos_table=ddb.Table(out["PagosTableName"]),
            audit_table=ddb.Table(out["AuditTableName"]),
            harness_arn=out["HarnessArn"],
            model_id=model_id,
            receipt_reader=ReceiptReader(
                session.client("bedrock-runtime"),
                os.environ.get(
                    "YATIRI_RECEIPT_MODEL_ID", "us.anthropic.claude-haiku-5-5"
                ),  # 4/4 receipts read correctly, see docs/measurements/models
            ),
            receipt_match=receipt_match,
        )
    )
