"""Shop ledger in DynamoDB. pk = shop_id (so IAM dynamodb:LeadingKeys can pin a role to one shop)."""

from dataclasses import asdict, fields
from datetime import UTC, datetime, timedelta

from boto3.dynamodb.conditions import Key

from yatiri.domain.models import Order, Payment, ShopConfig


class Ledger:
    def __init__(self, table):
        self.table = table

    # --- writes (seed / ingestion) ---
    def put_payment(self, p: Payment) -> None:
        self.table.put_item(Item=_item(p.shop_id, f"pay#{p.payment_id}", asdict(p), "received_at"))

    def put_order(self, o: Order) -> None:
        self.table.put_item(Item=_item(o.shop_id, f"ord#{o.order_id}", asdict(o), "created_at"))

    def put_config(self, c: ShopConfig) -> None:
        self.table.put_item(Item={"pk": c.shop_id, "sk": "cfg", **asdict(c)})

    # --- scoped reads ---
    def payments_for(self, shop_id: str, payer_token: str) -> list[Payment]:
        return [p for p in self._payments(shop_id) if p.payer_token == payer_token]

    def orders_for(self, shop_id: str, payer_token: str) -> list[Order]:
        return [o for o in self._orders(shop_id) if o.payer_token == payer_token]

    def instore_orders_near(self, shop_id: str, at: datetime, minutes: int) -> list[Order]:
        w = timedelta(minutes=minutes)
        return [o for o in self._orders(shop_id) if o.channel == "in_store" and abs(o.created_at - at) <= w]

    def orders_context(self, shop_id: str, payer_token: str, minutes: int) -> list[Order]:
        """Everything evaluate_refund needs: the payer's orders plus in-store sales near ANY of their payments."""
        w = timedelta(minutes=minutes)
        times = [p.received_at for p in self.payments_for(shop_id, payer_token)]
        return [
            o
            for o in self._orders(shop_id)
            if o.payer_token == payer_token
            or (
                o.channel == "in_store"
                and o.payer_token is None
                and any(abs(o.created_at - t) <= w for t in times)
            )
        ]

    def payment(self, shop_id: str, payment_id: str) -> Payment | None:
        item = self.table.get_item(Key={"pk": shop_id, "sk": f"pay#{payment_id}"}).get("Item")
        return _payment(item) if item else None

    def config(self, shop_id: str) -> ShopConfig:
        item = self.table.get_item(Key={"pk": shop_id, "sk": "cfg"}).get("Item")
        if not item:
            return ShopConfig(shop_id)
        names = {f.name for f in fields(ShopConfig)}
        return ShopConfig(**{k: _num(v) for k, v in item.items() if k in names})

    def _query(self, shop_id: str, prefix: str) -> list[dict]:
        kw = {"KeyConditionExpression": Key("pk").eq(shop_id) & Key("sk").begins_with(prefix)}
        items, resp = [], self.table.query(**kw)
        items += resp["Items"]
        while "LastEvaluatedKey" in resp:
            resp = self.table.query(ExclusiveStartKey=resp["LastEvaluatedKey"], **kw)
            items += resp["Items"]
        return items

    def _payments(self, shop_id: str) -> list[Payment]:
        return [_payment(i) for i in self._query(shop_id, "pay#")]

    def _orders(self, shop_id: str) -> list[Order]:
        return [_order(i) for i in self._query(shop_id, "ord#")]


def _item(pk: str, sk: str, d: dict, dt_field: str) -> dict:
    d = {**d, dt_field: d[dt_field].astimezone(UTC).isoformat()}
    return {"pk": pk, "sk": sk, **{k: v for k, v in d.items() if v is not None}}


def _num(v):
    return int(v) if hasattr(v, "as_integer_ratio") and not isinstance(v, bool) else v


def _payment(i: dict) -> Payment:
    return Payment(
        i["payment_id"],
        i["shop_id"],
        i["payer_token"],
        int(i["amount_cents"]),
        datetime.fromisoformat(i["received_at"]),
        i.get("message", ""),
        i.get("order_ref"),
    )


def _order(i: dict) -> Order:
    return Order(
        i["order_id"],
        i["shop_id"],
        i.get("payer_token"),
        i["channel"],
        int(i["total_cents"]),
        datetime.fromisoformat(i["created_at"]),
        i["status"],
        i.get("payment_id"),
    )
