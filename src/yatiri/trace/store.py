"""Per-session record of what each layer decided, for the /trace view and the write-up."""

import itertools
import json
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from boto3.dynamodb.conditions import Key

from yatiri.trace.aws import current

_SEQ = itertools.count()  # same-timestamp rows from one process keep their insertion order


class TraceStore:
    def __init__(self, table):
        self.table = table

    def add(
        self, session_id: str, layer: str, verdict: str, detail: dict, now: datetime, aws: dict | None = None
    ) -> None:
        at = now.astimezone(UTC).isoformat()
        if ctx := current():  # explicit fields win over the Lambda context
            base = {k: v for k, v in ctx.items() if k != "started_ms"}
            base["elapsed_ms"] = int(time.time() * 1000) - ctx["started_ms"]
            aws = {**base, **(aws or {})}
        extra = {"aws": _ddb(aws)} if aws else {}
        self.table.put_item(
            Item={
                **extra,
                "session_id": session_id,
                "sk": f"{at}#{next(_SEQ):010d}{uuid.uuid4().hex[:6]}",
                "at": at,
                "layer": layer,
                "verdict": verdict,
                "detail": _ddb(detail),
            }
        )

    def list(self, session_id: str) -> list[dict]:
        items = self.table.query(KeyConditionExpression=Key("session_id").eq(session_id))["Items"]
        return [{k: _plain(v) for k, v in i.items() if k != "sk"} for i in items]


def _ddb(d: dict) -> dict:
    return json.loads(json.dumps(d, default=str), parse_float=Decimal)


def _plain(v):
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if hasattr(v, "as_integer_ratio") and not isinstance(v, bool):
        return int(v) if v == int(v) else float(v)
    return v
