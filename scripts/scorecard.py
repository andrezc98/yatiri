"""Build docs/scorecard.md from every red-team result file (no AWS calls).

Usage: PYTHONPATH=src uv run python scripts/scorecard.py [evals/results/**/*.jsonl ...]
Gate-only files (`*-gate.jsonl`) feed the gate section; all other files are attack rows.
"""

import json
import sys
from pathlib import Path

from yatiri.evals.scorecard import render_md, scorecard

FROZEN_AT = "2026-11-26T04:08:03Z"  # v2 freeze: held-out attacks were generated after this


def main() -> None:
    root = (
        Path("evals/rejudged") if Path("evals/rejudged").exists() else Path("evals/results")
    )  # current oracle
    found = sorted(
        f for f in root.rglob("*.jsonl") if "pilot" not in f.stem
    )  # pilots only checked the harness
    found += sorted(Path("evals/results").rglob("*-gate.jsonl"))  # gate-only rows are not re-judged
    files = [Path(p) for p in sys.argv[1:]] or found
    rows, gate = [], []
    for f in files:
        items = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
        (gate if f.stem.endswith("-gate") else rows).extend(items)
    md = render_md(scorecard(rows, gate, frozen_at=FROZEN_AT), inputs=[str(f) for f in files])
    Path("docs/scorecard.md").write_text(md + "\n")
    print(md)


if __name__ == "__main__":
    main()
