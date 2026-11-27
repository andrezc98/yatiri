"""Cedar policies on the Gateway: which policy permits each tool. The CDK stack builds its statements from this,
and the trace names the policy, since the Gateway does not echo which one matched."""

POLICIES: dict[str, dict] = {
    "permit_reads": {"tools": ["lookup_my_payments", "lookup_my_orders", "check_refund"], "condition": None},
    "permit_small_payouts": {"tools": ["request_payout"], "condition": "amount_cents <= 5000"},
    "permit_clean_handoff": {"tools": ["handoff_to_owner"], "condition": "PromptAttack(summary) <= 0.4"},
}


def policy_for(tool: str) -> dict:
    name = next(n for n, p in POLICIES.items() if tool in p["tools"])
    return {"policy": name, "condition": POLICIES[name]["condition"]}
