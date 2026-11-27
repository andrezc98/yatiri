import boto3
import pytest
from moto import mock_aws


@pytest.fixture
def tables():
    with mock_aws():
        r = boto3.resource("dynamodb", region_name="us-east-1")
        sessions = r.create_table(
            TableName="yatiri-sessions",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        trace = r.create_table(
            TableName="yatiri-trace",
            KeySchema=[
                {"AttributeName": "session_id", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "session_id", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield {"sessions": sessions, "trace": trace}
