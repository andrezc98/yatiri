import boto3
import pytest
from moto import mock_aws


@pytest.fixture
def ddb():
    with mock_aws():
        r = boto3.resource("dynamodb", region_name="us-east-1")
        for name in ("pagos", "pagos-audit"):
            r.create_table(
                TableName=name,
                KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
        yield r
