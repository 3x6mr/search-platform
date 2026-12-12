"""Verifies Supabase access tokens (asymmetric JWT signing keys, checked against the JWKS)."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings

ALLOWED_ALGORITHMS = ["ES256", "RS256"]

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    id: UUID
    email: str | None


class TokenVerifier:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        # PyJWKClient caches keys and refetches when it sees an unknown `kid`.
        self._jwks = jwt.PyJWKClient(settings.jwks_url, cache_keys=True, lifespan=600)

    def _signing_key(self, token: str):
        return self._jwks.get_signing_key_from_jwt(token).key

    def verify(self, token: str) -> CurrentUser:
        try:
            claims = jwt.decode(
                token,
                self._signing_key(token),
                algorithms=ALLOWED_ALGORITHMS,
                audience=self._settings.jwt_audience,
                issuer=self._settings.jwt_issuer,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
            return CurrentUser(id=UUID(claims["sub"]), email=claims.get("email"))
        except (jwt.PyJWTError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc


_verifiers: dict[tuple[str, str], TokenVerifier] = {}


def get_verifier(settings: Annotated[Settings, Depends(get_settings)]) -> TokenVerifier:
    # One verifier per issuer/audience, so its JWKS key cache survives across requests.
    key = (settings.jwks_url, settings.jwt_audience)
    if key not in _verifiers:
        _verifiers[key] = TokenVerifier(settings)
    return _verifiers[key]


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verifier.verify(credentials.credentials)


UserDep = Annotated[CurrentUser, Depends(get_current_user)]
