"""Unit tests for app/core/security.py — pure functions, no I/O, no mocks needed."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from jose import JWTError, jwt

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


# ── Password hashing ──────────────────────────────────────────────────────────

def test_hash_password_produces_bcrypt_hash():
    hashed = hash_password("mypassword")
    assert hashed.startswith("$2b$")


def test_verify_password_returns_true_for_correct_password():
    hashed = hash_password("correct_password")
    assert verify_password("correct_password", hashed) is True


def test_verify_password_returns_false_for_wrong_password():
    hashed = hash_password("correct_password")
    assert verify_password("wrong_password", hashed) is False


def test_hash_password_produces_different_hashes_for_same_input():
    # bcrypt salts are random; two hashes of the same plaintext must differ
    h1 = hash_password("same_password")
    h2 = hash_password("same_password")
    assert h1 != h2


def test_verify_password_empty_string_does_not_match_non_empty():
    hashed = hash_password("secret")
    assert verify_password("", hashed) is False


# ── Access token ──────────────────────────────────────────────────────────────

def test_create_access_token_returns_string():
    token = create_access_token(str(uuid4()), "user@example.com")
    assert isinstance(token, str)
    assert len(token) > 0


def test_create_access_token_payload_contains_sub():
    user_id = str(uuid4())
    token = create_access_token(user_id, "user@example.com")
    payload = decode_token(token)
    assert payload["sub"] == user_id


def test_create_access_token_payload_type_is_access():
    token = create_access_token(str(uuid4()), "user@example.com")
    payload = decode_token(token)
    assert payload["type"] == "access"


def test_create_access_token_payload_contains_jti():
    token = create_access_token(str(uuid4()), "user@example.com")
    payload = decode_token(token)
    assert "jti" in payload
    assert isinstance(payload["jti"], str)
    assert len(payload["jti"]) > 0


def test_create_access_token_payload_contains_exp():
    token = create_access_token(str(uuid4()), "user@example.com")
    payload = decode_token(token)
    assert "exp" in payload
    assert payload["exp"] > datetime.now(UTC).timestamp()


def test_create_access_token_payload_contains_iat():
    token = create_access_token(str(uuid4()), "user@example.com")
    payload = decode_token(token)
    assert "iat" in payload


def test_create_access_token_two_calls_produce_different_jti():
    uid = str(uuid4())
    t1 = create_access_token(uid, "a@b.com")
    t2 = create_access_token(uid, "a@b.com")
    assert decode_token(t1)["jti"] != decode_token(t2)["jti"]


# ── Refresh token ─────────────────────────────────────────────────────────────

def test_create_refresh_token_returns_tuple():
    result = create_refresh_token(str(uuid4()))
    assert isinstance(result, tuple)
    assert len(result) == 2


def test_create_refresh_token_jti_matches_payload():
    user_id = str(uuid4())
    token, jti = create_refresh_token(user_id)
    payload = decode_token(token)
    assert payload["jti"] == jti


def test_create_refresh_token_type_is_refresh():
    token, _ = create_refresh_token(str(uuid4()))
    payload = decode_token(token)
    assert payload["type"] == "refresh"


def test_create_refresh_token_sub_matches_user_id():
    user_id = str(uuid4())
    token, _ = create_refresh_token(user_id)
    payload = decode_token(token)
    assert payload["sub"] == user_id


def test_access_and_refresh_tokens_have_different_jti():
    uid = str(uuid4())
    access = create_access_token(uid, "a@b.com")
    refresh, jti_r = create_refresh_token(uid)
    jti_a = decode_token(access)["jti"]
    assert jti_a != jti_r


# ── decode_token ──────────────────────────────────────────────────────────────

def test_decode_token_returns_dict_for_valid_token():
    token = create_access_token(str(uuid4()), "x@y.com")
    payload = decode_token(token)
    assert isinstance(payload, dict)


def test_decode_token_raises_jwterror_for_invalid_signature():
    # Tamper with the signature
    token = create_access_token(str(uuid4()), "x@y.com")
    tampered = token[:-4] + "xxxx"
    with pytest.raises(JWTError):
        decode_token(tampered)


def test_decode_token_raises_jwterror_for_garbage_string():
    with pytest.raises(JWTError):
        decode_token("not.a.jwt.token")


def test_decode_token_raises_jwterror_for_expired_token():
    payload = {
        "sub": str(uuid4()),
        "jti": str(uuid4()),
        "type": "access",
        "exp": datetime.now(UTC) - timedelta(minutes=1),
        "iat": datetime.now(UTC) - timedelta(minutes=16),
    }
    expired = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    with pytest.raises(JWTError):
        decode_token(expired)
