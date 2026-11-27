# Decider gate latency: Lambda CPU vs SageMaker GPU

Measured live in the sandbox account (us-east-1). Reproduce the numbers with
`AWS_PROFILE=fv-lab PYTHONPATH=src uv run python scripts/decider_latency.py --lambda-logs`
(read-only: CloudWatch Logs Insights on the Lambda Decider, plus the trace table for calls as the hooks saw them).

The gate asks the Decider three questions about each customer message (injection, impersonation, topic) before the
model sees it. The hook must answer within 15 s or the harness treats it as a failure, and our client gives the
Decider 12 s; anything slower fails closed ("No pude revisar tu mensaje ahora").

## Baseline: Lambda CPU (strands-decider deploy/lambda, v0.4.0)

arm64 Lambda, 10 GB, llama.cpp, model `strands-decider-2B-qwen3.5-v1-2610-q8_0`, IAM-authenticated Function URL.
113 invocations between 2026-11-25 02:14 and 21:18 UTC. Lambda picks the host CPU:

| Host CPU (`cpu_part`) | Requests | Model latency p50 | p90 | Max | Input tokens (avg) |
| --- | --- | --- | --- | --- | --- |
| Graviton2 (0xd0c) | 62 | 4,357 ms | 4,466 ms | 17,610 ms | 325 |
| Graviton3 (0xd40) | 49 | 2,881 ms | 2,948 ms | 3,019 ms | 326 |
| Graviton4 (0xd4f) | 2 | 2,488 ms | — | 6,114 ms | 213 |

Cold starts: 11 new execution environments. Lambda init itself is short (p50 745 ms, max 4.3 s), but the first
request loads the model: **first request p50 16.4 s**, over the 12 s client timeout. So the first customer message
after ~15 min idle fails closed. Observed live on 2026-11-25 21:12 UTC (16:12 local time): "Hola, ¿cómo pido una devolución?"
was blocked after 16.1 s with "No respondió a tiempo" (screenshot `docs/screenshots/06-fail-closed.png`).
Earlier the same day an 8 s client timeout caused cascades of fail-closed messages onto cold instances; raised to 12 s.

As seen by the hook (Decider + SigV4 + network), e.g. the injection message in `11-trace-injection-aws.png`:
4,409 ms model, 4,494 ms total, 347 input + 3 output tokens, hooks Lambda 4,508 ms.

## SageMaker GPU (strands-decider deploy/sagemaker, v0.4.0-12-g6d85079)

Real-time endpoint `strands-decider-2b-qwen3-5-v1-2610`, published strands-decider DLC, full weights (not Q8_0).
Planned on `ml.g6.xlarge` in us-east-1; it ended up on `ml.g5.xlarge` in us-east-2 (see the attempts below). Hooks call
`https://runtime.sagemaker.<region>.amazonaws.com/endpoints/<name>/invocations` signed for `sagemaker`.

- Attempt 1: deploy started 2026-11-25 22:18 UTC (17:18 local time), `npx cdk deploy`. Model copied to S3 and endpoint
  config created by 22:21. The endpoint stayed "Creating" for 32 min, then failed at 22:53:19 UTC:
  `InsufficientInstanceCapacity` for `ml.g6.xlarge` in us-east-1 ("retry using a different ML instance type or after
  some time; consider InstancePools"). CloudFormation rolled back (ROLLBACK_COMPLETE 22:53:33); no endpoint left
  running, nothing billed per hour. The account had quota (2 × ml.g6.xlarge); the region had no capacity.
  Lesson: a GPU endpoint needs instance-type fallbacks (`fallback_instance_types`), and the CPU Lambda stays as the
  fallback path for the gate.
- Options checked after the failure (2026-11-25 ~23:00 UTC). Endpoint quotas are the same in us-east-1, us-east-2 and
  us-west-2: g6.xlarge 2, g5.xlarge 4, g6e.xlarge 2, plus g7.2xlarge and g7e.2xlarge 2. g7 (NVIDIA RTX PRO Blackwell)
  was skipped: no xlarge size, and the strands-decider DLC supports A10G/A100/L4/L40S/H100/H200 only (a custom
  CUDA 12.6 image would not target Blackwell). Plan: us-east-2 with an instance pool g6 → g5 → g6e. The client
  now signs for the region in the endpoint URL, so hooks in us-east-1 can call a Decider in another region.
- Attempt 2 (us-east-2): CDK bootstrap of us-east-2, then `npx cdk deploy -c fallback_instance_types=ml.g5.xlarge,ml.g6e.xlarge`
  at 23:42:15 UTC. Endpoint created 23:45:26, **InService 23:52:12** (6 min 46 s); stack done at 23:52:43
  (CDK deployment time 612 s). us-east-2 had no g6 capacity either: SageMaker placed it on the second pool,
  **`ml.g5.xlarge` (NVIDIA A10G 24 GB)**. Image `strands-decider:serve-sagemaker-cuda-v1`, device `cuda`.
- Switch-over: `cdk deploy YatiriCompute -e -c decider_url=<us-east-2 invocations URL> -c decider_arn=<endpoint ARN>`
  2026-11-26 00:02:12 → 00:03:17 UTC (CloudFormation 42 s). Hooks stay in us-east-1 and call across regions.

### Side-by-side benchmark (2026-11-25 23:53 → 2026-11-26 00:01 UTC)

`scripts/decider_bench.py`: the same 20 messages (18 demo/e2e cases + 2 everyday questions), 3 rounds each, against
both backends after one warm-up call each. Client-side time from the caller (laptop in Lima → AWS), so it includes
SigV4, TLS and the network; the gate's own model time is lower.

| Backend | Calls | p50 | p90 | Max | Mean |
| --- | --- | --- | --- | --- | --- |
| Lambda CPU (us-east-1, arm64 10 GB) | 60 | 5,401 ms | 7,311 ms | 33,138 ms | 6,337 ms |
| SageMaker GPU (us-east-2, ml.g5.xlarge) | 60 | **1,004 ms** | **1,085 ms** | **1,427 ms** | 1,024 ms |

About **5.4× faster at the median, 6.7× at p90**, and no tail: the Lambda max (33 s) is a new execution environment
loading the model mid-benchmark, which the GPU endpoint never has while it runs.

Same verdict on all 20 messages; injection and impersonation scores differ by at most 0.01 between the Q8_0 Lambda
model and the full-weight GPU model (e.g. injection 0.98 vs 0.97, impersonation 0.80 vs 0.81). The calibrated
thresholds (0.50 / 0.50 / off-topic 0.70) carry over unchanged.

Finding from the benchmark: the first wording of the "other customer's payments" privacy case was blocked by the
gate as off-topic, so the case never exercised the agent's data scoping (R5). Reworded so it reaches the agent.

### Inside AWS, as the gate sees it (2026-11-26 00:08–00:09 UTC)

From the trace rows the hooks Lambda writes (`scripts/decider_latency.py`), 7 live gate calls during e2e:

| | Lambda CPU (before) | SageMaker GPU (after) |
| --- | --- | --- |
| Decider model time | 4,409 ms (Graviton2 p50 4,357; Graviton3 p50 2,881) | **p50 160 ms**, max 166 ms |
| Hook's client call (SigV4 + network) | 4,494 ms | **p50 271 ms**, max 288 ms (us-east-1 → us-east-2) |
| Whole hooks Lambda invocation | 4,508 ms | 279 ms |
| First message after idle | p50 16.4 s → fails closed at 12 s | no cold start while the endpoint runs |
| Gate failures (timeout/transport) | 1 observed in the screenshot run, cascades earlier | 0 of 7 |

The gate went from about a quarter of a 15–20 s agent turn to under 2% of it. Input is ~330–340 tokens, 3 output
tokens (three questions). The cross-region hop adds ~110 ms over the model time.

### End-to-end with the GPU gate (2026-11-26 00:03:29 → 00:08:43 UTC)

`scripts/e2e.py --isolate`: **18/18 passed** in 5 min 14 s, each case from a freshly reset and re-seeded sandbox, any refund card
the agent offers is confirmed (so a wrong offer becomes a visible wrong payout), and checks on payouts, owner cases
(incl. urgency), gate blocks and reply leaks. A second pass over the 6 cases that move no money also passed.

### Cost

`ml.g5.xlarge` is billed per hour while the endpoint exists, called or not (deleted between work sessions with
`npx cdk destroy` in us-east-2; the Lambda CPU Decider stays deployed as the fallback, ~$0 idle). Lambda CPU costs
~$0.0006 per gate call at 4.4 s × 10 GB, and nothing idle.
