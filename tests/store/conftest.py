import boto3
import pytest
from moto import mock_aws


@pytest.fixture
def ledger_table():
    with mock_aws():
        r = boto3.resource("dynamodb", region_name="us-east-1")
        yield r.create_table(
            TableName="yatiri-ledger",
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
