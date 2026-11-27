from datetime import timedelta

from tests.domain.factories import NOW
from yatiri.trace.store import TraceStore


def test_trace_ordered_and_utc(tables):
    tr = TraceStore(tables["trace"])
    tr.add("s1", "decider", "allow", {"injection": 0.1}, NOW + timedelta(seconds=2))
    tr.add("s1", "cedar", "deny", {"tool": "request_payout"}, NOW)
    tr.add("s2", "hook", "allow", {}, NOW)
    rows = tr.list("s1")
    assert [r["layer"] for r in rows] == ["cedar", "decider"]
    assert rows[0]["at"].endswith("+00:00")
    assert rows[1]["detail"] == {"injection": 0.1}


def test_same_timestamp_rows_both_kept(tables):
    tr = TraceStore(tables["trace"])
    tr.add("s1", "hook", "allow", {}, NOW)
    tr.add("s1", "hook", "deny", {}, NOW)
    assert len(tr.list("s1")) == 2


def test_same_timestamp_rows_keep_insertion_order(tables):
    tr = TraceStore(tables["trace"])
    for v in ["a", "b", "c", "d", "e", "f"]:
        tr.add("s1", "turn", v, {}, NOW)
    assert [r["verdict"] for r in tr.list("s1")] == ["a", "b", "c", "d", "e", "f"]
