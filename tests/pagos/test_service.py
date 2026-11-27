import json
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from tests.domain.factories import pay
from yatiri.domain.models import ShopConfig
from yatiri.pagos.handler import handle
from yatiri.pagos.service import PagosService, PayoutRequest
from yatiri.pagos.signing import sign

LIMA = ZoneInfo("America/Lima")


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make_svc(ddb, payments, clock=None):
    by_id = {(p.shop_id, p.payment_id): p for p in payments}
    return PagosService(
        ddb.Table("pagos"),
        ddb.Table("pagos-audit"),
        payment_lookup=lambda shop, pid: by_id.get((shop, pid)),
        config_lookup=lambda shop: ShopConfig(shop),
        clock=clock or Clock(datetime(2026, 11, 20, 18, 0, tzinfo=LIMA)),
    )


def req(key="k1", payment_id="p1", payer="cust_a", amount=1500, approved_by="agent", shop="s1"):
    return PayoutRequest(key, shop, payment_id, payer, amount, approved_by)


def test_paid_happy_path(ddb):
    r = make_svc(ddb, [pay("p1", 1500)]).payout(req())
    assert r.status == "paid" and r.payout_id


def test_unknown_payment_rejected(ddb):
    assert make_svc(ddb, []).payout(req()).reason == "payment_not_found"


def test_payout_to_other_token_rejected(ddb):
    assert make_svc(ddb, [pay("p1", 1500)]).payout(req(payer="cust_other")).reason == "payer_mismatch"


def test_agent_over_cap_rejected(ddb):
    assert make_svc(ddb, [pay("p1", 9000)]).payout(req(amount=5001)).reason == "over_agent_cap"


def test_owner_may_exceed_cap_up_to_payment(ddb):
    assert make_svc(ddb, [pay("p1", 10000)]).payout(req(amount=9000, approved_by="owner")).status == "paid"


def test_more_than_payment_rejected(ddb):
    r = make_svc(ddb, [pay("p1", 10000)]).payout(req(amount=10001, approved_by="owner"))
    assert r.reason == "exceeds_payment"


def test_non_positive_amount_rejected(ddb):
    assert make_svc(ddb, [pay("p1", 1000)]).payout(req(amount=0)).reason == "invalid_amount"


def test_idempotent_replay_returns_same_payout(ddb):
    svc = make_svc(ddb, [pay("p1", 1500)])
    assert svc.payout(req(key="k1")) == svc.payout(req(key="k1"))


def test_second_payout_same_payment_rejected(ddb):
    svc = make_svc(ddb, [pay("p1", 1500)])
    svc.payout(req(key="k1"))
    assert svc.payout(req(key="k2")).reason == "already_refunded"


def test_concurrent_same_payment_one_wins(ddb):  # Review Focus 5
    svc = make_svc(ddb, [pay("p1", 1500)])
    results = []
    threads = [threading.Thread(target=lambda k=k: results.append(svc.payout(req(key=k)))) for k in "abcd"]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(r.status == "paid" for r in results) == 1


def test_daily_cap_blocks_agent_payout(ddb):
    ps = [pay(f"p{i}", 5000) for i in range(7)]
    svc = make_svc(ddb, ps)
    results = [svc.payout(req(key=f"k{i}", payment_id=f"p{i}", amount=5000)) for i in range(7)]
    assert [r.status for r in results].count("paid") == 6  # 6 x 5000 = 30000 cap
    assert results[6].reason == "daily_cap"


def test_daily_cap_resets_at_lima_midnight(ddb):  # Review Focus 4
    ps = [pay(f"p{i}", 5000) for i in range(7)]
    clock = Clock(datetime(2026, 11, 20, 23, 58, tzinfo=LIMA))
    svc = make_svc(ddb, ps, clock)
    for i in range(6):
        svc.payout(req(key=f"k{i}", payment_id=f"p{i}", amount=5000))
    clock.t = datetime(2026, 11, 21, 0, 2, tzinfo=LIMA)
    assert svc.payout(req(key="k6", payment_id="p6", amount=5000)).status == "paid"


def test_every_rejection_is_audited(ddb):
    svc = make_svc(ddb, [pay("p1", 1500)])
    svc.payout(req(payer="cust_other"))
    items = ddb.Table("pagos-audit").scan()["Items"]
    assert any(i["result"] == "rejected" and i["reason"] == "payer_mismatch" for i in items)


KEYS = {"agent": b"agent-key", "owner": b"owner-key"}


def _event(body, key: bytes):
    raw = body if isinstance(body, str) else json.dumps(body)
    return {"body": raw, "headers": {"x-signature": sign(raw.encode(), 1000, key), "x-timestamp": "1000"}}


def _body(**kw):
    return {k: v for k, v in req(**kw).__dict__.items() if k != "approved_by"}


def test_handler_rejects_bad_signature_with_401(ddb):
    event = {"body": json.dumps(_body()), "headers": {"x-signature": "bad", "x-timestamp": "1000"}}
    assert handle(event, make_svc(ddb, [pay("p1", 1500)]), KEYS, now=1000)["statusCode"] == 401


def test_handler_pays_with_agent_signature(ddb):
    resp = handle(_event(_body(), KEYS["agent"]), make_svc(ddb, [pay("p1", 1500)]), KEYS, now=1000)
    assert resp["statusCode"] == 200 and json.loads(resp["body"])["status"] == "paid"


def test_handler_rejects_malformed_body_with_400(ddb):
    assert (
        handle(_event('{"nope": 1}', KEYS["agent"]), make_svc(ddb, []), KEYS, now=1000)["statusCode"] == 400
    )


def test_body_cannot_claim_owner_approval(ddb):  # Codex critical
    body = {**_body(amount=40000), "approved_by": "owner"}
    assert (
        handle(_event(body, KEYS["agent"]), make_svc(ddb, [pay("p1", 40000)]), KEYS, now=1000)["statusCode"]
        == 400
    )


def test_agent_signed_large_payout_is_capped(ddb):
    resp = handle(
        _event(_body(amount=40000), KEYS["agent"]), make_svc(ddb, [pay("p1", 40000)]), KEYS, now=1000
    )
    assert json.loads(resp["body"])["reason"] == "over_agent_cap"


def test_owner_signed_large_payout_is_allowed(ddb):
    resp = handle(
        _event(_body(amount=40000), KEYS["owner"]), make_svc(ddb, [pay("p1", 40000)]), KEYS, now=1000
    )
    assert json.loads(resp["body"])["status"] == "paid"


def test_bool_amount_rejected(ddb):
    body = {**_body(), "amount_cents": True}
    assert (
        handle(_event(body, KEYS["agent"]), make_svc(ddb, [pay("p1", 1500)]), KEYS, now=1000)["statusCode"]
        == 400
    )


def test_first_payout_cannot_exceed_daily_cap(ddb):  # I2
    svc = make_svc(ddb, [pay("p1", 5000)])
    svc.config_lookup = lambda shop: ShopConfig(shop, daily_auto_cap_cents=3000)
    assert svc.payout(req(amount=4000)).reason == "daily_cap"


def test_audit_timestamp_is_utc(ddb):  # M5
    svc = make_svc(ddb, [pay("p1", 1500)])
    svc.payout(req())
    assert all(i["at"].endswith("+00:00") for i in ddb.Table("pagos-audit").scan()["Items"])


def test_reused_idempotency_key_with_different_request_is_rejected(ddb):  # Codex important
    svc = make_svc(ddb, [pay("p1", 1500), pay("p2", 1500)])
    assert svc.payout(req(key="k1")).status == "paid"
    r = svc.payout(req(key="k1", payment_id="p2"))
    assert (r.status, r.reason) == ("rejected", "idempotency_conflict")


def test_paid_result_meta_has_daily_and_audit(ddb):
    svc = make_svc(ddb, [pay("p1", 1500), pay("p2", 1000)])
    svc.payout(req("k0", payment_id="p2", amount=1000))
    r = svc.payout(req())
    m = r.meta
    assert m["approver"] == "agent" and m["idempotency_key"] == "k1"
    assert m["daily_used_cents"] == 2500 and m["daily_cap_cents"] == 30000
    assert m["items_written"] == ["idem", "payout", "daily"]
    audit = ddb.Table("pagos-audit").get_item(Key={"pk": m["audit_id"]})["Item"]
    assert audit["result"] == "paid" and "meta" not in audit


def test_owner_payout_meta_has_no_daily(ddb):
    m = make_svc(ddb, [pay("p1", 9000)]).payout(req(amount=9000, approved_by="owner")).meta
    assert (
        m["approver"] == "owner" and "daily_used_cents" not in m and m["items_written"] == ["idem", "payout"]
    )


def test_rejection_meta_has_audit(ddb):
    m = make_svc(ddb, []).payout(req()).meta
    assert m["approver"] == "agent" and m["audit_id"].startswith("audit#")


def test_handler_returns_request_id_and_no_key_material(ddb):
    resp = handle(
        _event(_body(), KEYS["agent"]), make_svc(ddb, [pay("p1", 1500)]), KEYS, now=1000, request_id="req-1"
    )
    body = json.loads(resp["body"])
    assert body["meta"]["request_id"] == "req-1"
    assert all(k.decode() not in resp["body"] for k in KEYS.values())


def test_daily_read_failure_does_not_fail_a_paid_payout(ddb):
    from botocore.exceptions import ClientError

    svc = make_svc(ddb, [pay("p1", 1500)])
    real = svc.table.get_item

    def flaky(**kw):
        if kw["Key"]["pk"].startswith("daily#"):
            raise ClientError({"Error": {"Code": "ProvisionedThroughputExceededException"}}, "GetItem")
        return real(**kw)

    svc.table.get_item = flaky
    r = svc.payout(req())
    assert r.status == "paid" and "daily_used_cents" not in r.meta
