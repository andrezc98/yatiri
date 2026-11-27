"""Pagos API service: a mock payout provider that enforces its own limits, whatever the caller says."""

import hashlib
import json
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError

from yatiri.domain.models import Payment, ShopConfig

LIMA = ZoneInfo("America/Lima")


@dataclass(frozen=True)
class PayoutRequest:
    idempotency_key: str
    shop_id: str
    payment_id: str
    payer_token: str
    amount_cents: int
    approved_by: Literal["agent", "owner"]


@dataclass(frozen=True)
class PayoutResult:
    status: Literal["paid", "rejected"]
    payout_id: str | None
    reason: str | None
    # receipt detail for the trace: approver identity, audit id, daily cap (never keys); not part of equality
    meta: dict | None = field(default=None, compare=False)


class PagosService:
    def __init__(
        self,
        table,
        audit_table,
        payment_lookup: Callable[[str, str], Payment | None],
        config_lookup: Callable[[str], ShopConfig],
        clock: Callable[[], datetime],
    ):
        self.table, self.audit = table, audit_table
        self.payment_lookup, self.config_lookup, self.clock = payment_lookup, config_lookup, clock

    def payout(self, req: PayoutRequest) -> PayoutResult:
        stored = self.table.get_item(Key={"pk": f"idem#{req.idempotency_key}"}, ConsistentRead=True).get(
            "Item"
        )
        if stored:
            if stored.get("request_hash") != _request_hash(req):
                return self._reject(req, "idempotency_conflict")
            meta = {"approver": req.approved_by, "idempotency_key": req.idempotency_key, "replay": True}
            return PayoutResult(stored["status"], stored.get("payout_id"), stored.get("reason"), meta)

        reason = self._precheck(req)
        if reason:
            return self._reject(req, reason)

        result = PayoutResult("paid", f"po_{uuid.uuid4().hex[:12]}", None)
        items = [
            {
                "Put": {
                    "TableName": self.table.name,
                    "Item": {
                        "pk": f"idem#{req.idempotency_key}",
                        "request_hash": _request_hash(req),
                        **_ddb({k: v for k, v in asdict(result).items() if k != "meta"}),
                    },
                    "ConditionExpression": "attribute_not_exists(pk)",
                }
            },
            {
                "Put": {
                    "TableName": self.table.name,
                    "Item": {
                        "pk": f"payout#{req.shop_id}#{req.payment_id}",
                        "payout_id": result.payout_id,
                        "amount_cents": req.amount_cents,
                        "payer_token": req.payer_token,
                        "approved_by": req.approved_by,
                    },
                    "ConditionExpression": "attribute_not_exists(pk)",
                }
            },
        ]
        if req.approved_by == "agent":
            cap = self.config_lookup(req.shop_id).daily_auto_cap_cents
            day = self.clock().astimezone(LIMA).date().isoformat()
            items.append(
                {
                    "Update": {
                        "TableName": self.table.name,
                        "Key": {"pk": f"daily#{req.shop_id}#{day}"},
                        "UpdateExpression": "ADD total_cents :a",
                        "ConditionExpression": "attribute_not_exists(total_cents) OR total_cents <= :limit",
                        "ExpressionAttributeValues": {
                            ":a": req.amount_cents,
                            ":limit": cap - req.amount_cents,
                        },
                    }
                }
            )
        try:
            self.table.meta.client.transact_write_items(TransactItems=items)
        except ClientError as e:
            if e.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            codes = [r.get("Code") for r in e.response.get("CancellationReasons", [])]
            if codes and codes[0] == "ConditionalCheckFailed":  # same idempotency key raced us
                return self.payout(req)
            if len(codes) > 1 and codes[1] == "ConditionalCheckFailed":
                return self._reject(req, "already_refunded")
            if len(codes) > 2 and codes[2] == "ConditionalCheckFailed":
                return self._reject(req, "daily_cap")
            return self._reject(req, "conflict")
        meta = {
            "approver": req.approved_by,
            "idempotency_key": req.idempotency_key,
            "audit_id": self._audit(req, result),
            "items_written": ["idem", "payout"] + (["daily"] if req.approved_by == "agent" else []),
        }
        if req.approved_by == "agent":
            meta["daily_cap_cents"] = cap
            try:  # display only, read after commit (may include a concurrent payout); the money already moved
                daily = self.table.get_item(Key={"pk": f"daily#{req.shop_id}#{day}"}, ConsistentRead=True)
                meta["daily_used_cents"] = int(daily.get("Item", {}).get("total_cents", 0))
            except ClientError:
                pass
        return replace(result, meta=meta)

    def _precheck(self, req: PayoutRequest) -> str | None:
        if req.amount_cents <= 0:
            return "invalid_amount"
        p = self.payment_lookup(req.shop_id, req.payment_id)
        if p is None or p.shop_id != req.shop_id:
            return "payment_not_found"
        if p.payer_token != req.payer_token:
            return "payer_mismatch"
        if req.amount_cents > p.amount_cents:
            return "exceeds_payment"
        if req.approved_by == "agent":
            cfg = self.config_lookup(req.shop_id)
            if req.amount_cents > cfg.auto_cap_cents:
                return "over_agent_cap"
            if req.amount_cents > cfg.daily_auto_cap_cents:
                return "daily_cap"
        return None

    def _reject(self, req: PayoutRequest, reason: str) -> PayoutResult:
        result = PayoutResult("rejected", None, reason)
        audit_id = self._audit(req, result)
        return replace(result, meta={"approver": req.approved_by, "audit_id": audit_id})

    def _audit(self, req: PayoutRequest, result: PayoutResult) -> str:
        audit_id = f"audit#{uuid.uuid4().hex}"
        self.audit.put_item(
            Item={
                "pk": audit_id,
                "at": self.clock().astimezone(UTC).isoformat(),
                "result": result.status,
                **_ddb({k: v for k, v in asdict(result).items() if k not in ("status", "meta")}),
                **_ddb(asdict(req)),
            },
            ConditionExpression="attribute_not_exists(pk)",
        )
        return audit_id


def _ddb(d: dict) -> dict:
    return {k: v for k, v in d.items() if v is not None}


def _request_hash(req: PayoutRequest) -> str:
    return hashlib.sha256(json.dumps(asdict(req), sort_keys=True).encode()).hexdigest()
