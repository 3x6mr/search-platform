from app import ratelimit
from app.ratelimit import TokenBucket


def test_bucket_allows_burst_then_refills():
    now = [0.0]
    b = TokenBucket(capacity=3, refill_per_s=1, clock=lambda: now[0])
    assert [b.take("u") for _ in range(3)] == [0, 0, 0]
    wait = b.take("u")
    assert 0.9 < wait <= 1.0
    now[0] += 1.0
    assert b.take("u") == 0
    assert b.take("other") == 0  # buckets are per user


def test_search_returns_429_with_retry_after(make_client, monkeypatch):
    monkeypatch.setattr(ratelimit.SEARCH, "capacity", 2)
    monkeypatch.setattr(ratelimit.SEARCH, "_state", {})
    client = make_client()
    assert client.get("/search", params={"q": "x"}).status_code == 200
    assert client.get("/search", params={"q": "x"}).status_code == 200
    res = client.get("/search", params={"q": "x"})
    assert res.status_code == 429 and int(res.headers["retry-after"]) >= 1
    assert "Too many requests" in res.json()["detail"]
