"""Read the harness session id from the W3C baggage header the Gateway forwards to tools and hooks."""


def session_id_from_baggage(baggage: str | None) -> str | None:
    for part in (baggage or "").split(","):
        key, _, value = part.partition("=")
        if key.strip() == "session.id" and value.strip():
            return value.strip()
    return None
