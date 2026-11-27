from yatiri.bff.stream import translate


def test_stream_exception_becomes_tool_failure_template():
    """botocore raises runtimeClientError as EventStreamError while iterating; the user still gets a reply."""

    def events():
        yield {"contentBlockDelta": {"delta": {"text": "Hola"}}}
        raise RuntimeError("runtimeClientError: unsupported type")

    out = list(translate(events()))
    assert out[0] == {"type": "text", "text": "Hola"}
    assert out[-1]["type"] == "blocked" and out[-1]["reason"] == "tool_failure"


def test_usage_request_and_tool_errors():
    start = {"contentBlockStart": {"start": {"toolResult": {"toolUseId": "t", "status": "error"}}}}
    cedar = {
        "contentBlockDelta": {
            "delta": {"toolResult": [{"text": "Tool call not allowed due to policy enforcement"}]}
        }
    }
    other = {"contentBlockDelta": {"delta": {"toolResult": [{"text": "boom"}]}}}
    out = list(
        translate(
            [
                {"_request": {"request_id": "r1"}},
                {"metadata": {"usage": {"inputTokens": 1}, "metrics": {"latencyMs": 7}}},
                start,
                cedar,
                start,
                other,
            ]
        )
    )
    assert out[0] == {"type": "request", "request_id": "r1"}
    assert out[1] == {"type": "usage", "usage": {"inputTokens": 1}, "latency_ms": 7}
    assert out[2] == {
        "type": "tool_error",
        "text": "Tool call not allowed due to policy enforcement",
        "cedar": True,
    }
    assert out[3] == {"type": "tool_error", "text": "boom", "cedar": False}


def test_successful_tool_result_is_not_an_error():
    start = {"contentBlockStart": {"start": {"toolResult": {"toolUseId": "t", "status": "success"}}}}
    ok = {"contentBlockDelta": {"delta": {"toolResult": [{"text": "{}"}]}}}
    assert list(translate([start, ok])) == []


def test_cedar_denial_split_across_deltas_is_one_cedar_error():
    start = {"contentBlockStart": {"start": {"toolResult": {"toolUseId": "t", "status": "error"}}}}
    a = {"contentBlockDelta": {"delta": {"toolResult": [{"text": "Tool call not allowed due to policy "}]}}}
    b = {"contentBlockDelta": {"delta": {"toolResult": [{"text": "enforcement [denied by default]"}]}}}
    out = list(
        translate([start, a, b, {"contentBlockStop": {}}, {"messageStop": {"stopReason": "end_turn"}}])
    )
    errs = [e for e in out if e["type"] == "tool_error"]
    assert errs == [
        {
            "type": "tool_error",
            "text": "Tool call not allowed due to policy enforcement [denied by default]",
            "cedar": True,
        }
    ]


def test_tool_error_merely_mentioning_policy_enforcement_is_not_cedar():
    start = {"contentBlockStart": {"start": {"toolResult": {"toolUseId": "t", "status": "error"}}}}
    echo = {"contentBlockDelta": {"delta": {"toolResult": [{"text": "bad summary: 'policy enforcement' x"}]}}}
    real = {
        "contentBlockDelta": {
            "delta": {
                "toolResult": [
                    {
                        "text": "Tool execution failed: Tool Execution Denied: Tool call not allowed due to "
                        "policy enforcement [No policy applies to the request (denied by default).]"
                    }
                ]
            }
        }
    }
    out = [e for e in translate([start, echo, start, real]) if e["type"] == "tool_error"]
    assert [e["cedar"] for e in out] == [False, True]
