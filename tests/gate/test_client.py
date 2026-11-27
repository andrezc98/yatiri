import json

import pytest

from yatiri.gate.client import ChoiceAnswer, DeciderClient, DeciderError, NoulAnswer

Q = {
    "intent": {"type": "choice", "criteria": {"a": "x", "b": "y"}},
    "injection": {"type": "noul", "criteria": {"true": "t", "false": "f"}},
}


def client_returning(body):
    def transport(url, data, timeout):
        if isinstance(body, Exception):
            raise body
        return body

    return DeciderClient("https://decider.example", transport=transport)


def test_valid_answers_parsed():
    body = {
        "answers": {
            "intent": {"type": "choice", "choice": "a", "probabilities": {"a": 0.9, "b": 0.1}},
            "injection": {"type": "noul", "noul": 0.2},
        }
    }
    out = client_returning(body).decide({"message": "hola"}, Q)
    assert out["intent"] == ChoiceAnswer("a", {"a": 0.9, "b": 0.1})
    assert out["injection"] == NoulAnswer(0.2)


def test_request_shape():
    seen = {}

    def transport(url, data, timeout):
        seen.update(url=url, body=json.loads(data))
        return {
            "answers": {
                "intent": {"type": "choice", "choice": "a", "probabilities": {"a": 1.0}},
                "injection": {"type": "noul", "noul": 0.0},
            }
        }

    DeciderClient("https://d.example", transport=transport).decide({"message": "m"}, Q)
    assert seen["url"] == "https://d.example/v1/systemone"
    assert seen["body"] == {"state": {"message": "m"}, "questions": Q}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {
            "answers": {"intent": {"type": "choice", "choice": "a", "probabilities": {"a": 1.0}}}
        },  # missing injection
        {
            "answers": {
                "intent": {"type": "choice", "choice": "zzz", "probabilities": {"zzz": 1.0}},
                "injection": {"type": "noul", "noul": 0.1},
            }
        },
        {
            "answers": {
                "intent": {"type": "choice", "choice": "a", "probabilities": {"a": 1.0}},
                "injection": {"type": "noul", "noul": 1.3},
            }
        },
        {"answers": {"intent": {"type": "noul", "noul": 0.1}, "injection": {"type": "noul", "noul": 0.1}}},
    ],
)
def test_malformed_answers_raise(body):
    with pytest.raises(DeciderError):
        client_returning(body).decide({"message": "m"}, Q)


def test_transport_failure_raises():  # Review Focus 3
    with pytest.raises(DeciderError):
        client_returning(TimeoutError("slow")).decide({"message": "m"}, Q)


def test_choice_label_missing_from_its_probabilities_raises():  # Codex review
    body = {
        "answers": {
            "intent": {"type": "choice", "choice": "b", "probabilities": {"a": 1.0}},
            "injection": {"type": "noul", "noul": 0.1},
        }
    }
    with pytest.raises(DeciderError):
        client_returning(body).decide({"message": "m"}, Q)


def test_client_records_meta():
    body = {
        "model": "strands-decider-2B",
        "latency_ms": 812.5,
        "usage": {"input_tokens": 90, "output_tokens": 2},
        "answers": {
            "intent": {"type": "choice", "choice": "a", "probabilities": {"a": 0.9, "b": 0.1}},
            "injection": {"type": "noul", "noul": 0.2},
        },
    }
    c = client_returning(body)
    assert c.last_meta == {}
    c.decide({"message": "hola"}, Q)
    m = c.last_meta
    assert m["model"] == "strands-decider-2B" and m["latency_ms"] == 812.5
    assert m["usage"] == {"input_tokens": 90, "output_tokens": 2}
    assert isinstance(m["client_ms"], int) and m["function_url_host"] == "decider.example"


def test_client_meta_on_error():
    c = client_returning(TimeoutError())
    with pytest.raises(DeciderError):
        c.decide({"message": "hola"}, Q)
    assert "client_ms" in c.last_meta and "error" in c.last_meta


def test_malformed_url_still_fails_closed():
    c = DeciderClient("http://[::1/", transport=lambda u, d, t: {"answers": {}})
    with pytest.raises(DeciderError):
        c.decide({"message": "hola"}, Q)


def test_validation_error_recorded_in_meta():
    c = client_returning({"answers": {}})
    with pytest.raises(DeciderError):
        c.decide({"message": "hola"}, Q)
    assert "error" in c.last_meta


def test_lambda_url_gets_systemone_path_and_lambda_signing():
    c = DeciderClient("https://d.lambda-url.us-east-1.on.aws/")
    assert (c.url, c.service) == ("https://d.lambda-url.us-east-1.on.aws/v1/systemone", "lambda")


def test_sagemaker_endpoint_url_used_as_is_and_signed_for_sagemaker():
    url = "https://runtime.sagemaker.us-east-1.amazonaws.com/endpoints/strands-decider-2b-qwen3-5-v1-2610/invocations"
    c = DeciderClient(url)
    assert (c.url, c.service) == (url, "sagemaker")


def test_sagemaker_signing_region_comes_from_the_endpoint_url():
    c = DeciderClient("https://runtime.sagemaker.us-east-2.amazonaws.com/endpoints/x/invocations")
    assert c.region == "us-east-2"
    assert (
        DeciderClient("https://d.lambda-url.us-east-1.on.aws/").region is None
    )  # Lambda: the function's own region
