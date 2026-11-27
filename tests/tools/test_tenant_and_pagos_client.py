import json

from yatiri.pagos.client import PagosClient
from yatiri.pagos.signing import verify
from yatiri.store import tenant


def test_tenant_ledger_assumes_role_tagged_with_shop(monkeypatch):
    calls = []

    class FakeSTS:
        def assume_role(self, **kw):
            calls.append(kw)
            return {
                "Credentials": {
                    "AccessKeyId": "a",
                    "SecretAccessKey": "b",
                    "SessionToken": "c",
                    "Expiration": None,
                }
            }

    monkeypatch.setenv("TENANT_ROLE_ARN", "arn:aws:iam::123456789012:role/yatiri-tenant")
    monkeypatch.setenv("LEDGER_TABLE", "yatiri-ledger")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")  # Lambda sets AWS_REGION; CI has none
    monkeypatch.setattr(tenant, "_sts", lambda: FakeSTS())
    tenant._cache.clear()
    tenant.tenant_ledger("bodega-rosa")
    tenant.tenant_ledger("bodega-rosa")  # cached
    assert len(calls) == 1
    assert calls[0]["Tags"] == [{"Key": "shop_id", "Value": "bodega-rosa"}]
    assert calls[0]["RoleSessionName"] == "shop-bodega-rosa"


def test_pagos_client_signs_body_without_approved_by():
    seen = {}

    def transport(url, body, headers):
        seen.update(url=url, body=body, headers=headers)
        return {"status": "paid", "payout_id": "po_9", "reason": None}

    c = PagosClient("https://pagos.example/", b"agent-key", transport=transport, clock=lambda: 1000)
    r = c.payout("k1", "rosa", "p1", "cust_a", 1500)
    assert (r.status, r.payout_id) == ("paid", "po_9")
    body = json.loads(seen["body"])
    assert "approved_by" not in body and body["amount_cents"] == 1500
    assert verify(seen["body"], 1000, seen["headers"]["x-signature"], b"agent-key", now=1000)


def test_pagos_client_transport_error_is_a_rejection():
    def transport(url, body, headers):
        raise TimeoutError()

    r = PagosClient("https://p.example", b"k", transport=transport, clock=lambda: 1).payout(
        "k", "s", "p", "c", 1
    )
    assert (r.status, r.reason) == ("rejected", "pagos_unavailable")


def test_pagos_client_parses_meta():
    from yatiri.pagos.client import PagosClient

    c = PagosClient(
        "https://pagos.example",
        b"k",
        transport=lambda u, b, h: {
            "status": "paid",
            "payout_id": "po_1",
            "reason": None,
            "meta": {"request_id": "r"},
        },
    )
    assert c.payout("i", "s", "p", "c", 100).meta == {"request_id": "r"}
