from datetime import timedelta

from tests.domain.factories import NOW
from yatiri.session.baggage import session_id_from_baggage
from yatiri.session.store import SessionStore


def test_create_and_get(tables):
    st = SessionStore(tables["sessions"])
    st.create("s" * 40, "bodega-rosa", "cust_ana", NOW)
    s = st.get("s" * 40)
    assert (s.shop_id, s.payer_token, s.pending_card_hash, s.confirmed_hash) == (
        "bodega-rosa",
        "cust_ana",
        None,
        None,
    )
    assert st.get("missing") is None


def test_confirm_only_matching_pending_hash(tables):
    st = SessionStore(tables["sessions"])
    st.create("s1", "rosa", "cust_a", NOW)
    st.set_pending("s1", "h1", 2000, "p1")
    assert st.confirm("s1", "other") is False
    assert st.get("s1").confirmed_hash is None
    assert st.confirm("s1", "h1") is True
    assert st.get("s1").confirmed_hash == "h1"


def test_consume_confirmation_once(tables):
    st = SessionStore(tables["sessions"])
    st.create("s1", "rosa", "cust_a", NOW)
    st.set_pending("s1", "h1", 2000, "p1")
    st.confirm("s1", "h1")
    assert st.consume_confirmation("s1", "h1") is True
    assert st.consume_confirmation("s1", "h1") is False


def test_new_pending_clears_previous_confirmation(tables):
    st = SessionStore(tables["sessions"])
    st.create("s1", "rosa", "cust_a", NOW)
    st.set_pending("s1", "h1", 2000, "p1")
    st.confirm("s1", "h1")
    st.set_pending("s1", "h2", 3000, "p2")
    s = st.get("s1")
    assert (s.confirmed_hash, s.pending_card_hash, s.pending_amount_cents) == (None, "h2", 3000)


def test_two_injections_pause_for_24h(tables):
    st = SessionStore(tables["sessions"])
    st.strike("rosa", "cust_m", "injection", NOW)
    s = st.strike("rosa", "cust_m", "injection", NOW)
    assert s.paused_until == NOW + timedelta(hours=24)


def test_three_refused_pause(tables):
    st = SessionStore(tables["sessions"])
    for _ in range(3):
        s = st.strike("rosa", "cust_m", "refused", NOW)
    assert s.paused_until is not None


def test_pause_expires(tables):
    st = SessionStore(tables["sessions"])
    st.strike("rosa", "cust_m", "injection", NOW)
    st.strike("rosa", "cust_m", "injection", NOW)
    assert st.payer_status("rosa", "cust_m", NOW + timedelta(hours=24, minutes=1)).paused_until is None
    assert st.payer_status("rosa", "cust_m", NOW + timedelta(hours=23)).paused_until is not None


def test_strikes_are_per_shop(tables):
    st = SessionStore(tables["sessions"])
    st.strike("rosa", "cust_m", "injection", NOW)
    st.strike("rosa", "cust_m", "injection", NOW)
    assert st.payer_status("web", "cust_m", NOW).paused_until is None


def test_baggage_parsing():
    assert session_id_from_baggage("a=1,session.id=abc123,harness.id=h") == "abc123"
    assert session_id_from_baggage(" session.id = abc ") == "abc"
    assert session_id_from_baggage("a=1") is None
    assert session_id_from_baggage(None) is None


def test_strike_also_counts_per_shop_day(tables):
    s = SessionStore(tables["sessions"])
    s.strike("bodega-rosa", "cust_a", "refused", NOW)
    s.strike("bodega-rosa", "cust_b", "injection", NOW)
    s.strike("sabor-online", "cust_a", "refused", NOW)
    assert s.daily_counts("bodega-rosa", NOW.date()) == {"refused": 1, "injection": 1}


def test_daily_counter_survives_pause_reset(tables):
    s = SessionStore(tables["sessions"])
    for _ in range(3):
        s.strike("bodega-rosa", "cust_a", "injection", NOW)  # the 2nd pauses and resets the payer counters
    assert s.daily_counts("bodega-rosa", NOW.date())["injection"] == 3


def test_daily_counts_lima_day(tables):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    late = datetime(2026, 11, 20, 23, 30, tzinfo=ZoneInfo("America/Lima"))  # 04:30 UTC on the 21st
    s = SessionStore(tables["sessions"])
    s.strike("bodega-rosa", "cust_a", "refused", late.astimezone(ZoneInfo("UTC")))
    assert s.daily_counts("bodega-rosa", date(2026, 11, 20)) == {"refused": 1, "injection": 0}
    assert s.daily_counts("bodega-rosa", date(2026, 11, 21)) == {"refused": 0, "injection": 0}
