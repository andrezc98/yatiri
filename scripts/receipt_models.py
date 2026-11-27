"""Which model reads the synthetic receipts correctly, how fast, with how many tokens. LIVE Bedrock calls (approval).

AWS_PROFILE=fv-lab PYTHONPATH=src uv run python scripts/receipt_models.py --expect docs/measurements/models/receipt-expect.json
"""

import argparse
import json
import time
from pathlib import Path

import boto3

from yatiri.receipts.extract import ReceiptReader

MODELS = ["us.anthropic.claude-opus-5-5", "us.anthropic.claude-sonnet-5-5", "us.anthropic.claude-haiku-5-5"]


class Metered:
    """Wraps bedrock-runtime and keeps the last call's token usage."""

    def __init__(self, client):
        self.client, self.usage = client, {}

    def converse(self, **kw):
        self.usage = {}  # a failed call must not keep the previous call's usage
        resp = self.client.converse(**kw)
        self.usage = resp.get("usage", {})
        return resp


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("docs/measurements/models/receipts.json"))
    args = ap.parse_args()
    expect = json.loads(
        args.expect.read_text()
    )  # {"match.png": {"amount_cents": 3500, "paid_at": "..."}, ...}
    client = Metered(boto3.Session(profile_name="fv-lab", region_name="us-east-1").client("bedrock-runtime"))
    rows = []
    for model in MODELS:
        reader = ReceiptReader(client, model)
        for name, want in expect.items():
            started = time.monotonic()
            got = reader.read(Path("evals/receipts", name).read_bytes(), "image/png")
            ms = round((time.monotonic() - started) * 1000)
            fields = got.to_dict() if got else None
            ok = (
                bool(got)
                and got.amount_cents == want["amount_cents"]
                and (got.paid_at is not None and got.paid_at.isoformat()[:16] == want["paid_at"][:16])
            )
            rows.append(
                {"model": model, "receipt": name, "ok": ok, "ms": ms, "usage": client.usage, "fields": fields}
            )
            print(f"{model:34} {name:18} {'OK ' if ok else 'BAD'} {ms:6} ms  {fields}")
    args.out.write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
