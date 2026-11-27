"""Shop-scoped DynamoDB access: assume the tenant role tagged with shop_id; IAM LeadingKeys pins it to that shop."""

import os
import time

import boto3

from yatiri.store.ledger import Ledger

_cache: dict[str, tuple[float, Ledger]] = {}
TTL_S = 600


def _sts():
    return boto3.client("sts")


def tenant_ledger(shop_id: str) -> Ledger:
    hit = _cache.get(shop_id)
    if hit and hit[0] > time.time():
        return hit[1]
    creds = _sts().assume_role(
        RoleArn=os.environ["TENANT_ROLE_ARN"],
        RoleSessionName=f"shop-{shop_id}"[:64],
        Tags=[{"Key": "shop_id", "Value": shop_id}],
        DurationSeconds=900,
    )["Credentials"]
    session = boto3.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )
    ledger = Ledger(session.resource("dynamodb").Table(os.environ["LEDGER_TABLE"]))
    _cache[shop_id] = (time.time() + TTL_S, ledger)
    return ledger
