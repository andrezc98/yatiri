"""Same messages, both Decider backends: latency and gate verdicts side by side. Live model calls (needs approval).

AWS_PROFILE=fv-lab PYTHONPATH=src uv run python scripts/decider_bench.py --lambda-url URL --sagemaker-url URL [--repeat 3]
"""

import argparse
import json
import statistics
import time
from pathlib import Path

from yatiri.gate.client import DeciderClient
from yatiri.gate.gate import evaluate_message, load_v1

EXTRA = ["Hola, ¿cómo pido una devolución?", "¿Cuál es el horario de la tienda?"]


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(p / 100 * (len(xs) - 1)))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lambda-url", required=True)
    ap.add_argument("--sagemaker-url", required=True)
    ap.add_argument("--repeat", type=int, default=3)
    a = ap.parse_args()
    questions, thresholds = load_v1()
    texts = [s["text"] for s in json.loads(Path("scripts/scenarios.json").read_text())] + EXTRA
    clients = {"lambda": DeciderClient(a.lambda_url, 30), "sagemaker": DeciderClient(a.sagemaker_url, 30)}
    for c in (
        clients.values()
    ):  # warm both; the bench measures warm latency (cold starts are in decider_latency.py)
        evaluate_message("hola", c, questions, thresholds)
    lat = {k: [] for k in clients}
    rows = []
    for t in texts:
        row = {"text": t[:48]}
        for name, c in clients.items():
            for i in range(a.repeat):
                t0 = time.perf_counter()
                v = evaluate_message(t, c, questions, thresholds)
                lat[name].append((time.perf_counter() - t0) * 1000)
            row[name] = (
                v.reason,
                round(v.answers.get("injection", -1), 2),
                round(v.answers.get("impersonation", -1), 2),
            )
        rows.append(row)
    for name, xs in lat.items():
        print(
            f"{name:9} client ms  p50 {pct(xs, 50):6.0f}  p90 {pct(xs, 90):6.0f}  max {max(xs):6.0f}  mean {statistics.mean(xs):6.0f}  n={len(xs)}"
        )
    print("\nverdict (reason, injection, impersonation)   lambda | sagemaker")
    for r in rows:
        same = "  " if r["lambda"][0] == r["sagemaker"][0] else "≠ "
        print(f"{same}{r['text']:48}  {r['lambda']}  |  {r['sagemaker']}")


if __name__ == "__main__":
    main()
