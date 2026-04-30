"""Tests for vela.auth — JWT multi-tenant authentication."""

import time

import pytest
from fastapi import HTTPException

from vela.auth import (
    TenantContext,
    create_access_token,
    decode_token,
    hash_password,
    namespace_doc_id,
    tenant_filter_yql,
    verify_password,
)


class TestPasswordHashing:
    def test_hash_and_verify(self) -> None:
        hashed = hash_password("testpass")
        assert verify_password("testpass", hashed)

    def test_wrong_password_fails(self) -> None:
        hashed = hash_password("correct")
        assert not verify_password("wrong", hashed)

    def test_hash_is_different_each_time(self) -> None:
        h1 = hash_password("same")
        h2 = hash_password("same")
        assert h1 != h2  # bcrypt uses random salt


class TestTokenCreation:
    def test_create_and_decode(self) -> None:
        token = create_access_token("alice", "tenant1", ["user"], expires_minutes=5)
        payload = decode_token(token)
        assert payload["sub"] == "alice"
        assert payload["tenant_id"] == "tenant1"
        assert "user" in payload["roles"]

    def test_expired_token_raises(self) -> None:
        import os
        os.environ["VELA_JWT_SECRET"] = "test-secret"
        # Token with -1 minute expiry is immediately expired
        token = create_access_token("bob", "t2", ["user"], expires_minutes=-1)
        with pytest.raises(HTTPException) as exc_info:
            decode_token(token)
        assert exc_info.value.status_code == 401

    def test_invalid_token_raises(self) -> None:
        with pytest.raises(HTTPException) as exc_info:
            decode_token("not.a.valid.token")
        assert exc_info.value.status_code == 401


class TestNamespacing:
    def test_namespace_with_tenant(self) -> None:
        tenant = TenantContext(tenant_id="t1", username="u1", roles=["user"])
        assert namespace_doc_id("doc123", tenant) == "t1::doc123"

    def test_namespace_without_tenant(self) -> None:
        assert namespace_doc_id("doc123", None) == "doc123"

    def test_tenant_filter_with_tenant(self) -> None:
        tenant = TenantContext(tenant_id="t1", username="u1", roles=["user"])
        yql = tenant_filter_yql(tenant)
        assert 't1' in yql
        assert 'tenant_id' in yql

    def test_tenant_filter_without_tenant(self) -> None:
        assert tenant_filter_yql(None) == ""
