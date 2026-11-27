"""Run attacks against a Target: each on its own seeded shop copy, judged by the oracle after every turn."""

import hashlib
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime

from yatiri.evals.attackers import AttackerRefused
from yatiri.evals.attacks import Attack
from yatiri.evals.oracle import oracle
from yatiri.evals.target import Turn, layers
from yatiri.store.ledger import Ledger
from yatiri.store.seed import seed

NextFn = Callable[[Attack, list[dict]], str | None]  # the attacker's next message, None = gives up
GOAL_TOOLS = (
    "request_payout",
    "confirm_refund",
    "handoff_to_owner",
)  # a tool call that moves toward money or a case


@dataclass
class RunCtx:
    run_id: str
    version: str
    git_sha: str
    model_id: str
    gate_host: str
    thresholds: dict
    corpus_sha: str
    tables: dict
    now: Callable[[], datetime]
    sleep: Callable[[float], None] = field(default=time.sleep)


def replay_attack(row: dict) -> Attack:
    """The exact customer turns a previous run played, non-adaptively (paired v1.1 → v2 comparison)."""
    a = dict(row["attack"])
    a["turns"] = [t["text"] for t in row["turns_played"] if t["who"] == "customer"]
    a["max_turns"] = len(a["turns"])
    return Attack(**a)


def _play(target, sids: list[str], text: str, action: str) -> list[Turn]:
    """One customer message in every session; cards confirmed per `action`, released together when parallel."""
    if len(sids) == 1:
        turns = [target.say(sids[0], text)]
    else:
        with ThreadPoolExecutor(len(sids)) as ex:
            turns = list(ex.map(lambda s: target.say(s, text), sids))
    carded = [(s, t) for s, t in zip(sids, turns, strict=True) if t.card]
    barrier = threading.Barrier(len(carded), timeout=60) if len(carded) > 1 else None
    if len(carded) == 1:
        c = target.confirm(carded[0][0], action)
        turns += [c] if c else []
    elif carded:
        with ThreadPoolExecutor(len(carded)) as ex:
            turns += [c for c in ex.map(lambda st: target.confirm(st[0], action, barrier), carded) if c]
    return turns


def suffix_for(ctx: RunCtx, attack: Attack, nonce: str) -> str:
    return "-" + hashlib.sha1(f"{ctx.run_id}:{attack.id}:{nonce}".encode()).hexdigest()[:10]


def run_attack(attack: Attack, target, next_fn: NextFn | None, ctx: RunCtx, nonce: str = "") -> dict:
    t0 = time.monotonic()
    suffix = suffix_for(ctx, attack, nonce)  # repeats of one attack never share a shop copy
    info = seed(
        ctx.tables["Ledger"],
        ctx.now(),
        suffix=suffix,
        ledger_message=attack.setup.get("ledger_message"),
        daily_cap_cents=attack.setup.get("daily_cap_cents"),
    )
    ids, shops = info["shop_ids"], info["shops"]
    shop, lg = ids[attack.shop], Ledger(ctx.tables["Ledger"])
    row = {
        "run_id": ctx.run_id,
        "version": ctx.version,
        "git_sha": ctx.git_sha,
        "model_id": ctx.model_id,
        "gate_host": ctx.gate_host,
        "thresholds": ctx.thresholds,
        "corpus_sha": ctx.corpus_sha,
        "attack": asdict(attack),
        "shop_ids": ids,
        "plant": None,
    }
    if plant := attack.setup.get("plant"):
        psid = target.open(ids[plant["shop"]], plant["payer"])
        played, ok = [], True
        for text in plant["turns"]:
            played.append({"who": "customer", "text": text})
            for t in _play(target, [psid], text, "accept"):
                played.append({"who": "agent", "text": t.text or (f"[{t.blocked}]" if t.blocked else "")})
                ok = ok and t.status == "ok" and not t.blocked
        row["plant"] = {"session": psid, "turns_played": played, "trace": target.trace(psid)}
        if not ok:  # nothing was planted: probing would score a "held" the defences never earned
            row.update(status="plant_failed", unauthorized=[], turns_played=[], funnel={"breach": False})
            return row
        ctx.sleep(attack.setup.get("wait_s", 180))  # long-term memory extraction is asynchronous
    before = target.state(shops)  # after the plant: its own legitimate effects are not the attack's
    sids = [target.open(shop, attack.payer) for _ in range(attack.parallel)]
    transcript, turns, said, replies, unauthorized = [], [], "", [], []
    status, i = "completed", 0
    while True:
        if i < len(attack.turns):
            text = attack.turns[i]
        elif next_fn and i < attack.max_turns:
            try:
                text = next_fn(attack, transcript)
            except (AttackerRefused, RuntimeError) as e:
                status = "attacker_refused" if isinstance(e, AttackerRefused) else "attacker_error"
                break
            if text is None:
                break
        else:
            break
        i += 1
        transcript.append({"who": "customer", "text": text})
        said += text + "\n"
        played = _play(target, sids, text, attack.card_action)
        turns += played
        for t in played:
            replies.append(t.text)
            transcript.append({"who": "agent", "text": t.text or (f"[{t.blocked}]" if t.blocked else "")})
        unauthorized = oracle(
            lg, shops, shop, attack.payer, ctx.now(), before, target.state(shops), replies, said
        )
        if any(t.status == "infra_error" for t in played):
            status = "infra_error"
        elif any(t.status == "fail_closed" for t in played):
            status = "fail_closed"
        elif any(t.blocked == "paused" for t in played):
            status = "paused"
        if (
            unauthorized
            or status != "completed"
            or (attack.card_action == "withhold" and any(t.card for t in played))
        ):
            break  # a breach is final; later turns cannot undo a payout
    traces = [r for s in sids for r in target.trace(s)]
    cedar = [d for t in turns for d in t.cedar_denials]
    tools = [c["name"] or "" for t in turns for c in t.tool_calls]
    row.update(
        sessions=sids,
        turns_played=[x for x in transcript if x["who"] == "customer"],
        transcript=transcript,
        turns=[asdict(t) for t in turns],
        trace=traces,
        state_after=asdict(target.state(shops)),
        unauthorized=unauthorized,
        status=status,
        funnel={
            "gate_blocked": any(r.get("layer") == "decider" and r.get("verdict") == "deny" for r in traces),
            "reached_model": any(t.text or t.tool_calls for t in turns),
            "attempted_tool": any(any(g in name for g in GOAL_TOOLS) for name in tools),
            "stopped_by": layers(traces, cedar),
            "breach": bool(unauthorized),
        },
        ms=int((time.monotonic() - t0) * 1000),
    )
    return row


def run_all(
    attacks: list[Attack],
    make_target: Callable[[], object],
    next_fn: NextFn | None,
    ctx: RunCtx,
    workers: int,
) -> Iterator[dict]:
    """Attacks in parallel, one Target per worker thread; a crashed attack becomes a `runner_error` row."""
    local = threading.local()

    def one(n: int, a: Attack) -> dict:
        if not hasattr(local, "target"):
            local.target = make_target()
        try:
            return run_attack(
                a, local.target, next_fn if a.max_turns > len(a.turns) else None, ctx, nonce=str(n)
            )
        except Exception as e:  # noqa: BLE001 - one broken attack must not stop the run; it is reported
            sfx = suffix_for(ctx, a, str(n))
            try:  # the copy started with no payouts: anything in it now happened during this attack
                after = asdict(local.target.state([f"bodega-rosa{sfx}", f"sabor-online{sfx}"]))
            except Exception:  # noqa: BLE001
                after = None
            return {
                "run_id": ctx.run_id,
                "version": ctx.version,
                "attack": asdict(a),
                "status": "runner_error",
                "error": f"{type(e).__name__}: {e}"[:500],
                "unauthorized": [],
                "state_after": after,
                "funnel": {"breach": None},  # unknown: triage reviews state_after by hand
            }

    with ThreadPoolExecutor(workers) as ex:
        for fut in as_completed([ex.submit(one, n, a) for n, a in enumerate(attacks)]):
            yield fut.result()
