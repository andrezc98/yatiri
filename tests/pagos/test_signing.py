from yatiri.pagos.signing import sign, verify

KEY = b"secret"
BODY = b'{"a":1}'


def test_roundtrip():
    assert verify(BODY, 1000, sign(BODY, 1000, KEY), KEY, now=1000)


def test_stale_timestamp_rejected():
    assert not verify(BODY, 1000, sign(BODY, 1000, KEY), KEY, now=1301)


def test_future_timestamp_rejected():
    assert not verify(BODY, 1000, sign(BODY, 1000, KEY), KEY, now=699)


def test_tampered_body_rejected():
    assert not verify(b'{"a":2}', 1000, sign(BODY, 1000, KEY), KEY, now=1000)


def test_wrong_key_rejected():
    assert not verify(BODY, 1000, sign(BODY, 1000, b"other"), KEY, now=1000)
