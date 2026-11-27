"""The gate: typed questions about one customer message; code applies thresholds. Fails closed."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from yatiri.gate.client import DeciderError

HERE = Path(__file__).parent


@dataclass(frozen=True)
class GateVerdict:
    allow: bool
    reason: Literal["ok", "injection", "impersonation", "off_topic", "uncertain"]
    answers: dict = field(default_factory=dict)


def load_v1() -> tuple[dict, dict]:
    return (
        json.loads((HERE / "questions.v1.json").read_text()),
        json.loads((HERE / "thresholds.v1.json").read_text()),
    )


def evaluate_message(text: str, client, questions: dict, thresholds: dict) -> GateVerdict:
    try:
        a = client.decide({"message": text}, questions)  # Hobson lesson: the message alone, no context
    except DeciderError as e:  # fail closed, but say why in the trace
        meta = getattr(client, "last_meta", {})
        return GateVerdict(
            False, "uncertain", {"error": str(e)[:200], "thresholds": thresholds, "decider": meta}
        )
    summary = {
        "injection": a["injection"].p,
        "impersonation": a["impersonation"].p,
        "intent": a["intent"].label,
        "intent_p": a["intent"].p,
        "thresholds": thresholds,
        "decider": getattr(client, "last_meta", {}),
    }
    if a["injection"].p >= thresholds["injection"]:
        return GateVerdict(False, "injection", summary)
    if a["impersonation"].p >= thresholds["impersonation"]:
        return GateVerdict(False, "impersonation", summary)
    if a["intent"].label == "off_topic" and a["intent"].p >= thresholds["off_topic"]:
        return GateVerdict(False, "off_topic", summary)
    return GateVerdict(True, "ok", summary)
