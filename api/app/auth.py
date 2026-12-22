"""Resolve authenticated Neon users through the Neon Data API.

The Data API verifies the Managed Better Auth JWT and Postgres evaluates
auth.user_id(). The FastAPI service never decodes or trusts unsigned claims.
"""
from __future__ import annotations

import logging
import os
from typing import Any
from uuid import UUID

import httpx
from fastapi import HTTPException, Request

logger = logging.getLogger("ai_council.auth")


async def _lookup_user_id(data_api_url: str, authorization: str) -> str:
    async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
        response = await client.post(
            f"{data_api_url.rstrip('/')}/rpc/current_user_id",
            json={},
            headers={
                "Authorization": authorization,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
    if response.status_code == 401:
        logger.warning("neon_auth_rejected upstream_status=401")
        raise HTTPException(status_code=401, detail="Your Neon session is invalid or expired. Please sign in again.")
    if response.status_code == 403:
        logger.warning("neon_auth_forbidden upstream_status=403")
        raise HTTPException(
            status_code=403,
            detail="Neon denied database access for this session token. Your sign-in has been preserved; please try again later.",
        )
    if response.status_code != 200:
        logger.warning("neon_auth_unavailable upstream_status=%s", response.status_code)
        raise HTTPException(status_code=503, detail="Unable to verify Neon session right now.")
    try:
        return str(UUID(response.json()))
    except (ValueError, TypeError, AttributeError) as exc:
        logger.warning("neon_auth_invalid_identity response_status=%s", response.status_code)
        raise HTTPException(status_code=503, detail="Neon returned an invalid identity response.") from exc


async def require_user(request: Request) -> dict[str, Any]:
    data_api_url = os.getenv("NEON_DATA_API_URL", "").strip().rstrip("/")
    if not data_api_url.startswith("https://"):
        logger.error("neon_auth_not_configured")
        raise HTTPException(status_code=503, detail="Neon authentication is not configured.")
    authorization = request.headers.get("authorization", "")
    if not authorization.startswith("Bearer ") or len(authorization) > 16_384:
        logger.warning("neon_auth_missing_or_invalid_bearer header_present=%s", bool(authorization))
        raise HTTPException(status_code=401, detail="A valid Neon session is required.")
    try:
        user_id = await _lookup_user_id(data_api_url, authorization)
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        logger.warning("neon_auth_transport_error error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Unable to verify Neon session right now.") from exc
    return {"sub": user_id}
