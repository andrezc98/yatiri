"""Seed the demo ledger (two fictional shops). Usage: AWS_PROFILE=fv-lab uv run python scripts/seed.py"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import boto3

from yatiri.store.seed import seed

out = json.loads(Path(os.environ.get("YATIRI_OUTPUTS", "infra/outputs.json")).read_text())
table = (
    boto3.Session(profile_name="fv-lab", region_name="us-east-1")
    .resource("dynamodb")
    .Table(out["YatiriData"]["LedgerTableName"])
)
info = seed(table, datetime.now(UTC))
print(
    json.dumps(
        {"shops": info["shops"], "payers": info["payer_tokens"], "cases": len(info["cases"])}, indent=2
    )
)
