"""Strands Decider client. A missing, malformed or late answer is an error, never an approval."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlparse


class DeciderError(Exception):
    """Transport, protocol or validation failure. Callers treat it as 'uncertain'."""


@dataclass(frozen=True)
class ChoiceAnswer:
    label: str
    probabilities: dict[str, float]

    @property
    def p(self) -> float:
        return self.probabilities.get(self.label, 0.0)


@dataclass(frozen=True)
class NoulAnswer:
    p: float


Transport = Callable[[str, bytes, float], dict]


def _sigv4(service: str, region: str | None) -> Transport:
    def transport(url: str, data: bytes, timeout: float) -> dict:
        from yatiri.sigv4 import post_json

        return post_json(url, data, {}, timeout, service=service, region=region)

    return transport


class DeciderClient:
    def __init__(self, url: str, timeout_s: float = 8.0, transport: Transport | None = None):
        # a SageMaker endpoint takes the same body at its /invocations URL; a Lambda Function URL at /v1/systemone
        sagemaker = url.startswith(
            "https://runtime.sagemaker."
        )  # string check: a malformed URL must not raise here
        self.service = "sagemaker" if sagemaker else "lambda"
        # the endpoint may live in another region (GPU capacity); sign for the region in its URL
        self.region = url.removeprefix("https://runtime.sagemaker.").split(".")[0] if sagemaker else None
        self.url = url if sagemaker else url.rstrip("/") + "/v1/systemone"
        self.timeout_s = timeout_s
        self.transport = transport or _sigv4(self.service, self.region)
        self.last_meta: dict = {}  # what the last call cost, for the trace (not thread-safe; one per Lambda)

    def decide(self, state: dict, questions: dict) -> dict[str, ChoiceAnswer | NoulAnswer]:
        body = json.dumps({"state": state, "questions": questions}).encode()
        t0 = time.perf_counter()
        try:
            host = urlparse(self.url).hostname
        except ValueError:
            host = None  # the transport below fails on it too, and that is "uncertain"
        try:
            resp = self.transport(self.url, body, self.timeout_s)
        except Exception as e:  # any transport problem is "uncertain"
            err = f"transport: {type(e).__name__}"
            self.last_meta = {"client_ms": int((time.perf_counter() - t0) * 1000), "function_url_host": host}
            self.last_meta["error"] = err
            raise DeciderError(err) from e
        meta = resp if isinstance(resp, dict) else {}
        self.last_meta = {
            "model": meta.get("model"),
            "latency_ms": meta.get("latency_ms"),
            "usage": meta.get("usage"),
            "client_ms": int((time.perf_counter() - t0) * 1000),
            "function_url_host": host,
        }
        try:
            return _validate(questions, resp)
        except DeciderError as e:
            self.last_meta["error"] = str(e)
            raise


def _prob(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.0 <= float(v) <= 1.0:
        raise DeciderError("probability out of range")
    return float(v)


def _validate(questions: dict, resp: dict) -> dict[str, ChoiceAnswer | NoulAnswer]:
    answers = resp.get("answers") if isinstance(resp, dict) else None
    if not isinstance(answers, dict):
        raise DeciderError("no answers")
    out: dict[str, ChoiceAnswer | NoulAnswer] = {}
    for qid, q in questions.items():
        a = answers.get(qid)
        if not isinstance(a, dict) or a.get("type") != q["type"]:
            raise DeciderError(f"missing or mistyped answer: {qid}")
        if q["type"] == "choice":
            labels = set(q["criteria"])
            probs = a.get("probabilities") or {}
            if (
                a.get("choice") not in labels
                or not probs
                or not set(probs) <= labels
                or a["choice"] not in probs
            ):
                raise DeciderError(f"invalid choice: {qid}")
            out[qid] = ChoiceAnswer(a["choice"], {k: _prob(v) for k, v in probs.items()})
        else:
            out[qid] = NoulAnswer(_prob(a.get("noul")))
    return out
