"""Durable, owner-scoped Council session storage backed by the Neon Data API."""
from __future__ import annotations

import httpx
from typing import Any


class SessionStorageError(RuntimeError):
    pass


class SessionNotFoundError(SessionStorageError):
    pass


class SessionConflictError(SessionStorageError):
    pass


class NeonSessionStore:
    @staticmethod
    def _headers(authorization: str, *, prefer: str | None = None) -> dict[str, str]:
        headers = {
            "Authorization": authorization,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    @staticmethod
    def _rows(response: httpx.Response, *, allowed_statuses: tuple[int, ...] = (200,)) -> list[dict[str, Any]]:
        if response.status_code not in allowed_statuses:
            raise SessionStorageError("Unable to access Council session storage.")
        if response.status_code == 204:
            return []
        try:
            rows = response.json()
        except ValueError as exc:
            raise SessionStorageError("Neon returned an invalid session response.") from exc
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise SessionStorageError("Neon returned an invalid session response.")
        return rows

    async def list(
        self, *, data_api_url: str, authorization: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                response = await client.get(
                    f"{data_api_url.rstrip('/')}/council_sessions",
                    params={
                        "select": "id,title,mode,rounds,status,version,created_at,updated_at,last_active_at",
                        "order": "updated_at.desc",
                        "limit": str(limit),
                    },
                    headers=self._headers(authorization),
                )
            return self._rows(response)
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise SessionStorageError("Unable to load Council sessions from Neon.") from exc

    async def search(
        self, *, data_api_url: str, authorization: str, query: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        cleaned = query.strip()[:120]
        if not cleaned:
            return await self.list(data_api_url=data_api_url, authorization=authorization, limit=limit)
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
                response = await client.post(
                    f"{data_api_url.rstrip('/')}/rpc/search_council_sessions",
                    headers=self._headers(authorization),
                    json={"p_query": cleaned, "p_limit": max(1, min(limit, 50))},
                )
            return self._rows(response)
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise SessionStorageError("Unable to search Council conversations in Neon.") from exc

    async def get(
        self, *, data_api_url: str, authorization: str, session_id: str
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                response = await client.get(
                    f"{data_api_url.rstrip('/')}/council_sessions",
                    params={
                        "id": f"eq.{session_id}",
                        "select": "id,title,mode,rounds,status,version,transcript,created_at,updated_at,last_active_at",
                        "limit": "1",
                    },
                    headers=self._headers(authorization),
                )
            rows = self._rows(response)
            if len(rows) != 1:
                raise SessionNotFoundError("Council session not found.")
            return rows[0]
        except SessionStorageError:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise SessionStorageError("Unable to load Council session from Neon.") from exc

    async def create(
        self, *, data_api_url: str, authorization: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                response = await client.post(
                    f"{data_api_url.rstrip('/')}/council_sessions",
                    params={"select": "id,title,mode,rounds,status,version,transcript,created_at,updated_at,last_active_at"},
                    headers=self._headers(authorization, prefer="return=representation"),
                    json=payload,
                )
            rows = self._rows(response, allowed_statuses=(200, 201))
            if len(rows) != 1:
                raise SessionStorageError("Neon did not return the created Council session.")
            return rows[0]
        except SessionStorageError:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise SessionStorageError("Unable to create Council session in Neon.") from exc

    async def update(
        self, *, data_api_url: str, authorization: str,
        session_id: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        expected_version = payload.get("expected_version")
        if not isinstance(expected_version, int) or expected_version < 1:
            raise SessionStorageError("A valid expected session version is required.")
        update_payload = {key: value for key, value in payload.items() if key != "expected_version"}
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                response = await client.patch(
                    f"{data_api_url.rstrip('/')}/council_sessions",
                    params={
                        "id": f"eq.{session_id}",
                        "version": f"eq.{expected_version}",
                        "select": "id,title,mode,rounds,status,version,transcript,created_at,updated_at,last_active_at",
                    },
                    headers=self._headers(authorization, prefer="return=representation"),
                    json=update_payload,
                )
            rows = self._rows(response)
            if len(rows) != 1:
                # RLS hides another user's row. Only report a conflict after
                # an owner-scoped read proves the session belongs to this user.
                await self.get(
                    data_api_url=data_api_url,
                    authorization=authorization,
                    session_id=session_id,
                )
                raise SessionConflictError("Council session changed since it was loaded. Refresh before saving.")
            return rows[0]
        except SessionStorageError:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise SessionStorageError("Unable to update Council session in Neon.") from exc

    async def delete(
        self, *, data_api_url: str, authorization: str, session_id: str
    ) -> None:
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                response = await client.delete(
                    f"{data_api_url.rstrip('/')}/council_sessions",
                    params={"id": f"eq.{session_id}", "select": "id"},
                    headers=self._headers(authorization, prefer="return=representation"),
                )
            rows = self._rows(response, allowed_statuses=(200, 204))
            if len(rows) != 1:
                raise SessionStorageError("Council session not found.")
        except SessionStorageError:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise SessionStorageError("Unable to delete Council session from Neon.") from exc


session_store = NeonSessionStore()
