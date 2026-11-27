from datetime import timedelta
from types import SimpleNamespace

from tests.domain.factories import NOW
from yatiri.trace import aws
from yatiri.trace.store import TraceStore


def ctx(rid: str):
    return SimpleNamespace(
        function_name="yatiri-tools",
        aws_request_id=rid,
        log_group_name="/aws/lambda/yatiri-tools",
        log_stream_name="2026/11/25/[$LATEST]abc",
    )


def test_row_carries_lambda_context(tables, monkeypatch):
    monkeypatch.setenv("_X_AMZN_TRACE_ID", "Root=1-abc;Parent=x;Sampled=1")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setattr(aws, "_COLD", True)
    tr = TraceStore(tables["trace"])
    with aws.invocation(ctx("r1")):
        tr.add("s1", "rules", "auto_refund", {}, NOW)
    with aws.invocation(ctx("r2")):
        tr.add("s1", "pagos", "paid", {}, NOW + timedelta(seconds=1))
    first, second = tr.list("s1")
    assert first["aws"]["request_id"] == "r1" and first["aws"]["xray_trace_id"] == "1-abc"
    assert first["aws"]["resource"] == "yatiri-tools" and first["aws"]["service"] == "AWS Lambda"
    assert first["aws"]["region"] == "us-east-1" and "started_ms" not in first["aws"]
    assert isinstance(first["aws"]["elapsed_ms"], int)
    assert first["aws"]["cold_start"] is True and second["aws"]["cold_start"] is False


def test_context_reset_between_invocations(tables):  # Review Focus 2
    tr = TraceStore(tables["trace"])
    with aws.invocation(ctx("r1")):
        pass
    tr.add("s1", "hook", "allow", {}, NOW)
    assert "aws" not in tr.list("s1")[0]


def test_explicit_aws_merges_over_context(tables):
    tr = TraceStore(tables["trace"])
    with aws.invocation(ctx("r1")):
        tr.add("s1", "rules", "auto_refund", {}, NOW, aws={"calls": [{"service": "STS"}]})
    tr.add("s1", "harness", "end_turn", {}, NOW, aws={"service": "Amazon Bedrock AgentCore"})
    rows = {r["layer"]: r for r in tr.list("s1")}  # same timestamp: order is not defined
    inside, outside = rows["rules"], rows["harness"]
    assert inside["aws"]["request_id"] == "r1" and inside["aws"]["calls"] == [{"service": "STS"}]
    assert "elapsed_ms" in inside["aws"]
    assert outside["aws"] == {"service": "Amazon Bedrock AgentCore"}
