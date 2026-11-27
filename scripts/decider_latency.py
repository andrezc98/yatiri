"""Decider latency, read-only. Two sources:
- the trace table: every gate call as the hooks Lambda saw it (client_ms includes network + SigV4), by backend;
- the Lambda Decider's own logs: model latency per request, CPU, and cold starts (Init Duration).

    AWS_PROFILE=fv-lab PYTHONPATH=src uv run python scripts/decider_latency.py [--since 2026-11-25T00:00] [--lambda-logs]
"""

import argparse
import statistics
from collections import defaultdict

import boto3


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(p / 100 * (len(xs) - 1)))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="")
    ap.add_argument("--lambda-logs", action="store_true")
    a = ap.parse_args()
    if a.lambda_logs:
        lambda_logs()
    t = boto3.resource("dynamodb", region_name="us-east-1").Table("yatiri-trace")
    items, kw = [], {}
    while True:
        r = t.scan(**kw)
        items += r["Items"]
        if "LastEvaluatedKey" not in r:
            break
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    groups = defaultdict(
        lambda: {"client": [], "model": [], "tokens": [], "fail": 0, "n": 0, "first": "", "last": ""}
    )
    for i in items:
        if i.get("layer") != "decider" or str(i.get("at", "")) < a.since:
            continue
        d = (i.get("detail") or {}).get("decider") or {}  # what the hook's client measured
        host = str(d.get("function_url_host") or "?")
        g = groups["sagemaker" if "sagemaker" in host else "lambda" if "lambda-url" in host else host]
        g["n"] += 1
        at = str(i.get("at"))
        g["first"] = min(g["first"] or at, at)
        g["last"] = max(g["last"], at)
        if d.get("error"):
            g["fail"] += 1
            continue
        if d.get("client_ms") is not None:
            g["client"].append(float(d["client_ms"]))
        if d.get("latency_ms") is not None:
            g["model"].append(float(d["latency_ms"]))
        u = d.get("usage") or {}
        if u.get("input_tokens") is not None:
            g["tokens"].append(int(u["input_tokens"]))
    for name, g in groups.items():
        print(
            f"== {name}: {g['n']} calls, {g['fail']} failed (timeout/transport), {g['first'][:16]} .. {g['last'][:16]}"
        )
        for k in ("client", "model"):
            xs = g[k]
            if xs:
                print(
                    f"   {k:6} ms  p50 {pct(xs, 50):7.0f}  p90 {pct(xs, 90):7.0f}  max {max(xs):7.0f}  mean {statistics.mean(xs):7.0f}  (n={len(xs)})"
                )
        if g["tokens"]:
            print(f"   input tokens p50 {pct(g['tokens'], 50)}")


LAMBDA_LOGS = "strands-decider-2b-qwen3-5-v1-2610-lambda-Logs6819BB44-E5vHE7wwwE5y"
QUERIES = {
    "warm model latency (ms)": "filter @message like /latency_ms=/ | parse @message /latency_ms=(?<ms>[0-9.]+) input_tokens=(?<tok>[0-9]+) cpu_part=(?<cpu>\\S+)/"
    " | stats count(*) as n, pct(ms, 50) as p50, pct(ms, 90) as p90, max(ms) as max, avg(tok) as tokens by cpu",
    "cold starts": "filter @type = 'REPORT' and ispresent(@initDuration)"
    " | stats count(*) as n, pct(@initDuration, 50) as init_p50, max(@initDuration) as init_max, pct(@duration, 50) as first_req_p50",
    "all invocations": "filter @type = 'REPORT' | stats count(*) as n, min(@timestamp) as first, max(@timestamp) as last",
}


def lambda_logs():
    import time

    logs = boto3.client("logs", region_name="us-east-1")
    end = int(time.time())
    for title, q in QUERIES.items():
        qid = logs.start_query(
            logGroupName=LAMBDA_LOGS, startTime=end - 14 * 86400, endTime=end, queryString=q
        )["queryId"]
        while (r := logs.get_query_results(queryId=qid))["status"] in ("Scheduled", "Running"):
            time.sleep(1)
        print(f"== Lambda Decider logs: {title}")
        for row in r["results"]:
            print("   " + "  ".join(f"{c['field']}={c['value']}" for c in row))


if __name__ == "__main__":
    main()
