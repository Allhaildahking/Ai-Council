from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import auth, main


def test_neon_auth_me_requires_bearer_token(monkeypatch):
    monkeypatch.setenv("NEON_DATA_API_URL", "https://data.example.test/project/rest/v1")
    response = TestClient(main.app).get("/api/v1/auth/me")
    assert response.status_code == 401


def test_neon_auth_me_fails_closed_when_not_configured(monkeypatch):
    monkeypatch.delenv("NEON_DATA_API_URL", raising=False)
    response = TestClient(main.app).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer fake-token"},
    )
    assert response.status_code == 503


def test_neon_auth_me_returns_only_data_api_verified_identity(monkeypatch):
    user_id = "00000000-0000-0000-0000-000000000001"
    monkeypatch.setenv("NEON_DATA_API_URL", "https://data.example.test/project/rest/v1")
    observed = {}

    async def fake_lookup(url, authorization):
        observed["url"] = url
        observed["authorization"] = authorization
        return user_id

    monkeypatch.setattr(auth, "_lookup_user_id", fake_lookup)
    response = TestClient(main.app).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer signed-neon-token"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": user_id,
        "email": None,
        "name": None,
        "email_verified": None,
    }
    assert observed["url"] == "https://data.example.test/project/rest/v1"
    assert observed["authorization"] == "Bearer signed-neon-token"


def test_neon_auth_me_rejects_invalid_session(monkeypatch):
    monkeypatch.setenv("NEON_DATA_API_URL", "https://data.example.test/project/rest/v1")

    async def reject(_url, _authorization):
        raise HTTPException(status_code=401, detail="Invalid or expired Neon session.")

    monkeypatch.setattr(auth, "_lookup_user_id", reject)
    response = TestClient(main.app).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid"},
    )
    assert response.status_code == 401


def test_neon_auth_lookup_rejects_non_https_data_api(monkeypatch):
    monkeypatch.setenv("NEON_DATA_API_URL", "http://data.example.test/project/rest/v1")
    response = TestClient(main.app).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer token"},
    )
    assert response.status_code == 503


def test_neon_auth_me_preserves_forbidden_database_access(monkeypatch):
    monkeypatch.setenv("NEON_DATA_API_URL", "https://data.example.test/project/rest/v1")

    async def deny_access(_url, _authorization):
        raise HTTPException(
            status_code=403,
            detail="Neon denied database access for this session token.",
        )

    monkeypatch.setattr(auth, "_lookup_user_id", deny_access)
    response = TestClient(main.app).get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer signed-neon-token"},
    )
    assert response.status_code == 403
    assert "denied database access" in response.json()["detail"].lower()
