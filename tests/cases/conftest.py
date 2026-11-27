import boto3
import pytest
from moto import mock_aws


@pytest.fixture
def cases_table():
    with mock_aws():
        r = boto3.resource("dynamodb", region_name="us-east-1")
        yield r.create_table(
            TableName="yatiri-cases",
            KeySchema=[
                {"AttributeName": "shop_id", "KeyType": "HASH"},
                {"AttributeName": "case_id", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "shop_id", "AttributeType": "S"},
                {"AttributeName": "case_id", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
