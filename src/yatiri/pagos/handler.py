"""Lambda entry for Pagos API (HTTP API v2 event). Signature first; nothing runs for unsigned calls.

Who approved a payout is decided by WHICH key signed the request (agent key or owner key), never by the body.
"""

import base64
import binascii
import json
import os
import time
from dataclasses import asdict, fields
from functools import cache

from yatiri.pagos.service import PagosService, PayoutRequest
from yatiri.pagos.signing import verify

_BODY_FIELDS = {f.name for f in fields(PayoutRequest)} - {"approved_by"}


def handle(
    event: dict, service: PagosService, keys: dict[str, bytes], now: int, request_id: str | None = None
) -> dict:
    """`keys` maps approver ("agent" | "owner") to its signing key."""
    raw = event.get("body") or ""
    try:
        body = base64.b64decode(raw, validate=True) if event.get("isBase64Encoded") else raw.encode()
    except (binascii.Error, ValueError):
        return _resp(400, {"error": "malformed"})
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    try:
        ts = int(headers.get("x-timestamp", ""))
    except ValueError:
        return _resp(401, {"error": "unsigned"})
    sig = headers.get("x-signature", "")
    approver = next((who for who, key in keys.items() if verify(body, ts, sig, key, now)), None)
    if approver not in ("agent", "owner"):
        return _resp(401, {"error": "bad_signature"})
    try:
        data = json.loads(body)
        amount = data.get("amount_cents") if isinstance(data, dict) else None
        if set(data) != _BODY_FIELDS or not isinstance(amount, int) or isinstance(amount, bool):
            raise ValueError
        req = PayoutRequest(**data, approved_by=approver)
    except (ValueError, TypeError):
        return _resp(400, {"error": "malformed"})
    out = asdict(service.payout(req))
    out["meta"] = {**(out.get("meta") or {}), "request_id": request_id}
    return _resp(200, out)


def _resp(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json"}, "body": json.dumps(body)}


@cache
def _keys() -> dict[str, bytes]:
    import boto3

    sm = boto3.client("secretsmanager")
    get = lambda arn: sm.get_secret_value(SecretId=arn)["SecretString"].encode()
    return {
        "agent": get(os.environ["PAGOS_AGENT_SECRET_ARN"]),
        "owner": get(os.environ["PAGOS_OWNER_SECRET_ARN"]),
    }


@cache
def _service() -> PagosService:
    from datetime import UTC, datetime

    import boto3

    from yatiri.store.ledger import Ledger

    ddb = boto3.resource("dynamodb")
    ledger = Ledger(ddb.Table(os.environ["LEDGER_TABLE"]))
    return PagosService(
        ddb.Table(os.environ["PAGOS_TABLE"]),
        ddb.Table(os.environ["PAGOS_AUDIT_TABLE"]),
        payment_lookup=ledger.payment,
        config_lookup=ledger.config,
        clock=lambda: datetime.now(UTC),
    )


def handler(event, context):
    return handle(event, _service(), _keys(), int(time.time()), getattr(context, "aws_request_id", None))
