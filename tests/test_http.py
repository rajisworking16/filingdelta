"""fd/http.py: User-Agent guard, rate limiter, retry rules, host allowlist."""

import httpx
import pytest
import respx

from fd import http
from fd.http import SecClient, SecConfigError, SecHTTPError, TokenBucket
from tests.fakes import FakeClock

UA = "Test Person test@example.com"
URL = "https://data.sec.gov/submissions/CIK0000104169.json"


def test_missing_user_agent_raises_before_any_request(monkeypatch):
    monkeypatch.setattr(http, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    http.reset_request_count()
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(URL).respond(200, json={})
        with pytest.raises(SecConfigError):
            SecClient().get(URL)
        assert route.call_count == 0
    assert http.REQUEST_COUNT == 0


@pytest.mark.parametrize("bad", ["", "nobody", "Name without-email", "name@x.com"])
def test_malformed_user_agent_rejected(bad):
    with pytest.raises(SecConfigError):
        SecClient(user_agent=bad)


def test_limiter_40_calls_respect_8_per_second():
    clock = FakeClock()
    bucket = TokenBucket(rate=8, capacity=1, clock=clock, sleep=clock.sleep)
    stamps = []
    for _ in range(40):
        bucket.acquire()
        stamps.append(clock.now)
    assert stamps[-1] - stamps[0] >= 39 / 8  # 4.875 s
    for t in stamps:  # no 1-second window holds more than 8 calls
        assert sum(t <= s < t + 1.0 for s in stamps) <= 8


@respx.mock
def test_429_then_200_waits_and_succeeds():
    clock = FakeClock()
    respx.get(URL).mock(side_effect=[httpx.Response(429, headers={"Retry-After": "3"}), httpx.Response(200, text="ok")])
    client = SecClient(user_agent=UA, clock=clock, sleep=clock.sleep)
    assert client.get(URL) == b"ok"
    assert 3.0 in clock.sleeps


@respx.mock
def test_503_retries_with_backoff():
    clock = FakeClock()
    route = respx.get(URL).mock(side_effect=[httpx.Response(503), httpx.Response(503), httpx.Response(200, text="ok")])
    client = SecClient(user_agent=UA, clock=clock, sleep=clock.sleep)
    assert client.get(URL) == b"ok"
    assert route.call_count == 3


@respx.mock
def test_403_fails_immediately_without_retry():
    clock = FakeClock()
    route = respx.get(URL).respond(403)
    client = SecClient(user_agent=UA, clock=clock, sleep=clock.sleep)
    with pytest.raises(SecHTTPError) as e:
        client.get(URL)
    assert e.value.status == 403
    assert route.call_count == 1


@respx.mock
def test_gives_up_after_max_tries():
    clock = FakeClock()
    route = respx.get(URL).respond(500)
    client = SecClient(user_agent=UA, clock=clock, sleep=clock.sleep, max_tries=3)
    with pytest.raises(SecHTTPError):
        client.get(URL)
    assert route.call_count == 3


@respx.mock
def test_sends_user_agent_and_gzip_header():
    route = respx.get(URL).respond(200, text="ok")
    SecClient(user_agent=UA).get(URL)
    req = route.calls.last.request
    assert req.headers["User-Agent"] == UA
    assert "gzip" in req.headers["Accept-Encoding"]


def test_refuses_non_sec_hosts():
    with pytest.raises(ValueError):
        SecClient(user_agent=UA).get("https://example.com/x")
