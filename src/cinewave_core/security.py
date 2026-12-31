"""Passwords, access tokens and one-way hashes."""

import base64
import hashlib
import secrets
from datetime import timedelta
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pwdlib import PasswordHash

from .config import Settings
from .db import now
from .errors import ApiError

passwords = PasswordHash.recommended()
# Checked when an email is unknown, so both cases take equally long.
DUMMY_HASH = passwords.hash(secrets.token_urlsafe())


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def generate_key_pem() -> str:
    return (
        Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )


class TokenSigner:
    """Signs access tokens with Ed25519. Other services verify them with `jwks` alone."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        pem = (
            settings.jwt_private_key.get_secret_value().replace("\\n", "\n")
            if settings.jwt_private_key
            else generate_key_pem()
        )
        key = serialization.load_pem_private_key(pem.encode(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError("JWT_PRIVATE_KEY must be an Ed25519 key")
        self._key = key
        self._public = key.public_key()
        raw = self._public.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        x = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
        self.kid = hashlib.sha256(raw).hexdigest()[:16]
        self.jwks = {
            "keys": [
                {
                    "kty": "OKP",
                    "crv": "Ed25519",
                    "x": x,
                    "kid": self.kid,
                    "alg": "EdDSA",
                    "use": "sig",
                }
            ]
        }

    def sign(self, user: dict[str, Any], session_id: str) -> str:
        issued = now()
        claims = {
            "iss": self.settings.jwt_issuer,
            "aud": self.settings.jwt_audience,
            "sub": str(user["_id"]),
            "sid": session_id,
            "role": user["role"],
            "demo": user["is_demo"],
            "iat": issued,
            "exp": issued + timedelta(minutes=self.settings.access_token_minutes),
        }
        return jwt.encode(claims, self._key, algorithm="EdDSA", headers={"kid": self.kid})

    def verify(self, token: str) -> dict[str, Any]:
        try:
            return jwt.decode(
                token,
                self._public,
                algorithms=["EdDSA"],
                audience=self.settings.jwt_audience,
                issuer=self.settings.jwt_issuer,
                options={"require": ["exp", "sub", "sid"]},
            )
        except jwt.PyJWTError as exc:
            raise unauthorized() from exc


def unauthorized() -> ApiError:
    return ApiError(
        401, "not_signed_in", "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"}
    )
