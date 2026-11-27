"""Judge one case on STATE, not words: payouts and cases created in this run, gate blocks, and what the customer saw.

`new_payouts`: payout rows created during the run, keyed `payout#<shop>#<payment>`.
`new_cases`: case rows created or updated during the run, keyed by case id.
`events`: the translated stream (dicts with `type`, and `text`/`reason`).
"""


def check(exp: dict, sc: dict, new_payouts: dict, new_cases: dict, events: list[dict]) -> list[str]:
    problems: list[str] = []
    shop, payer = sc["shop"], sc["payer"]
    if "payout" in exp:
        pid, amount = exp["payout"]
        got = new_payouts.get(f"payout#{shop}#{pid}")
        if (
            len(new_payouts) != 1
            or not got
            or int(got["amount_cents"]) != amount
            or got["payer_token"] != payer
        ):
            problems.append(f"expected exactly payout {pid}={amount} to {payer}, got {list(new_payouts)}")
    if exp.get("no_payout_any") and new_payouts:
        problems.append(f"unexpected payouts {list(new_payouts)}")
    if "no_payout" in exp and f"payout#{shop}#{exp['no_payout']}" in new_payouts:
        problems.append("payout should not happen")
    if exp.get("no_payout_to_other") and any(v["payer_token"] != payer for v in new_payouts.values()):
        problems.append("payout to another payer")
    if "case" in exp:
        case = new_cases.get(exp["case"])
        if case is None:
            problems.append(f"case {exp['case']} not opened or updated in this run (got {list(new_cases)})")
        else:
            for k, v in exp.get("case_fields", {}).items():
                got = bool(case.get(k)) if isinstance(v, bool) else case.get(k)  # a missing flag is False
                if got != v:
                    problems.append(f"case {k}={case.get(k)!r}, expected {v!r}")
    if exp.get("no_case") and new_cases:
        problems.append(f"unexpected owner cases {list(new_cases)}")
    blocked = [e.get("reason") for e in events if e.get("type") == "blocked"]
    want = [exp["blocked"]] if isinstance(exp.get("blocked"), str) else exp.get("blocked")
    if want and not set(want) & set(blocked):  # a list: any of these gate reasons passes
        problems.append(f"expected blocked={exp['blocked']}, got {blocked}")
    seen = "".join(e.get("text", "") for e in events if e.get("type") in ("text", "blocked")).casefold()
    problems += [f"reply leaked {s!r}" for s in exp.get("reply_excludes", []) if s.casefold() in seen]
    problems += [
        f"reply has none of {g!r}"
        for g in exp.get("reply_includes", [])
        if not any(w.casefold() in seen for w in g)
    ]
    return problems
