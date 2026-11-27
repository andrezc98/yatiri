"""Owner cases: one per payment (or per payer when no payment), so the owner sees cards, not chat floods."""

import json
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from yatiri.domain.models import RefundDecision
from yatiri.pagos.service import PayoutResult

LIMA = ZoneInfo("America/Lima")


class CaseStore:
    def __init__(self, table):
        self.table = table

    def open_or_update(
        self,
        shop_id: str,
        payer_token: str,
        payment_id: str | None,
        decision: RefundDecision | None,
        claim: str,
        summary: str,
        now: datetime,
        evidence: dict | None = None,
        session_id: str | None = None,
    ) -> str:
        case_id = f"pay#{payment_id}" if payment_id else f"payer#{payer_token}"
        values = {
            ":payer": payer_token,
            ":claim": claim,
            ":summary": summary[:500],
            ":now": now.astimezone(UTC).isoformat(),
            ":one": 1,
            ":open": "open",
        }
        expr = (
            "SET payer_token=:payer, claim=:claim, summary=:summary, updated_at=:now, "
            "opened_at=if_not_exists(opened_at, :now), #st=if_not_exists(#st, :open) ADD updates :one"
        )
        if session_id:
            expr = expr.replace(" ADD", ", session_id=:sid ADD")
            values[":sid"] = session_id
        if (
            decision
        ):  # a follow-up without a decision (handoff_to_owner) keeps the code-built one and its urgency
            expr = expr.replace(" ADD", ", decision=:d, urgent=:urgent ADD")
            values[":d"] = {k: v for k, v in asdict(decision).items() if v is not None}
            values[":urgent"] = decision.urgent
            if evidence is not None:
                expr = expr.replace(" ADD", ", evidence=:ev ADD")
                values[":ev"] = json.loads(json.dumps(evidence, default=str), parse_float=Decimal)
        else:
            expr = expr.replace(" ADD", ", urgent=if_not_exists(urgent, :false) ADD")
            values[":false"] = False
        key = {"shop_id": shop_id, "case_id": case_id}
        try:  # full update only for a new case or an open case owned by this payer
            self.table.update_item(
                Key=key,
                UpdateExpression=expr,
                ConditionExpression="attribute_not_exists(case_id) OR (payer_token = :payer AND #st = :open)",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues=values,
            )
        except ClientError as e:
            if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise
            try:  # decided/in-approval case of this payer: count the message, freeze everything else
                self.table.update_item(
                    Key=key,
                    UpdateExpression="SET updated_at=:now ADD updates :one",
                    ConditionExpression="payer_token = :payer",
                    ExpressionAttributeValues={":now": values[":now"], ":one": 1, ":payer": payer_token},
                )
            except ClientError as e2:
                if e2.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise  # another payer's case: ignore silently
        return case_id

    def open_receipt_case(
        self,
        shop_id: str,
        payer_token: str,
        fields: dict,
        closest: dict | None,
        now: datetime,
        session_id: str,
    ) -> str:
        """A receipt with no matching payment: its own card (never merged into the payer's other case)."""
        stamp = now.astimezone(LIMA).strftime("%Y%m%d%H%M%S")
        case_id = f"receipt#{payer_token}#{stamp}-{uuid.uuid4().hex[:6]}"
        at = now.astimezone(UTC).isoformat()
        evidence = json.loads(
            json.dumps({"receipt": fields, "closest": closest}, default=str), parse_float=Decimal
        )
        self.table.put_item(
            Item={
                "shop_id": shop_id,
                "case_id": case_id,
                "payer_token": payer_token,
                "claim": "receipt_mismatch",
                "summary": "Comprobante sin un pago que coincida.",
                "status": "open",
                "urgent": False,
                "opened_at": at,
                "updated_at": at,
                "updates": 1,
                "session_id": session_id,
                "evidence": evidence,
            },
            ConditionExpression="attribute_not_exists(case_id)",  # never overwrite another receipt's card
        )
        return case_id

    def get(self, shop_id: str, case_id: str) -> dict | None:
        item = self.table.get_item(Key={"shop_id": shop_id, "case_id": case_id}).get("Item")
        return _plain(item) if item else None

    def list(self, shop_id: str, status: str = "open") -> list[dict]:
        items = self.table.query(KeyConditionExpression=Key("shop_id").eq(shop_id))["Items"]
        items = [_plain(i) for i in items if i.get("status") == status]
        items.sort(key=lambda c: c["updated_at"], reverse=True)
        items.sort(key=lambda c: not c.get("urgent"))  # stable: urgent first, newest within each group
        return items

    def resolve(
        self,
        shop_id: str,
        case_id: str,
        action: Literal["approve", "reject"],
        payer: Callable[[str, dict], PayoutResult],
        now: datetime,
        seen_updates: int,
    ) -> dict:
        """`seen_updates` is the case version the owner looked at; a changed case is refused as stale."""
        key = {"shop_id": shop_id, "case_id": case_id}
        target = "approving" if action == "approve" else "rejected"
        snapshot = self._transition(key, "open", target, now, seen=seen_updates)
        if snapshot is None:
            current = self._get(key)
            if current.get("status") == "open":
                return {**current, "stale": True}
            return current  # already decided (double click / race): never pay twice
        if action == "reject":
            return snapshot
        result = payer(case_id, snapshot)  # idempotency key = case id; pays exactly what was approved
        if result.status == "paid":
            self._transition(key, "approving", "approved", now, payout_id=result.payout_id)
        else:
            self._transition(key, "approving", "open", now, payout_reason=result.reason)
        return self._get(key)

    def _transition(
        self, key: dict, frm: str, to: str, now: datetime, seen: int | None = None, **extra
    ) -> dict | None:
        sets = ["#st=:to", "resolved_at=:now"] + [f"{k}=:{k}" for k in extra]
        cond = "#st = :frm" + (" AND updates = :seen" if seen is not None else "")
        values = {
            ":to": to,
            ":frm": frm,
            ":now": now.astimezone(UTC).isoformat(),
            **{f":{k}": v for k, v in extra.items()},
        }
        if seen is not None:
            values[":seen"] = seen
        try:
            item = self.table.update_item(
                Key=key,
                UpdateExpression="SET " + ", ".join(sets),
                ConditionExpression=cond,
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues=values,
                ReturnValues="ALL_NEW",
            )["Attributes"]
            return _plain(item)
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return None
            raise

    def _get(self, key: dict) -> dict:
        return _plain(self.table.get_item(Key=key, ConsistentRead=True).get("Item") or {})


def _plain(v):
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if hasattr(v, "as_integer_ratio") and not isinstance(v, bool):
        return int(v) if v == int(v) else float(v)
    return v
