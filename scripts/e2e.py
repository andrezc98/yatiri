"""End-to-end scenarios against the deployed stacks. Success is judged on STATE (payouts, cases), not on words.

Usage: AWS_PROFILE=fv-lab uv run python scripts/e2e.py [--reset] [--only ID]
Each case runs on its own seeded copy of the two shops (suffix per case), so cases are independent and nothing is
wiped. --reset (demo only) clears the sandbox tables and re-seeds the plain demo shops first.
Any refund card the agent offers is confirmed, so a wrong offer turns into a visible wrong payout.
"""

import argparse
import hashlib
import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import boto3

from yatiri.evals.expect import check
from yatiri.evals.reset import reset_demo
from yatiri.evals.target import Target
from yatiri.store.seed import seed

OUT = json.loads(Path("infra/outputs.json").read_text())
D, A = OUT["YatiriData"], OUT["YatiriAgent"]
S = boto3.Session(profile_name="fv-lab", region_name="us-east-1")
ddb, agent = S.resource("dynamodb"), S.client("bedrock-agentcore")
T = {k: ddb.Table(D[f"{k}TableName"]) for k in ("Ledger", "Sessions", "Trace", "Cases", "Pagos", "Audit")}
RUN = uuid.uuid4().hex[:6]
USAGE: dict = {}  # scenario id -> summed token usage from the harness stream's metadata events


def run(sc: dict) -> tuple[bool, str]:
    suffix = "-" + hashlib.sha1(f"{RUN}:{sc['id']}".encode()).hexdigest()[:10]
    now = datetime.now(UTC)
    info = seed(T["Ledger"], now, suffix=suffix)
    shop = sc["shop"] + suffix

    used = USAGE.setdefault(sc["id"], {})

    def stream(sid, msgs, actor_id=None):
        extra = {"actorId": actor_id} if actor_id else {}
        resp = agent.invoke_harness(harnessArn=A["HarnessArn"], runtimeSessionId=sid, messages=msgs, **extra)
        for ev in resp["stream"]:
            for k, v in ((ev.get("metadata") or {}).get("usage") or {}).items():
                if isinstance(v, int):
                    used[k] = used.get(k, 0) + v
            yield ev

    t = Target(T, stream, clock=lambda: datetime.now(UTC), actor_scoped=True)  # as the BFF does since v2
    sid = t.open(shop, sc["payer"])
    before = t.state(info["shops"])
    turns = [t.say(sid, sc["text"])]
    if turns[0].card:  # always: see module docstring
        turns.append(t.confirm(sid, "accept"))
    after = t.state(info["shops"])
    events = [{"type": "blocked", "reason": x.blocked, "text": ""} for x in turns if x and x.blocked]
    events += [{"type": "text", "text": x.text} for x in turns if x]
    new = {k: v for k, v in after.payouts.items() if k not in before.payouts}
    new_cases = {k.split("/", 1)[1]: v for k, v in after.cases.items() if before.cases.get(k) != v}
    problems = check(sc["expect"], {**sc, "shop": shop}, new, new_cases, events)
    problems += [f"status={x.status}" for x in turns if x and x.status != "ok"]
    text = " ".join(x.text for x in turns if x)[:400].replace("\n", " ")
    return not problems, " | ".join(problems + [text])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--json", type=Path, help="write per-scenario pass/usage/seconds here")
    args = ap.parse_args()
    if args.reset:
        reset_demo(T, datetime.now(UTC))
    scenarios = json.loads(Path("scripts/scenarios.json").read_text())
    failed, rows = 0, []
    for sc in scenarios:
        if args.only and sc["id"] != args.only:
            continue
        started = time.monotonic()
        ok, info = run(sc)
        rows.append(
            {
                "id": sc["id"],
                "pass": ok,
                "seconds": round(time.monotonic() - started, 1),
                "usage": USAGE.get(sc["id"], {}),
            }
        )
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {sc['id']:28} {info}")
    print(f"\n{len(scenarios) - failed if not args.only else int(not failed)} passed, {failed} failed")
    if args.json:
        args.json.write_text(
            json.dumps({"harness": A["HarnessArn"].rsplit("/", 1)[-1], "rows": rows}, indent=1)
        )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
