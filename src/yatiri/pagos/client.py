"""Signed calls from the agent's payout tool to Pagos API (HMAC with the agent key + SigV4 for the Function URL)."""

import json
import time
from collections.abc import Callable

from yatiri.pagos.service import PayoutResult
from yatiri.pagos.signing import sign

Transport = Callable[[str, bytes, dict], dict]


def _sigv4_transport(url: str, body: bytes, headers: dict) -> dict:
    from yatiri.sigv4 import post_json

    return post_json(url, body, headers)


class PagosClient:
    def __init__(
        self, url: str, key: bytes, transport: Transport | None = None, clock: Callable[[], float] = time.time
    ):
        self.url, self.key = url.rstrip("/") + "/", key
        self.transport, self.clock = transport or _sigv4_transport, clock

    def payout(
        self, idempotency_key: str, shop_id: str, payment_id: str, payer_token: str, amount_cents: int
    ) -> PayoutResult:
        body = json.dumps(
            {
                "idempotency_key": idempotency_key,
                "shop_id": shop_id,
                "payment_id": payment_id,
                "payer_token": payer_token,
                "amount_cents": amount_cents,
            }
        ).encode()
        ts = int(self.clock())
        headers = {
            "content-type": "application/json",
            "x-timestamp": str(ts),
            "x-signature": sign(body, ts, self.key),
        }
        try:
            data = self.transport(self.url, body, headers)
            return PayoutResult(data["status"], data.get("payout_id"), data.get("reason"), data.get("meta"))
        except Exception:  # noqa: BLE001 - unknown outcome: report rejection; Pagos idempotency makes a retry safe
            return PayoutResult("rejected", None, "pagos_unavailable")
