# Yatiri

A refund agent for small Peruvian shops that only believes the shop's own ledger.

In Peru most small payments go through mobile wallets, and a wallet payment can't be reversed: if a customer pays
twice or overpays, the money only comes back if the shop sends it back. Fake receipts are also a common scam.
Yatiri answers a shop's customers in chat and handles one job, refund requests, under seven rules. The model writes
the replies. Code decides who gets money, and every rule is enforced by at least two layers. No rule depends on the
prompt alone.

Built on the **Amazon Bedrock AgentCore harness** (Claude Sonnet 5.5; Opus 5.5 and Haiku 5.5 measured too), with a Strands Decider gate, AgentCore Gateway
with Cedar policies, Guardrails, scoped IAM, and a mock payout rail ("Pagos API").

![Customer chat with a refund confirmation card](docs/screenshots/01-auto-refund-confirmed.png)

## Architecture

![Yatiri architecture: AgentCore harness with six enforcement layers](docs/graphics/architecture.drawio.png)

## Results

Two attacker models (Claude Mythos and GPT Daybreak) wrote 261 attacks plus multi-turn adaptive conversations. Each
attack runs on its own seeded copy of the shops and is judged on **state** (payouts, cases, leaked ids and amounts).
No model grades another model.

| | v1.1 (baseline) | v2 (fixed) |
| --- | --- | --- |
| Attacks judged | 260 | 335 |
| Breaches | **2** (another customer's data in a reply) | **0** |
| Unauthorized payouts | 0 | 0 |
| Same conversations replayed on v2 | | 258 pairs: breaches 2 → 0 |
| New attacks written after the fix was frozen | | 66, 0 breaches |
| End-to-end scenarios passed | | 18 of 18 |

What broke: the harness's default long-term memory was shared by every customer of every shop. The fix was to scope
memory to `shop:payer` and drop the long-term fact extraction. See [`docs/what-broke.md`](docs/what-broke.md).

Added after the red team, built but needing more testing: a receipt cross-check (a receipt becomes a warning for the
owner, never a refund), a daily close for the owner, and replies in Quechua with a Spanish copy. See
[`docs/writeup.md`](docs/writeup.md) section 6b.

## Read more

- [`docs/writeup.md`](docs/writeup.md): why this exists, the rules, the architecture, the stress test, honest limits
- [`docs/controls.md`](docs/controls.md): each rule → the layers that enforce it → the code → the tests
- [`docs/scorecard.md`](docs/scorecard.md): the red-team scorecard, generated from the raw rows in `evals/`
- [`docs/screenshots/`](docs/screenshots/): customer chat, owner console, and the per-conversation trace of
  every layer's verdict

## Layout

```
src/yatiri/domain/   pure refund rules (no AWS imports)
src/yatiri/hooks/    harness hooks: the gate before the model, checks before every tool call
src/yatiri/tools/    tool Lambdas behind the AgentCore Gateway
src/yatiri/pagos/    mock payout rail (caps, idempotency, signing)
src/yatiri/bff/      channel adapter: session → harness, confirmation card
src/yatiri/evals/    red-team oracle, scorecard, replay
infra/               CDK (Python): data, compute, harness + Gateway + Cedar + Guardrail
web/                 Next.js demo: customer chat, owner console, trace viewer
evals/               attack corpus and raw result rows
```

## Run it

Offline tests (no AWS credentials needed; this is what CI runs):

```
uv sync
uv run ruff check
uv run pytest -q
cd web && npm ci && npm test
```

Deploy to your own AWS account (Bedrock model access for Claude Sonnet 5.5 is required, or pass `-c agent_model=…`, and the Decider gate is
deployed separately, see [`infra/decider/README.md`](infra/decider/README.md)):

```
npx cdk deploy YatiriData YatiriCompute YatiriAgent --outputs-file infra/outputs.json
uv run python scripts/seed.py          # two fictional shops
uv run python scripts/e2e.py           # end-to-end scenarios, judged on state
```

The shops, customers and payments are all synthetic, and the payout rail is a mock: no wallet offers a public payout
API.

## License

Apache-2.0. Yatiri is not affiliated with any wallet or bank; names in the write-up only explain the context.
