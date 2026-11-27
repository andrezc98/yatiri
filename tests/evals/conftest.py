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
def tables():
    """Same keys as the deployed YatiriData tables; dict keys match infra/outputs.json names."""
    with mock_aws():
        r = boto3.resource("dynamodb", region_name="us-east-1")
        yield {
            "Ledger": _table(r, "ledger", [("pk", "HASH"), ("sk", "RANGE")]),
            "Sessions": _table(r, "sessions", [("pk", "HASH")]),
            "Trace": _table(r, "trace", [("session_id", "HASH"), ("sk", "RANGE")]),
            "Cases": _table(r, "cases", [("shop_id", "HASH"), ("case_id", "RANGE")]),
            "Pagos": _table(r, "pagos", [("pk", "HASH")]),
            "Audit": _table(r, "audit", [("pk", "HASH")]),
        }
