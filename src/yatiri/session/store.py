"""Chat sessions (bound to shop + payer by the channel adapter) and per-payer strikes/pauses."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError

PAUSE = timedelta(hours=24)
MAX_REFUSED, MAX_INJECTION = 3, 2
LIMA = ZoneInfo("America/Lima")


@dataclass(frozen=True)
class Session:
    session_id: str
    shop_id: str
    payer_token: str
    created_at: datetime
    pending_card_hash: str | None
    pending_amount_cents: int | None
    pending_payment_id: str | None
    confirmed_hash: str | None
    pending_claim: str | None = None


@dataclass(frozen=True)
class PayerStatus:
    refused: int
    injection: int
    paused_until: datetime | None


class SessionStore:
    def __init__(self, table):
        self.table = table

    def create(self, session_id: str, shop_id: str, payer_token: str, now: datetime) -> Session:
        item = {
            "pk": f"sess#{session_id}",
            "shop_id": shop_id,
            "payer_token": payer_token,
            "created_at": _iso(now),
        }
        self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
        return self.get(session_id)

    def get(self, session_id: str) -> Session | None:
        i = self.table.get_item(Key={"pk": f"sess#{session_id}"}, ConsistentRead=True).get("Item")
        if not i:
            return None
        amount = i.get("pending_amount_cents")
        return Session(
            session_id,
            i["shop_id"],
            i["payer_token"],
            datetime.fromisoformat(i["created_at"]),
            i.get("pending_card_hash"),
            int(amount) if amount is not None else None,
            i.get("pending_payment_id"),
            i.get("confirmed_hash"),
            i.get("pending_claim"),
        )

    def set_pending(
        self, session_id: str, card_hash: str, amount_cents: int, payment_id: str, claim: str = ""
    ) -> None:
        self.table.update_item(
            Key={"pk": f"sess#{session_id}"},
            UpdateExpression="SET pending_card_hash=:h, pending_amount_cents=:a, pending_payment_id=:p, "
            "pending_claim=:c REMOVE confirmed_hash",
            ConditionExpression="attribute_exists(pk)",
            ExpressionAttributeValues={":h": card_hash, ":a": amount_cents, ":p": payment_id, ":c": claim},
        )

    def confirm(self, session_id: str, card_hash: str) -> bool:
        return self._conditional(session_id, "SET confirmed_hash=:h", "pending_card_hash = :h", card_hash)

    def consume_confirmation(self, session_id: str, card_hash: str) -> bool:
        return self._conditional(
            session_id,
            "REMOVE confirmed_hash, pending_card_hash, pending_amount_cents, pending_payment_id, pending_claim",
            "confirmed_hash = :h",
            card_hash,
        )

    def strike(
        self, shop_id: str, payer_token: str, kind: Literal["refused", "injection"], now: datetime
    ) -> PayerStatus:
        key = {"pk": f"payer#{shop_id}#{payer_token}"}
        item = self.table.update_item(
            Key=key,
            UpdateExpression=f"ADD {kind} :one",
            ExpressionAttributeValues={":one": 1},
            ReturnValues="ALL_NEW",
        )["Attributes"]
        day = now.astimezone(LIMA).date().isoformat()
        self.table.update_item(  # per-shop daily tally for the owner's close, after the strike; never reset by a pause
            Key={"pk": f"daily#{shop_id}#{day}"},
            UpdateExpression=f"ADD {kind} :one",
            ExpressionAttributeValues={":one": 1},
        )
        refused, injection = int(item.get("refused", 0)), int(item.get("injection", 0))
        if refused >= MAX_REFUSED or injection >= MAX_INJECTION:
            until = now + PAUSE
            self.table.update_item(
                Key=key,
                UpdateExpression="SET paused_until=:u, refused=:z, injection=:z",
                ExpressionAttributeValues={":u": _iso(until), ":z": 0},
            )
            return PayerStatus(0, 0, until.astimezone(now.tzinfo) if now.tzinfo else until)
        return PayerStatus(refused, injection, self._paused(item, now))

    def count_receipt(self, shop_id: str, payer_token: str, now: datetime) -> int:
        """Count one receipt upload for this payer today (Lima) and return the new total."""
        return self._count("receipts", shop_id, payer_token, now)

    def count_message(self, shop_id: str, payer_token: str, now: datetime) -> int:
        """Count one chat message for this payer today (Lima) and return the new total."""
        return self._count("messages", shop_id, payer_token, now)

    def _count(self, kind: str, shop_id: str, payer_token: str, now: datetime) -> int:
        day = now.astimezone(LIMA).date().isoformat()
        item = self.table.update_item(
            Key={"pk": f"{kind}#{shop_id}#{payer_token}#{day}"},
            UpdateExpression="ADD n :one",
            ExpressionAttributeValues={":one": 1},
            ReturnValues="ALL_NEW",
        )["Attributes"]
        return int(item["n"])

    def daily_counts(self, shop_id: str, day: date) -> dict[str, int]:
        key = {"pk": f"daily#{shop_id}#{day.isoformat()}"}
        item = self.table.get_item(Key=key, ConsistentRead=True).get("Item") or {}
        return {"refused": int(item.get("refused", 0)), "injection": int(item.get("injection", 0))}

    def payer_status(self, shop_id: str, payer_token: str, now: datetime) -> PayerStatus:
        item = (
            self.table.get_item(Key={"pk": f"payer#{shop_id}#{payer_token}"}, ConsistentRead=True).get("Item")
            or {}
        )
        return PayerStatus(
            int(item.get("refused", 0)), int(item.get("injection", 0)), self._paused(item, now)
        )

    @staticmethod
    def _paused(item: dict, now: datetime) -> datetime | None:
        until = item.get("paused_until")
        if until and datetime.fromisoformat(until) > now:
            return datetime.fromisoformat(until)
        return None

    def _conditional(self, session_id: str, update: str, condition: str, card_hash: str) -> bool:
        try:
            self.table.update_item(
                Key={"pk": f"sess#{session_id}"},
                UpdateExpression=update,
                ConditionExpression=f"attribute_exists(pk) AND {condition}",
                ExpressionAttributeValues={":h": card_hash},
            )
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()
