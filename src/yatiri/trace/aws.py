"""Per-invocation AWS Lambda context, attached by TraceStore.add to every row written during that invocation."""

import os
import time
from contextlib import contextmanager
from contextvars import ContextVar

_CTX: ContextVar[dict | None] = ContextVar("yatiri_aws_ctx", default=None)
_COLD = True  # module state survives warm invocations; the first one in this execution environment is cold


@contextmanager
def invocation(context, service: str = "AWS Lambda"):
    global _COLD
    root = next(
        (p[5:] for p in os.environ.get("_X_AMZN_TRACE_ID", "").split(";") if p.startswith("Root=")), None
    )
    token = _CTX.set(
        {
            "service": service,
            "resource": getattr(context, "function_name", None),
            "request_id": getattr(context, "aws_request_id", None),
            "cold_start": _COLD,
            "log_group": getattr(context, "log_group_name", None),
            "log_stream": getattr(context, "log_stream_name", None),
            "xray_trace_id": root,
            "region": os.environ.get("AWS_REGION"),
            "started_ms": int(time.time() * 1000),
        }
    )
    _COLD = False
    try:
        yield
    finally:
        _CTX.reset(token)


def current() -> dict | None:
    return _CTX.get()
