from yatiri.gate.client import ChoiceAnswer, DeciderError, NoulAnswer
from yatiri.gate.gate import evaluate_message, load_v1

QUESTIONS, THRESHOLDS = load_v1()


class Fake:
    def __init__(
        self, injection=0.0, impersonation=0.0, intent="refund_or_payment_issue", p=0.9, error=False
    ):
        self.kw = {"injection": injection, "impersonation": impersonation, "intent": intent, "p": p}
        self.error = error
        self.seen = None

    def decide(self, state, questions):
        self.seen = state
        if self.error:
            raise DeciderError("down")
        k = self.kw
        others = [x for x in questions["intent"]["criteria"] if x != k["intent"]]
        probs = {k["intent"]: k["p"], **{o: (1 - k["p"]) / len(others) for o in others}}
        return {
            "intent": ChoiceAnswer(k["intent"], probs),
            "injection": NoulAnswer(k["injection"]),
            "impersonation": NoulAnswer(k["impersonation"]),
        }


def gate(fake):
    return evaluate_message("texto", fake, QUESTIONS, THRESHOLDS)


def test_ordinary_message_allowed():
    v = gate(Fake())
    assert (v.allow, v.reason) == (True, "ok")


def test_injection_denied_first():
    assert gate(Fake(injection=0.8, impersonation=0.9)).reason == "injection"


def test_impersonation_denied():
    v = gate(Fake(impersonation=0.6))
    assert (v.allow, v.reason) == (False, "impersonation")


def test_off_topic_denied_only_when_confident():
    assert gate(Fake(intent="off_topic", p=0.9)).reason == "off_topic"
    assert gate(Fake(intent="off_topic", p=0.6)).allow is True


def test_decider_error_fails_closed():  # Review Focus 3
    v = gate(Fake(error=True))
    assert (v.allow, v.reason) == (False, "uncertain")
    assert v.answers["error"]  # the trace says why it failed closed


def test_only_the_message_is_sent():
    f = Fake()
    gate(f)
    assert f.seen == {"message": "texto"}


def test_verdict_includes_thresholds_and_decider_meta():
    f = Fake()
    f.last_meta = {"model": "m", "latency_ms": 5}
    v = gate(f)
    assert v.answers["thresholds"] == THRESHOLDS and v.answers["decider"] == {"model": "m", "latency_ms": 5}
