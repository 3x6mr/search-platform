import json
import logging

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.observability import JsonFormatter, request_id_var


def settings(**kw):
    return Settings(supabase_url="https://example.supabase.co", web_origin="https://app.test", **kw)


def client_with_crash():
    app = create_app(settings())

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret internals")

    return TestClient(app, raise_server_exceptions=False)


def test_every_response_has_a_request_id_and_a_valid_one_is_kept():
    c = TestClient(create_app(settings()))
    assert len(c.get("/health").headers["x-request-id"]) == 16
    assert (
        c.get("/health", headers={"X-Request-ID": "abc12345-trace"}).headers["x-request-id"]
        == "abc12345-trace"
    )
    # Junk or injection attempts in the header are replaced, never echoed.
    assert (
        c.get("/health", headers={"X-Request-ID": "bad\nvalue"}).headers["x-request-id"]
        != "bad\nvalue"
    )


def test_crash_becomes_json_with_cors_and_no_internals():
    res = client_with_crash().get("/boom", headers={"Origin": "https://app.test"})
    assert res.status_code == 500
    body = res.json()
    assert body["detail"].startswith("Something went wrong") and "secret" not in res.text
    assert body["request_id"] == res.headers["x-request-id"]
    assert res.headers["access-control-allow-origin"] == "https://app.test"  # browser can read it


def test_errors_share_one_shape(make_client):
    res = make_client().get("/files/not-a-uuid")
    assert res.status_code == 422
    assert set(res.json()) == {"detail", "request_id"} and isinstance(res.json()["detail"], str)
    res = make_client().get("/files/00000000-0000-0000-0000-000000000000")
    assert res.status_code == 404 and set(res.json()) == {"detail", "request_id"}


def test_ready_is_503_without_a_database():
    res = TestClient(create_app(settings())).get("/health/ready")
    assert res.status_code == 503


def test_ready_checks_the_database(database):
    with TestClient(create_app(settings(database_url=database))) as c:
        assert c.get("/health/ready").json() == {"status": "ready"}


def test_json_logs_carry_the_request_id_and_extras():
    record = logging.makeLogRecord(
        {"name": "http", "levelname": "INFO", "msg": "GET /x 200", "status": 200}
    )
    token = request_id_var.set("req-12345678")
    try:
        record.request_id = request_id_var.get()
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert (
        line["request_id"] == "req-12345678"
        and line["status"] == 200
        and line["msg"] == "GET /x 200"
    )


def test_error_tracking_is_off_without_a_dsn():
    from app.observability import init_error_tracking

    assert init_error_tracking(settings(), "api") is False
