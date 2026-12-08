"""Unit tests for security helpers and auth request schemas."""
import pytest
from pydantic import ValidationError

from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.schemas.auth import RegisterRequest


def test_password_hash_and_verify():
    raw = "supersecret"
    hashed = hash_password(raw)
    assert hashed != raw
    assert verify_password(raw, hashed) is True
    assert verify_password("wrong", hashed) is False


def test_access_token_roundtrip():
    token = create_access_token(42, {"role": "admin"})
    payload = decode_token(token)
    assert payload is not None
    assert payload["sub"] == "42"
    assert payload["type"] == "access"
    assert payload["role"] == "admin"


def test_refresh_token_type():
    token = create_refresh_token(7)
    payload = decode_token(token)
    assert payload is not None
    assert payload["type"] == "refresh"


def test_register_request_rejects_mismatched_passwords():
    with pytest.raises(ValidationError, match="Пароли не совпадают"):
        RegisterRequest(
            name="Иван Иванов",
            email="ivan@example.com",
            password="password123",
            confirmPassword="password456",
        )


def test_register_request_accepts_matching_passwords():
    req = RegisterRequest(
        name="Иван Иванов",
        email="ivan@example.com",
        password="password123",
        confirmPassword="password123",
    )
    assert req.password == req.confirmPassword
