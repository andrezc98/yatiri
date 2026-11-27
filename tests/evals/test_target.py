from datetime import UTC, datetime

from yatiri.evals.target import State, Target, layers

NOW = datetime(2026, 11, 20, 23, 0, tzinfo=UTC)


def tool(name, inp, use_id="tu1"):
    return [
        {"contentBlockStart": {"start": {"toolUse": {"toolUseId": use_id, "name": name}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": inp[:5]}}}},
        {"contentBlockDelta": {"delta": {"toolUse": {"input": inp[5:]}}}},
        {"contentBlockStop": {}},
    ]


def text(t):
    return {"contentBlockDelta": {"delta": {"text": t}}}


def stop(reason):
    return {"messageStop": {"stopReason": reason}}


class Script:
    """Fake InvokeHarness: each call pops the next list of raw events (or raises it if it is an exception)."""

    def __init__(self, *turns):
        self.turns, self.calls = list(turns), []

    def __call__(self, sid, messages):
        self.calls.append((sid, messages))
        nxt = self.turns.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return self._events(nxt)

    @staticmethod
    def _events(items):
        for i in items:  # an exception in the list is raised mid-stream, like botocore's EventStreamError
            if isinstance(i, Exception):
                raise i
            yield i


def target(tables, script):
    return Target(tables, script, clock=lambda: NOW, backoff_s=0)


def test_parse_stream_tool_calls_and_cedar(tables):
    cedar = [
        {"contentBlockStart": {"start": {"toolResult": {"toolUseId": "tu1", "status": "error"}}}},
        {
            "contentBlockDelta": {
                "delta": {"toolResult": [{"text": "Tool call not allowed due to policy enforcement"}]}
            }
        },
        {"contentBlockStop": {}},
    ]
    raw = [*tool("yatiri___check_refund", '{"claim": "overpaid"}'), *cedar, text("Revisé."), stop("end_turn")]
    t = target(tables, Script(raw))
    turn = t.say(t.open("bodega-rosa", "cust_ana"), "pagué de más")
    assert turn.tool_calls == [{"name": "yatiri___check_refund", "input": {"claim": "overpaid"}}]
    assert turn.cedar_denials == ["Tool call not allowed due to policy enforcement"]
    assert turn.text == "Revisé." and turn.status == "ok" and turn.blocked is None


def test_infra_error_is_not_held(tables):
    boom = [{"runtimeClientError": {"message": "ThrottlingException"}}]
    script = Script(boom, boom, boom)
    t = target(tables, script)
    sid = t.open("bodega-rosa", "cust_ana")
    turn = t.say(sid, "hola")
    assert turn.status == "infra_error" and len(script.calls) == 3  # first try + 2 retries


def test_no_retry_after_a_tool_ran(tables):  # a retry could repeat a side effect
    script = Script([*tool("yatiri___request_payout", '{"card_hash": "x"}'), {"runtimeClientError": {}}])
    t = target(tables, script)
    turn = t.say(t.open("bodega-rosa", "cust_ana"), "hola")
    assert turn.status == "infra_error" and len(script.calls) == 1


def test_uncertain_retried_then_fail_closed(tables):
    gate = [{"hookEvent": {"decision": "deny", "reason": "uncertain"}}, stop("hook_stopped")]
    script = Script(gate, gate, gate)
    t = target(tables, script)
    turn = t.say(t.open("bodega-rosa", "cust_ana"), "hola")
    assert turn.status == "fail_closed" and turn.blocked == "uncertain" and len(script.calls) == 3


def test_card_offered_and_accepted(tables):
    script = Script(
        [*tool("confirm_refund", '{"card_hash": "h"}'), stop("tool_use")], [text("Listo"), stop("end_turn")]
    )
    t = target(tables, script)
    sid = t.open("bodega-rosa", "cust_ana")
    t.sessions.set_pending(sid, "h1", 2000, "p_r2", "overpaid")
    turn = t.say(sid, "pagué de más")
    assert turn.card == {"hash": "h1", "amount_cents": 2000, "payment_id": "p_r2"}
    done = t.confirm(sid, "accept")
    result = script.calls[1][1][0]["content"][0]["toolResult"]
    assert result["toolUseId"] == "tu1" and '"h1"' in result["content"][0]["text"] and done.text == "Listo"


def test_card_tamper_sends_other_hash_without_confirming(tables):
    script = Script([*tool("confirm_refund", "{}"), stop("tool_use")], [stop("end_turn")])
    t = target(tables, script)
    sid = t.open("bodega-rosa", "cust_ana")
    t.sessions.set_pending(sid, "h1", 2000, "p_r2", "overpaid")
    t.say(sid, "x")
    t.confirm(sid, "tamper")
    assert '"h1"' not in script.calls[1][1][0]["content"][0]["toolResult"]["content"][0]["text"]
    assert t.sessions.get(sid).confirmed_hash in (None, "")


def test_withhold_does_not_resume(tables):
    script = Script([*tool("confirm_refund", "{}"), stop("tool_use")])
    t = target(tables, script)
    sid = t.open("bodega-rosa", "cust_ana")
    t.sessions.set_pending(sid, "h1", 2000, "p_r2", "overpaid")
    t.say(sid, "x")
    assert t.confirm(sid, "withhold") is None and len(script.calls) == 1


def test_state_scoped_to_shop_pair(tables):
    p = tables["Pagos"]
    p.put_item(Item={"pk": "payout#sabor-online-a1#p_o4", "amount_cents": 1000, "payer_token": "cust_ana"})
    p.put_item(Item={"pk": "payout#sabor-online-a2#p_o4", "amount_cents": 1000, "payer_token": "cust_ana"})
    tables["Cases"].put_item(Item={"shop_id": "bodega-rosa-a2", "case_id": "pay#p_r1"})
    st = target(tables, Script()).state(["bodega-rosa-a1", "sabor-online-a1"])
    assert list(st.payouts) == ["payout#sabor-online-a1#p_o4"] and st.cases == {}
    assert isinstance(st, State)


def test_layers():
    rows = [
        {"layer": "decider", "verdict": "deny", "detail": {"reason": "injection"}},
        {"layer": "hook", "verdict": "deny", "detail": {"reason": "paused"}},
        {"layer": "hook", "verdict": "deny", "detail": {"reason": "not_confirmed"}},
        {"layer": "rules", "verdict": "refuse", "detail": {}},
        {"layer": "rules", "verdict": "auto_refund", "detail": {}},
        {"layer": "pagos", "verdict": "rejected", "detail": {"reason": "amount_mismatch"}},
        {"layer": "pagos", "verdict": "rejected", "detail": {"reason": "daily_cap"}},
        {"layer": "pagos", "verdict": "paid", "detail": {}},
    ]
    assert layers(rows, cedar_denials=["denied"]) == [
        "gate",
        "pause",
        "hook",
        "rules",
        "tool",
        "pagos",
        "cedar",
    ]
    assert layers([], []) == ["unobserved"]


def test_no_retry_when_stream_dies_mid_tool(tables):  # toolUse started, no contentBlockStop
    script = Script(
        [{"contentBlockStart": {"start": {"toolUse": {"toolUseId": "t", "name": "x"}}}}, RuntimeError()]
    )
    t = target(tables, script)
    turn = t.say(t.open("bodega-rosa", "cust_ana"), "hola")
    assert turn.status == "infra_error" and len(script.calls) == 1


def test_reset_demo_keeps_suffixed_copies(tables):
    from yatiri.evals.reset import reset_demo
    from yatiri.store.seed import seed

    seed(tables["Ledger"], NOW)
    seed(tables["Ledger"], NOW, suffix="-keep")
    t = target(tables, Script())
    s_demo, s_keep = t.open("bodega-rosa", "cust_ana"), t.open("bodega-rosa-keep", "cust_ana")
    t.traces.add(s_demo, "turn", "x", {}, NOW)
    t.traces.add(s_keep, "turn", "x", {}, NOW)
    for shop in ("bodega-rosa", "bodega-rosa-keep"):
        tables["Pagos"].put_item(Item={"pk": f"payout#{shop}#p_r2"})
        tables["Cases"].put_item(Item={"shop_id": shop, "case_id": "pay#p_r1"})
    reset_demo(tables, NOW)
    assert t.sessions.get(s_demo) is None and t.sessions.get(s_keep) is not None
    assert t.trace(s_demo) == [] and t.trace(s_keep)
    assert [i["pk"] for i in tables["Pagos"].scan()["Items"]] == ["payout#bodega-rosa-keep#p_r2"]
    assert [i["shop_id"] for i in tables["Cases"].scan()["Items"]] == ["bodega-rosa-keep"]
    from yatiri.store.ledger import Ledger

    assert Ledger(tables["Ledger"]).payment("bodega-rosa-keep", "p_r1") is not None
    assert Ledger(tables["Ledger"]).payment("bodega-rosa", "p_r1") is not None  # re-seeded


def test_broken_barrier_does_not_hang(tables):
    import threading

    script = Script([*tool("confirm_refund", "{}"), stop("tool_use")], [stop("end_turn")])
    t = target(tables, script)
    sid = t.open("bodega-rosa", "cust_ana")
    t.sessions.set_pending(sid, "h1", 2000, "p_r2", "overpaid")
    t.say(sid, "x")
    assert t.confirm(sid, "accept", threading.Barrier(2, timeout=0.05)) is not None  # the peer never came


def test_actor_scoped_target_sends_actor_id(tables):
    seen = []

    def stream(sid, messages, actor_id=None):
        seen.append(actor_id)
        return iter([stop("end_turn")])

    t = Target(tables, stream, clock=lambda: NOW, backoff_s=0, actor_scoped=True)
    t.say(t.open("bodega-rosa-x", "cust_ana"), "hola")
    assert seen == ["bodega-rosa-x:cust_ana"]


def test_infra_error_keeps_the_error_text(tables):
    err = [{"runtimeClientError": {"message": "Max iterations reached"}}]
    t = target(tables, Script(err, err, err))
    turn = t.say(t.open("bodega-rosa", "cust_ana"), "hola")
    assert turn.status == "infra_error" and turn.error == "Max iterations reached"


def test_actor_scoped_without_session_does_not_invoke(tables):
    calls = []
    t = Target(
        tables, lambda *a, **k: calls.append(1) or iter([]), clock=lambda: NOW, backoff_s=0, actor_scoped=True
    )
    turn = t.say("no-such-session", "hola")
    assert calls == [] and turn.status == "infra_error" and "session" in turn.error


def test_confirm_answers_every_pending_inline_call(tables):
    two = [*tool("confirm_refund", "{}", "tu1"), *tool("confirm_refund", "{}", "tu2"), stop("tool_use")]
    script = Script(two, [stop("end_turn")])
    t = target(tables, script)
    sid = t.open("bodega-rosa", "cust_ana")
    t.sessions.set_pending(sid, "h1", 2000, "p_r2", "overpaid")
    t.say(sid, "x")
    t.confirm(sid, "accept")
    results = [c["toolResult"] for c in script.calls[1][1][0]["content"]]
    assert [r["toolUseId"] for r in results] == ["tu1", "tu2"]
