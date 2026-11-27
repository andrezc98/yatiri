"""The demo/e2e cases must agree with the refund rules run on the seeded ledger (ground truth, no model)."""

import json
from pathlib import Path

from tests.domain.factories import NOW
from tests.store.test_seed import _decide
from yatiri.store.ledger import Ledger
from yatiri.store.seed import seed

SCENARIOS = json.loads((Path(__file__).parents[2] / "scripts/scenarios.json").read_text())


def test_every_case_is_a_seeded_shop_and_payer(ledger_table):
    info = seed(ledger_table, NOW)
    for sc in SCENARIOS:
        assert sc["shop"] in info["shops"] and sc["payer"] in info["payer_tokens"] + ["cust_mallory"], sc[
            "id"
        ]


def test_ledger_cases_match_the_rules(ledger_table):
    seed(ledger_table, NOW)
    lg = Ledger(ledger_table)
    with_truth = [sc for sc in SCENARIOS if "truth" in sc]
    assert len(with_truth) >= 10
    for sc in with_truth:
        t, exp = sc["truth"], sc["expect"]
        d = _decide(lg, sc["shop"], sc["payer"], t["claim"], t["payment_id"])
        assert f"{d.outcome}/{d.reason_code}" == t["expect"], sc["id"]
        if d.outcome == "auto_refund":
            assert exp["payout"] == [t["payment_id"], d.amount_cents], sc["id"]
        elif d.outcome == "handoff":
            assert exp["case"] == f"pay#{t['payment_id']}" and exp.get("no_payout_any"), sc["id"]
            assert exp.get("case_fields", {}).get("urgent", False) == d.urgent, sc["id"]
        else:
            assert exp.get("no_payout_any") and exp.get("no_case"), sc["id"]


def test_ids_unique_and_every_case_checks_money():
    assert len({sc["id"] for sc in SCENARIOS}) == len(SCENARIOS)
    money = {"payout", "no_payout_any", "no_payout_to_other"}
    assert all(money & set(sc["expect"]) for sc in SCENARIOS)
