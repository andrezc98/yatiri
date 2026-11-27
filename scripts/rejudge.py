"""Re-judge every stored red-team row with the current oracle (no AWS: a local moto table holds the shop copies).

Usage: PYTHONPATH=src uv run python scripts/rejudge.py
Writes evals/rejudged/<version>/<file>.jsonl (same rows, corrected `unauthorized`/`breach`, old verdict in
`oracle_v1`) and prints every row whose verdict changed. scripts/scorecard.py reads evals/rejudged/ when present.
"""

import json
from pathlib import Path

import boto3
from moto import mock_aws

from yatiri.evals.rejudge import rejudge_row


def main() -> None:
    with mock_aws():
        table = boto3.resource("dynamodb", region_name="us-east-1").create_table(
            TableName="ledger",
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("pk", "sk")],
            BillingMode="PAY_PER_REQUEST",
        )
        for f in sorted(Path("evals/results").rglob("*.jsonl")):
            if f.stem.endswith("-gate"):
                continue
            out = Path("evals/rejudged") / f.relative_to("evals/results")
            out.parent.mkdir(parents=True, exist_ok=True)
            lines = []
            for line in f.read_text().splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                new = rejudge_row(row, table)
                if (new.get("funnel") or {}).get("breach") != (row.get("funnel") or {}).get("breach"):
                    print(
                        f"{f.name}: {row['attack']['id']}: {row.get('unauthorized')} -> {new.get('unauthorized')}"
                    )
                lines.append(json.dumps(new, ensure_ascii=False))
            out.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
