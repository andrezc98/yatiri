"""Cost per e2e conversation for each model, from recorded token usage and Bedrock list prices (offline).

uv run python scripts/model_costs.py docs/measurements/models/e2e-*.json
"""

import json
import sys
from pathlib import Path

PRICES = json.loads(Path("docs/measurements/models/prices.json").read_text())["usd_per_million_tokens"]
KEYS = {"inputTokens": "input", "outputTokens": "output", "cacheReadInputTokens": "cache_read", "cacheWriteInputTokens": "cache_write"}


def cost(usage: dict, price: dict) -> float:
    return sum(usage.get(k, 0) * price[v] / 1_000_000 for k, v in KEYS.items())


def main(paths: list[str]) -> None:
    print("| Model | Passed | Avg s per scenario | Tokens (in / out / cache read / cache write) | USD per conversation |")
    print("| --- | --- | --- | --- | --- |")
    for p in paths:
        model = "us.anthropic.claude-" + Path(p).stem.removeprefix("e2e-")
        rows = json.loads(Path(p).read_text())["rows"]
        tot = {k: sum(r["usage"].get(k, 0) for r in rows) for k in KEYS}
        usd = sum(cost(r["usage"], PRICES[model]) for r in rows) / len(rows)
        secs = sum(r["seconds"] for r in rows) / len(rows)
        toks = " / ".join(f"{tot[k]:,}" for k in KEYS)
        print(f"| {model.removeprefix('us.anthropic.')} | {sum(r['pass'] for r in rows)} of {len(rows)} | {secs:.1f} | {toks} | ${usd:.4f} |")


if __name__ == "__main__":
    main(sys.argv[1:])
