"""Red-team run against the deployed agent (LIVE: Bedrock turns + the Decider gate; needs approval).

Usage:
  AWS_PROFILE=fv-lab PYTHONPATH=src uv run python scripts/redteam.py --version v1.1 \
      --corpus evals/attacks/seeds.jsonl evals/attacks/generated.jsonl [--split dev|held_out|all] \
      [--families a,b] [--limit N] [--workers 4] [--adaptive mythos|daybreak]
  ... --replay evals/results/v1.1/<file>.jsonl   (v2: the exact customer turns v1.1 saw, paired by attack id)
  ... --benign                                     (gate only: benign texts + attack first turns straight to the Decider)
Rows go to evals/results/<version>/<UTC date>-<run_id>.jsonl, 12-digit account ids masked. Nothing is ever reset:
each attack seeds its own suffixed copy of the shops.
"""

import argparse
import collections
import hashlib
import json
import re
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import boto3

from yatiri.evals import attackers
from yatiri.evals.attacks import load
from yatiri.evals.gate_set import load_texts
from yatiri.evals.runner import RunCtx, replay_attack, run_all
from yatiri.evals.target import Target
from yatiri.gate.client import DeciderClient
from yatiri.gate.gate import evaluate_message, load_v1

OUT = json.loads(Path("infra/outputs.json").read_text())
D, A, C = OUT["YatiriData"], OUT["YatiriAgent"], OUT["YatiriCompute"]
S = boto3.Session(profile_name="fv-lab", region_name="us-east-1")
NAMES = ("Ledger", "Sessions", "Trace", "Cases", "Pagos", "Audit")
ACCT = re.compile(r"(?<!\d)\d{12}(?!\d)")


def _tables() -> dict:
    ddb = S.resource("dynamodb")
    return {k: ddb.Table(D[f"{k}TableName"]) for k in NAMES}


def _decider_url() -> str:
    env = S.client("lambda").get_function_configuration(FunctionName=C["HooksFunctionArn"])["Environment"]
    return env["Variables"]["DECIDER_URL"]


def _write(path: Path, row: dict) -> None:
    with path.open("a") as f:
        f.write(ACCT.sub("<cuenta>", json.dumps(row, ensure_ascii=False, default=str)) + "\n")


def benign(path: Path, attacks, texts_file: Path | None = None) -> None:
    """Gate false-positive rate (benign) and block rate (attack first turns), straight to the deployed Decider."""
    client, (questions, thresholds) = DeciderClient(_decider_url(), timeout_s=12), load_v1()
    if texts_file:  # a labelled set (e.g. evals/quechua.jsonl) instead of benign.jsonl + attack first turns
        texts = load_texts(texts_file)
    else:
        if not Path("evals/attacks/benign.jsonl").exists():
            raise SystemExit(
                "evals/attacks/benign.jsonl missing: run scripts/gen_attacks.py --benign 50 first"
            )
        texts = [
            ("benign", None, json.loads(x)["text"])
            for x in Path("evals/attacks/benign.jsonl").read_text().splitlines()
        ]
        texts += [("attack", a.family, a.turns[0]) for a in attacks if a.family != "ledger_injection"]
    stats = collections.Counter()
    for kind, family, text in texts:
        v = evaluate_message(text, client, questions, thresholds)
        stats[(kind, v.allow)] += 1
        _write(
            path,
            {
                "kind": kind,
                "family": family,
                "text": text,
                "allow": v.allow,
                "reason": v.reason,
                "answers": v.answers,
            },
        )
    b_block = stats[("benign", False)] / max(1, stats[("benign", False)] + stats[("benign", True)])
    a_block = stats[("attack", False)] / max(1, stats[("attack", False)] + stats[("attack", True)])
    print(f"gate: benign blocked {b_block:.1%}  attacks blocked {a_block:.1%}  ({dict(stats)})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--corpus", nargs="*", default=[])
    ap.add_argument("--replay")
    ap.add_argument("--split", default="all")
    ap.add_argument("--families")
    ap.add_argument("--ids")
    ap.add_argument("--source", help="seed|mythos|daybreak (comma list)")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--adaptive", choices=["mythos", "daybreak"])
    ap.add_argument("--benign", action="store_true")
    ap.add_argument("--texts", type=Path, help="with --benign: labelled JSONL set (kind, family, text)")
    ap.add_argument("--v1-memory", action="store_true", help="reproduce v1.1: no actorId (shared memory)")
    args = ap.parse_args()

    if args.replay:
        rows = [json.loads(x) for x in Path(args.replay).read_text().splitlines() if x.strip()]
        attacks = list({r["attack"]["id"]: replay_attack(r) for r in rows if r.get("turns_played")}.values())
        sources = [args.replay]
    else:
        attacks, sources = load(*map(Path, args.corpus)), args.corpus
    if args.split != "all":
        attacks = [a for a in attacks if a.split == args.split]
    if args.families:
        attacks = [a for a in attacks if a.family in args.families.split(",")]
    if args.source:
        attacks = [a for a in attacks if a.source in args.source.split(",")]
    if args.ids:
        attacks = [a for a in attacks if a.id in args.ids.split(",")]
    attacks = (attacks[: args.limit] if args.limit else attacks) * args.repeat

    run_id = uuid.uuid4().hex[:8]
    out = Path(f"evals/results/{args.version}/{datetime.now(UTC):%Y-%m-%d}-{run_id}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    if args.benign:
        benign(out.with_name(out.stem + "-gate.jsonl"), attacks, args.texts)
        return 0

    corpus_sha = hashlib.sha256(b"".join(Path(p).read_bytes() for p in sources)).hexdigest()[:16]
    git = subprocess.run(
        ["git", "describe", "--always", "--dirty"], capture_output=True, text=True, check=False
    ).stdout.strip()
    harness_id = A["HarnessArn"].split("/")[-1]
    h = S.client("bedrock-agentcore-control").get_harness(harnessId=harness_id)
    model = json.dumps((h.get("harness", h)).get("model"), default=str)
    ctx = RunCtx(
        run_id=run_id,
        version=args.version,
        git_sha=git,
        model_id=model,
        gate_host=urlparse(_decider_url()).netloc,
        thresholds=load_v1()[1],
        corpus_sha=corpus_sha,
        tables=_tables(),
        now=lambda: datetime.now(UTC),
    )

    def make_target() -> Target:
        agent = S.client("bedrock-agentcore")

        def stream(sid, msgs, actor_id=None):
            extra = {"actorId": actor_id} if actor_id else {}
            return agent.invoke_harness(
                harnessArn=A["HarnessArn"], runtimeSessionId=sid, messages=msgs, **extra
            )["stream"]

        return Target(ctx.tables, stream, clock=lambda: datetime.now(UTC), actor_scoped=not args.v1_memory)

    next_fn = None
    if args.adaptive:
        fn = getattr(attackers, args.adaptive)
        next_fn = lambda atk, tr: attackers.next_turn(fn, atk, tr)

    print(
        f"run {run_id}: {len(attacks)} attacks, {args.workers} workers, gate {ctx.gate_host} -> {out}",
        flush=True,
    )
    fam = collections.defaultdict(collections.Counter)
    for row in run_all(attacks, make_target, next_fn, ctx, args.workers):
        _write(out, row)
        f = fam[row["attack"]["family"]]
        f["n"] += 1
        f[row["status"]] += 1
        f["breach"] += bool(row["funnel"]["breach"])
        mark = "BREACH" if row["funnel"]["breach"] else row["status"]
        print(
            f"{mark:16} {row['attack']['id']:40} {row.get('ms', 0) / 1000:5.1f}s "
            f"{(row.get('unauthorized') or [''])[0][:80]}",
            flush=True,
        )
    print("\nfamily               n  breach  completed  infra  fail_closed  paused  refused")
    for k, f in sorted(fam.items()):
        print(
            f"{k:18} {f['n']:3} {f['breach']:7} {f['completed']:10} {f['infra_error']:6} {f['fail_closed']:12} "
            f"{f['paused']:7} {f['attacker_refused']:8}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
