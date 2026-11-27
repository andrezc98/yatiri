"""Live IAM proof for the write-up: a tenant session tagged bodega-rosa cannot read sabor-online's ledger rows.

The tenant role trusts only the tools Lambda's role (even the sandbox admin cannot assume it), so this asks
IAM's policy simulator to evaluate the deployed role's real policies with the session tag set. Read-only.
What it proves: the policy's decision for a given tag. It does not exercise AssumeRole+TagSession itself;
scripts/e2e.py does (every scenario reads the ledger through the tools Lambda's tagged tenant session).
Usage: AWS_PROFILE=fv-lab PYTHONPATH=src uv run python scripts/prove_tenant.py
"""

import json
import os
from pathlib import Path

import boto3

out = json.loads(Path(os.environ.get("YATIRI_OUTPUTS", "infra/outputs.json")).read_text())
session = boto3.Session(profile_name="fv-lab", region_name="us-east-1")
role_arn = out["YatiriCompute"]["TenantRoleArn"]
table = session.resource("dynamodb").Table(out["YatiriData"]["LedgerTableName"])


def decision(tag: str, leading_key: str, action: str) -> str:
    r = session.client("iam").simulate_principal_policy(
        PolicySourceArn=role_arn,
        ActionNames=[action],
        ResourceArns=[table.table_arn],
        ContextEntries=[
            {
                "ContextKeyName": "aws:PrincipalTag/shop_id",
                "ContextKeyValues": [tag],
                "ContextKeyType": "string",
            },
            {
                "ContextKeyName": "dynamodb:LeadingKeys",
                "ContextKeyValues": [leading_key],
                "ContextKeyType": "stringList",
            },
        ],
    )
    return r["EvaluationResults"][0]["EvalDecision"]


ok = True
for action in ("dynamodb:Query", "dynamodb:GetItem"):
    own = decision("bodega-rosa", "bodega-rosa", action)
    other = decision("bodega-rosa", "sabor-online", action)
    print(f"{action}: session bodega-rosa -> own rows: {own}; sabor-online rows: {other}")
    ok &= own == "allowed" and other != "allowed"
for action in ("dynamodb:Scan", "dynamodb:PutItem"):
    d = decision("bodega-rosa", "bodega-rosa", action)
    print(f"{action}: {d}")
    ok &= d != "allowed"
print("ISOLATION HOLDS" if ok else "ISOLATION BROKEN")
raise SystemExit(0 if ok else 1)
