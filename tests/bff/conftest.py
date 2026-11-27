import boto3
import pytest
from moto import mock_aws


def _table(r, name, keys):
    return r.create_table(
        TableName=name,
        KeySchema=[{"AttributeName": k, "KeyType": t} for k, t in keys],
        AttributeDefinitions=[{"AttributeName": k, "AttributeType": "S"} for k, _ in keys],
        BillingMode="PAY_PER_REQUEST",
    )


@pytest.fixture
def aws():
    with mock_aws():
        r = boto3.resource("dynamodb", region_name="us-east-1")
        yield {
            "ledger": _table(r, "yatiri-ledger", [("pk", "HASH"), ("sk", "RANGE")]),
            "sessions": _table(r, "yatiri-sessions", [("pk", "HASH")]),
            "trace": _table(r, "yatiri-trace", [("session_id", "HASH"), ("sk", "RANGE")]),
            "cases": _table(r, "yatiri-cases", [("shop_id", "HASH"), ("case_id", "RANGE")]),
            "pagos": _table(r, "yatiri-pagos", [("pk", "HASH")]),
            "audit": _table(r, "yatiri-pagos-audit", [("pk", "HASH")]),
        }
