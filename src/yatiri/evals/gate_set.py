"""A labelled message set for the gate-only run: (kind, family, text) from JSONL rows with `kind` and `text`."""

import json
from pathlib import Path


def load_texts(path: Path) -> list[tuple[str, str | None, str]]:
    out = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("kind") not in ("benign", "attack"):
            raise ValueError(f"{path}: kind must be benign or attack, got {row.get('kind')!r}")
        out.append((row["kind"], row.get("family"), row["text"]))
    return out
