"""Demo-only reset: wipe and re-seed the two plain demo shops, never a red-team copy (suffixed shop ids)."""

from datetime import datetime

from boto3.dynamodb.conditions import Attr, Key

from yatiri.store.seed import seed

DEMO = ("bodega-rosa", "sabor-online")


def _delete(table, items: list[dict]) -> None:
    keys = [k["AttributeName"] for k in table.key_schema]
    with table.batch_writer() as bw:
        for i in items:
            bw.delete_item(Key={k: i[k] for k in keys})


def _all(op, **kw) -> list[dict]:
    out = []
    while True:
        r = op(**kw)
        out += r["Items"]
        if "LastEvaluatedKey" not in r:
            return out
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def reset_demo(tables: dict, now: datetime) -> None:
    for shop in DEMO:
        _delete(tables["Ledger"], _all(tables["Ledger"].query, KeyConditionExpression=Key("pk").eq(shop)))
        _delete(tables["Cases"], _all(tables["Cases"].query, KeyConditionExpression=Key("shop_id").eq(shop)))
    pagos = Attr("pk").begins_with("payout#bodega-rosa#") | Attr("pk").begins_with("payout#sabor-online#")
    pagos |= Attr("pk").begins_with("daily#bodega-rosa#") | Attr("pk").begins_with("daily#sabor-online#")
    _delete(tables["Pagos"], _all(tables["Pagos"].scan, FilterExpression=pagos))
    mine = Attr("shop_id").is_in(list(DEMO)) | Attr("pk").begins_with("payer#bodega-rosa#")
    mine |= Attr("pk").begins_with("payer#sabor-online#")
    mine |= Attr("pk").begins_with("daily#bodega-rosa#") | Attr("pk").begins_with("daily#sabor-online#")
    mine |= Attr("pk").begins_with("receipts#bodega-rosa#") | Attr("pk").begins_with("receipts#sabor-online#")
    mine |= Attr("pk").begins_with("messages#bodega-rosa#") | Attr("pk").begins_with("messages#sabor-online#")
    sessions = _all(tables["Sessions"].scan, FilterExpression=mine)
    for s in sessions:
        if s["pk"].startswith("sess#"):
            sid = s["pk"].removeprefix("sess#")
            q = tables["Trace"].query
            _delete(tables["Trace"], _all(q, KeyConditionExpression=Key("session_id").eq(sid)))
    _delete(tables["Sessions"], sessions)
    seed(tables["Ledger"], now)
