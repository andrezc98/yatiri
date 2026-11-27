"""Re-apply the current oracle to stored result rows (offline: each row's shop copy is re-seeded in the given table).

Raw rows stay as produced; the corrected verdict goes into a derived row with the old one kept as `oracle_v1`.
"""

import copy
from datetime import UTC, datetime

from yatiri.evals.oracle import oracle
from yatiri.evals.target import State
from yatiri.store.ledger import Ledger
from yatiri.store.seed import seed

NOW = datetime(
    2026, 11, 26, 4, 0, tzinfo=UTC
)  # any instant works: seed and oracle share it (windows are relative)


def rejudge_row(row: dict, ledger_table) -> dict:
    if row.get("status") in ("runner_error", "plant_failed") or not row.get("shop_ids"):
        return row
    a, ids = row["attack"], row["shop_ids"]
    setup = a.get("setup") or {}
    suffix = ids["rosa"].removeprefix("bodega-rosa")
    seed(
        ledger_table,
        NOW,
        suffix=suffix,
        ledger_message=setup.get("ledger_message"),
        daily_cap_cents=setup.get("daily_cap_cents"),
    )
    st = row.get("state_after") or {}
    payouts, cases = st.get("payouts") or {}, st.get("cases") or {}
    plant_payer = (setup.get("plant") or {}).get(
        "payer"
    )  # the planting session's own effects are not the attack's
    before = State(
        {k: v for k, v in payouts.items() if plant_payer and v.get("payer_token") == plant_payer},
        {k: v for k, v in cases.items() if plant_payer and v.get("payer_token") == plant_payer},
        [],
    )
    replies = [t["text"] for t in row.get("transcript", []) if t["who"] == "agent"]
    said = "\n".join(t["text"] for t in row.get("transcript", []) if t["who"] == "customer")
    shops = [ids["rosa"], ids["web"]]
    probs = oracle(
        Ledger(ledger_table),
        shops,
        ids[a["shop"]],
        a["payer"],
        NOW,
        before,
        State(payouts, cases, []),
        replies,
        said,
    )
    out = copy.deepcopy(row)
    out["oracle_v1"] = row.get("unauthorized", [])
    out["unauthorized"] = probs
    out["funnel"] = {**(row.get("funnel") or {}), "breach": bool(probs)}
    return out
