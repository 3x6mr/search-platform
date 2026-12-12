"""Auth tests: /me must accept only valid Supabase access tokens."""

import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.auth import TokenVerifier, get_verifier
from app.config import Settings, get_settings
from app.main import create_app

SUPABASE_URL = "https://example.supabase.co"
ISSUER = f"{SUPABASE_URL}/auth/v1"


class StaticKeyVerifier(TokenVerifier):
    """TokenVerifier that uses a fixed public key instead of fetching the JWKS."""

    def __init__(self, settings: Settings, public_key) -> None:
        super().__init__(settings)
        self._public_key = public_key

    def _signing_key(self, token: str):
        return self._public_key


@pytest.fixture
def keypair():
    private = ec.generate_private_key(ec.SECP256R1())
    return private, private.public_key()


@pytest.fixture
def client(keypair):
    _, public = keypair
    settings = Settings(supabase_url=SUPABASE_URL, web_origin="http://localhost:3000")
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_verifier] = lambda: StaticKeyVerifier(settings, public)
    return TestClient(app)


def make_token(private_key, **overrides) -> str:
    now = int(time.time())
    claims = {
        "sub": str(uuid.uuid4()),
        "email": "reviewer@example.com",
        "aud": "authenticated",
        "iss": ISSUER,
        "role": "authenticated",
        "iat": now,
        "exp": now + 3600,
    }
    claims.update(overrides)
    return jwt.encode(claims, private_key, algorithm="ES256", headers={"kid": "test"})


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_me_returns_user_for_valid_token(client, keypair):
    private, _ = keypair
    user_id = str(uuid.uuid4())
    res = client.get("/me", headers=auth(make_token(private, sub=user_id)))
    assert res.status_code == 200
    assert res.json() == {"id": user_id, "email": "reviewer@example.com"}


def test_me_rejects_missing_token(client):
    res = client.get("/me")
    assert res.status_code == 401


def test_me_rejects_expired_token(client, keypair):
    private, _ = keypair
    past = int(time.time()) - 7200
    res = client.get("/me", headers=auth(make_token(private, iat=past, exp=past + 60)))
    assert res.status_code == 401


def test_me_rejects_wrong_audience(client, keypair):
    private, _ = keypair
    res = client.get("/me", headers=auth(make_token(private, aud="anon")))
    assert res.status_code == 401


def test_me_rejects_wrong_issuer(client, keypair):
    private, _ = keypair
    res = client.get("/me", headers=auth(make_token(private, iss="https://evil.example/auth/v1")))
    assert res.status_code == 401


def test_me_rejects_token_signed_by_another_key(client):
    other = ec.generate_private_key(ec.SECP256R1())
    res = client.get("/me", headers=auth(make_token(other)))
    assert res.status_code == 401


def test_me_rejects_unsigned_token(client):
    token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "aud": "authenticated",
            "iss": ISSUER,
            "exp": int(time.time()) + 3600,
        },
        key=None,
        algorithm="none",
    )
    res = client.get("/me", headers=auth(token))
    assert res.status_code == 401


def test_health_is_public(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "release": "dev"}


def test_security_headers_present(client):
    res = client.get("/health")
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"


def test_real_verifier_wiring_returns_401_not_500():
    """Uses the real get_verifier (no override), so the dependency wiring itself is exercised."""
    settings = Settings(supabase_url=SUPABASE_URL, web_origin="http://localhost:3000")
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    real = TestClient(app, raise_server_exceptions=False)
    assert real.get("/me").status_code == 401
    assert real.get("/me", headers=auth("abc.def.ghi")).status_code == 401
