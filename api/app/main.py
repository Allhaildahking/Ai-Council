import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Literal
from uuid import UUID

import httpx

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.approvals import ApprovalError, ApprovalStorageError, approval_store
from app.auth import require_user
from app.orchestrator import run_council
from app.web_search import search_web
from app.providers import configured_providers
from app.mcp_transport import handle_mcp_request
from app.tool_registry import list_tools
from app.sessions import SessionConflictError, SessionNotFoundError, SessionStorageError, session_store

# Public interactive API documentation is disabled in production. Keep route
# discovery behind authenticated operational tooling rather than exposing it.
app = FastAPI(
    title="AI Council API",
    version="0.3.1",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


logger = logging.getLogger("ai_council.request")


@app.middleware("http")
async def request_observability(request: Request, call_next):
    supplied_id = request.headers.get("x-request-id", "")
    safe_id = (
        supplied_id
        if 1 <= len(supplied_id) <= 64
        and all(character.isascii() and (character.isalnum() or character in "._-") for character in supplied_id)
        else secrets.token_hex(16)
    )
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        route = request.scope.get("route")
        path = getattr(route, "path", None)
        if not path:
            path = "/" + "/".join([segment for segment in request.url.path.split("/") if segment][:3])
        logger.error(json.dumps({
            "event": "request_failed",
            "request_id": safe_id,
            "method": request.method,
            "path": path,
            "duration_ms": duration_ms,
            "error_type": type(exc).__name__,
        }, separators=(",", ":")))
        raise

    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if not path:
        path = "/" + "/".join([segment for segment in request.url.path.split("/") if segment][:3])
    log_record = {
        "event": "request_complete",
        "request_id": safe_id,
        "method": request.method,
        "path": path,
        "status_code": response.status_code,
        "duration_ms": duration_ms,
    }
    message = json.dumps(log_record, separators=(",", ":"))
    if response.status_code >= 500:
        logger.warning(message)
    else:
        logger.info(message)
    response.headers["X-Request-ID"] = safe_id
    response.headers["Server-Timing"] = f"app;dur={duration_ms}"
    return response


@app.exception_handler(RequestValidationError)
async def sanitized_validation_error_handler(request: Request, exc: RequestValidationError):
    # FastAPI's default validation response includes rejected input values.
    # Never echo request bodies: they may contain provider API keys or user content.
    safe_errors = [
        {
            "loc": error.get("loc", []),
            "msg": error.get("msg", "Invalid request."),
            "type": error.get("type", "value_error"),
        }
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": safe_errors})
origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if item.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Accept", "MCP-Protocol-Version", "Mcp-Method", "Mcp-Name", "X-Council-Gateway-Key", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Server-Timing"],
)

COUNCIL_MODES = ["debate", "open_council", "research", "expert", "decision", "autonomous", "trading_council"]

# Distributed rate limiting is used when Upstash Redis is configured.
# The process-local fallback keeps development usable but is not multi-worker safe.
_COUNCIL_LIMIT_LOCK = threading.Lock()
_COUNCIL_REQUESTS: dict[str, deque[float]] = defaultdict(deque)
_UPSTASH_LIMIT_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return {0, math.max(1, tonumber(oldest[2]) + window - now)}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return {1, 0}
"""


def _gateway_forwarded_client_ip(request: Request) -> str | None:
    """Return the visitor IP the web server forwarded, only if it is trustworthy.

    Every browser request reaches this API through the Next.js web server, so
    request.client is always the web server, not the visitor. That made the
    per-IP rate-limit bucket one bucket shared by all users. The web server
    passes the visitor's address in X-Council-Client-IP. The header is honoured
    only when the request also carries the correct gateway secret, so a direct
    caller cannot choose its own bucket. An absent or malformed value is ignored.
    """
    expected = os.getenv("COUNCIL_GATEWAY_SECRET", "").strip()
    forwarded = request.headers.get("x-council-client-ip", "").strip()
    if not expected or not forwarded:
        return None
    supplied = request.headers.get("x-council-gateway-key", "")
    if not secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        return None
    try:
        return str(ipaddress.ip_address(forwarded))
    except ValueError:
        return None


def _client_key(request: Request) -> str:
    forwarded = _gateway_forwarded_client_ip(request)
    if forwarded:
        return forwarded
    # request.client is populated by the ASGI server's proxy-header middleware
    # when the proxy is trusted; do not blindly trust user-supplied X-Forwarded-For.
    return request.client.host if request.client else "unknown"


async def _consume_upstash(key: str, limit: int, window_ms: int) -> int | None:
    redis_url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
    redis_token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
    if not redis_url or not redis_token:
        return None
    now_ms = int(time.time() * 1000)
    command = [
        "EVAL", _UPSTASH_LIMIT_SCRIPT, "1", key, str(now_ms),
        str(window_ms), str(limit), secrets.token_urlsafe(18),
    ]
    try:
        async with httpx.AsyncClient(timeout=3.0, follow_redirects=False) as client:
            response = await client.post(
                redis_url,
                json=command,
                headers={"Authorization": f"Bearer {redis_token}"},
            )
        response.raise_for_status()
        payload = response.json()
        result = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(result, list) or len(result) != 2:
            raise RuntimeError("Invalid Redis rate-limit response.")
        if int(result[0]) != 1:
            return max(1, (int(result[1]) + 999) // 1000)
        return 0
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError) as exc:
        raise HTTPException(
            status_code=503,
            detail="Shared rate limiting is temporarily unavailable.",
        ) from exc


async def enforce_shared_rate_limit(
    request: Request, *, scope: str, per_minute: int, per_hour: int,
    identity: str | None = None,
) -> None:
    # Keep both network and verified-account buckets. A user changing networks
    # cannot reset their account quota, while one noisy client IP remains bounded.
    client_key = _client_key(request)
    bucket_keys = [f"{scope}:ip:{client_key}"]
    if identity:
        identity_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        bucket_keys.append(f"{scope}:user:{identity_hash}")

    redis_url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip()
    redis_token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
    if bool(redis_url) != bool(redis_token):
        raise HTTPException(status_code=503, detail="Shared rate limiter configuration is incomplete.")
    redis_configured = bool(redis_url and redis_token)
    if redis_configured and not redis_url.startswith("https://"):
        raise HTTPException(status_code=503, detail="Shared rate limiter must use HTTPS.")
    if redis_configured:
        for bucket_key in bucket_keys:
            for limit, window in ((per_minute, 60_000), (per_hour, 3_600_000)):
                retry_after = await _consume_upstash(
                    f"ai-council:ratelimit:{bucket_key}:{window}",
                    limit,
                    window,
                )
                if retry_after:
                    raise HTTPException(
                        status_code=429,
                        detail="Request rate limit reached. Please wait before retrying.",
                        headers={"Retry-After": str(retry_after)},
                    )
        return

    now = time.monotonic()
    with _COUNCIL_LIMIT_LOCK:
        for bucket_key in bucket_keys:
            starts = _COUNCIL_REQUESTS.get(bucket_key)
            if starts is None:
                if len(_COUNCIL_REQUESTS) >= 5000:
                    stale = [
                        key for key, values in _COUNCIL_REQUESTS.items()
                        if not values or values[-1] <= now - 3600
                    ]
                    for key in stale:
                        _COUNCIL_REQUESTS.pop(key, None)
                if len(_COUNCIL_REQUESTS) >= 5000:
                    raise HTTPException(status_code=503, detail="Rate limiter capacity reached.")
                starts = _COUNCIL_REQUESTS[bucket_key]
            while starts and starts[0] <= now - 3600:
                starts.popleft()
            minute_count = sum(1 for started in starts if started > now - 60)
            if minute_count >= per_minute or len(starts) >= per_hour:
                retry_after = 60 if minute_count >= per_minute else 3600
                raise HTTPException(
                    status_code=429,
                    detail="Request rate limit reached. Please wait before retrying.",
                    headers={"Retry-After": str(retry_after)},
                )
        for bucket_key in bucket_keys:
            _COUNCIL_REQUESTS[bucket_key].append(now)
        if len(_COUNCIL_REQUESTS) > 5000:
            stale = [
                key for key, values in _COUNCIL_REQUESTS.items()
                if not values or values[-1] <= now - 3600
            ]
            for key in stale:
                _COUNCIL_REQUESTS.pop(key, None)


def require_gateway(request: Request):
    expected = os.getenv("COUNCIL_GATEWAY_SECRET", "").strip()
    supplied = request.headers.get("x-council-gateway-key", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Council gateway authentication is not configured.")
    # Compare bytes: secrets.compare_digest raises TypeError on str values with
    # non-ASCII characters, which would turn a bad header into an HTTP 500.
    if not secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid gateway credentials.")

BYOK_DEFAULT_MODELS = {
    "groq": "openai/gpt-oss-20b",
    "google": "gemini-3.1-flash-lite",
    "openrouter": "openrouter/free",
    "cloudflare": "@cf/meta/llama-3.1-8b-instruct-fast",
}


class BYOKProviderRequest(BaseModel):
    # Client keys are request-scoped only. Never persist or log this model.
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, max_length=96, pattern=r"^byok-(groq|google|openrouter|cloudflare)-[A-Za-z0-9_-]{1,64}$")
    vendor: Literal["groq", "google", "openrouter", "cloudflare"]
    api_key: str = Field(min_length=1, max_length=512)
    model: str | None = Field(default=None, max_length=160)
    account_id: str | None = Field(default=None, max_length=64)

    @field_validator("api_key")
    @classmethod
    def trim_api_key(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Provider API key must not be blank.")
        return cleaned

    @field_validator("model")
    @classmethod
    def normalize_model(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def validate_provider_route(self):
        if self.id and not self.id.startswith(f"byok-{self.vendor}-"):
            raise ValueError("Provider ID must match its vendor.")
        if self.model and self.model != BYOK_DEFAULT_MODELS[self.vendor]:
            raise ValueError("This provider model is not enabled for BYOK.")
        if self.vendor == "cloudflare":
            if not self.account_id or not self.account_id.isalnum():
                raise ValueError("A valid Cloudflare account ID is required.")
        elif self.account_id:
            raise ValueError("Account ID is only supported for Cloudflare.")
        return self

_WEB_SEARCH_TERMS = (
    "latest", "current", "currently", "today", "tonight", "this week", "this month",
    "right now", "as of now", "breaking", "recent", "recently", "2026", "2025", "news",
    "price", "pricing", "stock price", "bitcoin price", "btc price", "ethereum price", "eth price", "gold price", "xauusd", "exchange rate",
    "weather", "forecast", "score", "live score", "standings", "schedule", "election",
    "release notes", "latest version", "announced", "announcement", "market cap", "trading volume",
    "who won", "what happened", "when is", "where can i", "near me",
    "look up", "find online", "search the web", "on the internet", "sources for",
    "research the latest", "research ", "compare these products", "reviews of",
)


_MAX_SEARCH_QUERY_CHARS = 300


def build_search_query(prompt: str) -> str:
    """Bound a prompt to the search provider's query limit.

    Prompts may be up to 12,000 characters, but search_web() rejects queries
    over 300. Sending the raw prompt made every long prompt that contained a
    search trigger word fail with a 502 before any model was called.
    """
    collapsed = " ".join(prompt.split())
    if len(collapsed) <= _MAX_SEARCH_QUERY_CHARS:
        return collapsed
    cut = collapsed[:_MAX_SEARCH_QUERY_CHARS]
    # Prefer ending on a word boundary so the query is not a clipped word.
    boundary = cut.rfind(" ")
    return (cut[:boundary] if boundary >= _MAX_SEARCH_QUERY_CHARS // 2 else cut).rstrip()


def should_search_web(prompt: str, manual_search: bool = False) -> bool:
    """Use live search for explicit requests and prompts needing fresh/external facts."""
    if manual_search:
        return True
    normalized = " ".join(prompt.lower().split())
    return any(term in normalized for term in _WEB_SEARCH_TERMS)


class CouncilRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=12000)
    session_id: UUID | None = None
    context_event_count: int = Field(default=100, ge=0, le=100)
    # roundtable and synthesis remain accepted for backwards compatibility.
    mode: str = Field(default="open_council", pattern="^(debate|open_council|research|expert|decision|autonomous|trading_council|roundtable|synthesis)$")
    rounds: int = Field(default=1, ge=1, le=5)
    round_offset: int = Field(default=0, ge=0, le=4)
    prior_context: list[dict[str, str]] = Field(default_factory=list, max_length=32)
    max_tokens_per_model: int = Field(default=600, ge=64, le=1200)
    user_providers: list[BYOKProviderRequest] = Field(default_factory=list, max_length=4)
    active_provider_ids: list[str] | None = Field(default=None, max_length=9)
    provider_roles: dict[str, str] = Field(default_factory=dict, max_length=9)
    pinned_models: dict[str, str] = Field(default_factory=dict, max_length=9)
    auto_summary: bool = Field(default=True)
    manual_search: bool = Field(default=False)

    @field_validator("prompt")
    @classmethod
    def prompt_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Prompt must contain non-whitespace text.")
        return cleaned

    @model_validator(mode="after")
    def byok_provider_ids_must_be_unique(self):
        ids = [
            provider.id or f"byok-{provider.vendor}-{index}"
            for index, provider in enumerate(self.user_providers)
        ]
        if len(ids) != len(set(ids)):
            raise ValueError("BYOK provider IDs must be unique.")
        return self


class ApprovalCreateRequest(BaseModel):
    action: str = Field(min_length=1, max_length=80)
    tool_id: str = Field(min_length=1, max_length=120)
    target: str = Field(min_length=1, max_length=500)
    parameters: dict = Field(default_factory=dict)
    estimated_cost: str = Field(default="unknown", max_length=120)
    requested_by: str = Field(default="unverified-client", max_length=120)

class ApprovalTokenRequest(BaseModel):
    approval_token: str = Field(min_length=20, max_length=160)

class ApprovalDecisionRequest(ApprovalTokenRequest):
    decision: str = Field(pattern="^(approved|rejected)$")


CouncilMode = Literal["debate", "open_council", "research", "expert", "decision", "autonomous", "trading_council"]
SessionStatus = Literal["active", "completed", "interrupted"]


class SessionMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)
    type: Literal[
        "user_prompt", "message", "round_summary", "synthesis",
        "provider_error", "summary_error", "session_error",
        "session_stopped", "web_sources",
    ] = "message"
    metadata: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def message_role_matches_type(self):
        if self.role == "user" and self.type == "message":
            self.type = "user_prompt"
        elif self.type == "user_prompt" and self.role != "user":
            raise ValueError("User prompt events must use the user role.")
        elif self.role == "user":
            raise ValueError("Only user prompt events may use the user role.")
        elif self.type == "user_prompt":
            raise ValueError("User prompt events must use the user role.")
        return self

    @field_validator("content")
    @classmethod
    def session_message_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Session messages must contain non-whitespace text.")
        return cleaned


def _validate_transcript_size(messages: list[SessionMessage]) -> None:
    encoded = json.dumps(
        [message.model_dump() for message in messages],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(encoded) > 256 * 1024:
        raise ValueError("Session transcript exceeds the 256 KB limit.")


class SessionCreateRequest(BaseModel):
    title: str = Field(default="New session", min_length=1, max_length=120)
    mode: CouncilMode = "open_council"
    rounds: int = Field(default=1, ge=1, le=5)
    status: SessionStatus = "active"
    transcript: list[SessionMessage] = Field(default_factory=list, max_length=100)

    @field_validator("title")
    @classmethod
    def session_title_must_not_be_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Session title must contain non-whitespace text.")
        return cleaned

    @model_validator(mode="after")
    def transcript_must_fit_storage_limit(self):
        _validate_transcript_size(self.transcript)
        return self


class SessionUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=120)
    mode: CouncilMode | None = None
    rounds: int | None = Field(default=None, ge=1, le=5)
    status: SessionStatus | None = None
    transcript: list[SessionMessage] | None = Field(default=None, max_length=100)

    @field_validator("title")
    @classmethod
    def optional_title_must_not_be_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Session title must contain non-whitespace text.")
        return cleaned

    @model_validator(mode="after")
    def update_must_contain_changes(self):
        if all(
            getattr(self, field) is None
            for field in ("title", "mode", "rounds", "status", "transcript")
        ):
            raise ValueError("At least one session field must be supplied.")
        if self.transcript is not None:
            _validate_transcript_size(self.transcript)
        return self



@app.get("/api/v1/account/export")
async def export_account_data(
    http_request: Request,
    _: None = Depends(require_gateway),
    user: dict = Depends(require_user),
):
    """Export the authenticated user's non-secret application data.

    Each Data API query is evaluated under the caller's JWT and RLS policies.
    OAuth verifier material, encrypted provider tokens, capability hashes,
    idempotency keys, and request hashes are deliberately excluded.
    """
    await enforce_shared_rate_limit(
        http_request, scope="account-export", per_minute=2, per_hour=10,
        identity=user["sub"],
    )
    authorization = http_request.headers.get("authorization", "")
    base = session_data_api_url().rstrip("/")
    selections = {
        "council_sessions": "id,title,mode,rounds,status,version,transcript,created_at,updated_at,last_active_at",
        "action_approvals": "id,action,tool_id,target,parameters,estimated_cost,status,created_at,expires_at,decision_at,executed_at,result,failure_code",
        "github_connections": "id,github_user_id,github_login,scopes,token_type,connected_at,updated_at,last_used_at,revoked_at",
        "integration_audit_log": "id,integration,event_type,resource_ref,metadata,created_at",
    }
    exported: dict[str, list[dict]] = {}
    page_size = 500
    max_rows_per_table = 5000
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            for table, columns in selections.items():
                table_rows: list[dict] = []
                offset = 0
                while True:
                    response = await client.get(
                        f"{base}/{table}",
                        params={
                            "select": columns,
                            "order": "id.asc",
                            "limit": str(page_size),
                            "offset": str(offset),
                        },
                        headers={"Authorization": authorization, "Accept": "application/json"},
                    )
                    if response.status_code != 200:
                        raise HTTPException(status_code=503, detail="Unable to export account data right now.")
                    rows = response.json()
                    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                        raise HTTPException(status_code=503, detail="The data service returned an invalid export.")
                    if not rows:
                        break
                    table_rows.extend(rows)
                    if len(table_rows) > max_rows_per_table:
                        raise HTTPException(
                            status_code=413,
                            detail="This account export is larger than the current export limit. Contact support for a complete archive.",
                        )
                    if len(rows) < page_size:
                        break
                    offset += len(rows)
                exported[table] = table_rows
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=503, detail="Unable to export account data right now.") from exc
    return {
        "export_version": 1,
        "user_id": user["sub"],
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "complete": True,
        "row_counts": {table: len(rows) for table, rows in exported.items()},
        "data": exported,
    }

@app.get("/api/v1/auth/me")
async def auth_me(user: dict = Depends(require_user)):
    return {
        "id": user["sub"],
        "email": user.get("email"),
        "name": user.get("name"),
        "email_verified": user.get("email_verified"),
    }


def session_data_api_url() -> str:
    url = os.getenv("NEON_DATA_API_URL", "").strip().rstrip("/")
    if not url.startswith("https://"):
        raise HTTPException(status_code=503, detail="Neon session storage is not configured.")
    return url


@app.get("/api/v1/sessions")
async def list_sessions(
    http_request: Request,
    q: str = Query(default="", max_length=120),
    _: None = Depends(require_gateway),
    user: dict = Depends(require_user),
):
    await enforce_shared_rate_limit(
        http_request, scope="session-list", per_minute=30, per_hour=300,
        identity=user["sub"],
    )
    try:
        search_query = q.strip()
        if search_query:
            sessions = await session_store.search(
                data_api_url=session_data_api_url(),
                authorization=http_request.headers.get("authorization", ""),
                query=search_query,
                limit=50,
            )
        else:
            sessions = await session_store.list(
                data_api_url=session_data_api_url(),
                authorization=http_request.headers.get("authorization", ""),
                limit=50,
            )
        return {"sessions": sessions}
    except SessionStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/sessions")
async def create_session(
    request: SessionCreateRequest,
    http_request: Request,
    _: None = Depends(require_gateway),
    user: dict = Depends(require_user),
):
    await enforce_shared_rate_limit(
        http_request, scope="session-create", per_minute=10, per_hour=100,
        identity=user["sub"],
    )
    payload = request.model_dump()
    payload["transcript"] = [message.model_dump() for message in request.transcript]
    try:
        return await session_store.create(
            data_api_url=session_data_api_url(),
            authorization=http_request.headers.get("authorization", ""),
            payload=payload,
        )
    except SessionStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/v1/sessions/{session_id}")
async def get_session(
    session_id: UUID,
    http_request: Request,
    _: None = Depends(require_gateway),
    user: dict = Depends(require_user),
):
    await enforce_shared_rate_limit(
        http_request, scope="session-read", per_minute=30, per_hour=300,
        identity=user["sub"],
    )
    try:
        return await session_store.get(
            data_api_url=session_data_api_url(),
            authorization=http_request.headers.get("authorization", ""),
            session_id=str(session_id),
        )
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Council session not found.") from exc
    except SessionStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.patch("/api/v1/sessions/{session_id}")
async def update_session(
    session_id: UUID,
    request: SessionUpdateRequest,
    http_request: Request,
    _: None = Depends(require_gateway),
    user: dict = Depends(require_user),
):
    await enforce_shared_rate_limit(
        http_request, scope="session-update", per_minute=20, per_hour=200,
        identity=user["sub"],
    )
    payload = request.model_dump(exclude_unset=True, exclude_none=True)
    if "transcript" in payload:
        payload["transcript"] = [message.model_dump() for message in request.transcript or []]
    try:
        return await session_store.update(
            data_api_url=session_data_api_url(),
            authorization=http_request.headers.get("authorization", ""),
            session_id=str(session_id),
            payload=payload,
        )
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Council session not found.") from exc
    except SessionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SessionStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.delete("/api/v1/sessions/{session_id}")
async def delete_session(
    session_id: UUID,
    http_request: Request,
    _: None = Depends(require_gateway),
    user: dict = Depends(require_user),
):
    await enforce_shared_rate_limit(
        http_request, scope="session-delete", per_minute=5, per_hour=30,
        identity=user["sub"],
    )
    try:
        await session_store.delete(
            data_api_url=session_data_api_url(),
            authorization=http_request.headers.get("authorization", ""),
            session_id=str(session_id),
        )
        return {"deleted": True}
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Council session not found.") from exc
    except SessionStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/v1/integrations/github")
async def github_connection_status(request: Request, user: dict = Depends(require_user)):
    data_api_url = os.getenv("NEON_DATA_API_URL", "").strip().rstrip("/")
    if not data_api_url:
        raise HTTPException(status_code=503, detail="Neon Data API is not configured.")
    authorization = request.headers.get("authorization", "")
    url = f"{data_api_url}/github_connections"
    params = {
        "select": "id,github_login,scopes,connected_at,last_used_at",
        "revoked_at": "is.null",
        "order": "connected_at.desc",
    }
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
            response = await client.get(
                url,
                params=params,
                headers={"Authorization": authorization, "Accept": "application/json"},
            )
        if response.status_code != 200:
            raise HTTPException(status_code=503, detail="Unable to load GitHub connection status.")
        connections = response.json()
        if not isinstance(connections, list):
            raise HTTPException(status_code=503, detail="Neon returned an invalid connection response.")
        return {"connected": bool(connections), "connections": connections, "user_id": user["sub"]}
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Unable to load GitHub connection status.") from exc



async def _database_tcp_ready() -> bool:
    """Check Neon Postgres network reachability without exposing connection details."""
    from urllib.parse import urlsplit

    database_url = os.getenv("DATABASE_URL", "").strip()
    try:
        parsed = urlsplit(database_url)
        if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
            return False
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(parsed.hostname, parsed.port or 5432),
            timeout=4.0,
        )
        writer.close()
        await writer.wait_closed()
        return True
    except (OSError, ValueError, asyncio.TimeoutError):
        return False


async def _redis_ready() -> bool:
    """Verify the configured Upstash REST endpoint responds to PING."""
    redis_url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
    redis_token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
    if not redis_url or not redis_token or not redis_url.startswith("https://"):
        return False
    try:
        async with httpx.AsyncClient(timeout=3.0, follow_redirects=False) as client:
            response = await client.post(
                redis_url,
                json=["PING"],
                headers={"Authorization": f"Bearer {redis_token}"},
            )
        response.raise_for_status()
        payload = response.json()
        return isinstance(payload, dict) and payload.get("result") == "PONG"
    except (httpx.HTTPError, ValueError, TypeError):
        return False


@app.get("/health/ready")
async def readiness():
    """Public, low-information readiness probe for production monitoring."""
    database_ok, redis_ok = await asyncio.gather(
        _database_tcp_ready(),
        _redis_ready(),
    )
    try:
        providers_ok = bool(configured_providers()[:5])
    except Exception:
        providers_ok = False

    checks = {
        "database_tcp": database_ok,
        "redis": redis_ok,
        "providers_configured": providers_ok,
    }
    ready = all(checks.values())
    payload = {
        "status": "ready" if ready else "not_ready",
        "service": "ai-council-api",
        "checks": checks,
    }
    if not ready:
        raise HTTPException(status_code=503, detail=payload)
    return payload


@app.get("/health")
async def health():
    return {"status": "ok", "service": "ai-council-api"}

@app.get("/api/v1/capabilities")
async def capabilities(_: None = Depends(require_gateway)):
    providers = configured_providers()[:5]
    return {
        "modes": COUNCIL_MODES,
        "providers": [{"id": p["id"], "name": p["name"], "model": p["model"]} for p in providers],
        "live_models_configured": len(providers) > 0,
    }

@app.get("/api/v1/tools")
async def tools_manifest(_: None = Depends(require_gateway)):
    return {"tools": list_tools(), "execution_enabled": False}

@app.post("/mcp")
async def mcp_endpoint(request: Request, _: None = Depends(require_gateway)):
    await enforce_shared_rate_limit(request, scope="mcp", per_minute=30, per_hour=200)
    origin = request.headers.get("origin")
    if origin and origin not in origins:
        raise HTTPException(status_code=403, detail="MCP origin is not allowed.")

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="MCP requests must use application/json.")

    accepted = {
        value.split(";", 1)[0].strip().lower()
        for value in request.headers.get("accept", "").split(",")
    }
    if not {"application/json", "text/event-stream"}.issubset(accepted):
        raise HTTPException(
            status_code=406,
            detail="MCP clients must accept application/json and text/event-stream.",
        )

    try:
        payload = await request.json()
    except (json.JSONDecodeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid JSON request body.")

    response, status_code = await asyncio.to_thread(
        handle_mcp_request,
        payload,
        protocol_header=request.headers.get("mcp-protocol-version", ""),
        method_header=request.headers.get("mcp-method", ""),
        name_header=request.headers.get("mcp-name", ""),
        providers=configured_providers()[:5],
        integration_manifest=list_tools(),
    )
    return JSONResponse(response, status_code=status_code)

def approval_data_api_url() -> str:
    url = os.getenv("NEON_DATA_API_URL", "").strip().rstrip("/")
    if not url.startswith("https://"):
        raise HTTPException(status_code=503, detail="Neon approval storage is not configured.")
    return url


@app.post("/api/v1/approvals")
async def create_approval(request: ApprovalCreateRequest, http_request: Request, _: None = Depends(require_gateway), user: dict = Depends(require_user)):
    await enforce_shared_rate_limit(http_request, scope="approval-create", per_minute=10, per_hour=50, identity=user["sub"])
    try:
        return await approval_store.create(
            data_api_url=approval_data_api_url(),
            authorization=http_request.headers.get("authorization", ""),
            user_id=user["sub"],
            action=request.action, tool_id=request.tool_id, target=request.target,
            parameters=request.parameters, estimated_cost="not calculated by server",
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ApprovalStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/approvals/{approval_id}/verify")
async def get_approval(approval_id: UUID, request: ApprovalTokenRequest, http_request: Request, _: None = Depends(require_gateway), user: dict = Depends(require_user)):
    await enforce_shared_rate_limit(http_request, scope="approval-read", per_minute=20, per_hour=100, identity=user["sub"])
    try:
        return await approval_store.get(
            data_api_url=approval_data_api_url(),
            authorization=http_request.headers.get("authorization", ""),
            approval_id=str(approval_id), token=request.approval_token, user_id=user["sub"],
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=404, detail="Approval not found or invalid approval token.") from exc
    except ApprovalStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/approvals/{approval_id}/decision")
async def decide_approval(approval_id: UUID, request: ApprovalDecisionRequest, http_request: Request, _: None = Depends(require_gateway), user: dict = Depends(require_user)):
    await enforce_shared_rate_limit(http_request, scope="approval-decision", per_minute=10, per_hour=40, identity=user["sub"])
    try:
        return await approval_store.decide(
            data_api_url=approval_data_api_url(),
            authorization=http_request.headers.get("authorization", ""),
            approval_id=str(approval_id), token=request.approval_token,
            decision=request.decision, user_id=user["sub"],
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=409, detail="Approval not found, expired, or already decided.") from exc
    except ApprovalStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

@app.post("/api/v1/council")
async def council(request: CouncilRequest, http_request: Request, _: None = Depends(require_gateway), user: dict = Depends(require_user)):
    await enforce_shared_rate_limit(http_request, scope="council", per_minute=6, per_hour=30, identity=user["sub"])
    if request.round_offset + request.rounds > 5:
        raise HTTPException(status_code=422, detail="The Council supports a maximum of five rounds per session.")
    safe_context = []
    if request.session_id:
        # Fetch transcript with the caller's signed JWT. Neon RLS enforces
        # ownership. The browser may choose a history boundary, never its content.
        try:
            stored_session = await session_store.get(
                data_api_url=session_data_api_url(),
                authorization=http_request.headers.get("authorization", ""),
                session_id=str(request.session_id),
            )
        except SessionNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Council session not found.") from exc
        except SessionStorageError as exc:
            raise HTTPException(status_code=503, detail="Unable to load trusted conversation context.") from exc
        transcript = stored_session.get("transcript", [])
        if isinstance(transcript, list):
            bounded = transcript[:request.context_event_count]
            for item in bounded[-32:]:
                if not isinstance(item, dict):
                    continue
                role, content = item.get("role"), item.get("content", "")
                event_type = item.get("type")
                if event_type and event_type not in {"user_prompt", "message", "round_summary", "synthesis"}:
                    continue
                if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                    safe_context.append({"role": role, "content": content[:6000]})
    else:
        for item in request.prior_context:
            role = item.get("role")
            content = item.get("content", "")
            if role == "user" and isinstance(content, str) and content.strip():
                safe_context.append({"role": "user", "content": content[:6000]})
    providers = configured_providers()[:5]
    allowed_roles = {"Generalist", "Skeptic", "Strategist", "Scriptwriter", "Code Auditor", "Risk Manager", "Researcher", "Moderator"}
    allowed_vendors = {
        "groq": ("https://api.groq.com/openai/v1", "GPT OSS 20B via Groq"),
        "google": ("https://generativelanguage.googleapis.com/v1beta/openai", "Gemini Flash via Google AI Studio"),
        "openrouter": ("https://openrouter.ai/api/v1", "OpenRouter Free"),
        "cloudflare": (None, "Llama via Cloudflare Workers AI"),
    }
    for index, item in enumerate(request.user_providers):
        vendor = item.vendor
        base_url, default_name = allowed_vendors[vendor]
        if vendor == "cloudflare":
            account_id = item.account_id or ""
            base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
        provider_id = item.id or f"byok-{vendor}-{index}"
        providers.append({
            "id": provider_id,
            "name": default_name,
            "base_url": base_url,
            "api_key": item.api_key,
            "model": item.model or BYOK_DEFAULT_MODELS[vendor],
            "fallback_models": [],
        })
    if request.active_provider_ids is not None:
        active = set(request.active_provider_ids)
        providers = [p for p in providers if p["id"] in active]
    providers = providers[:5]
    for provider in providers:
        requested_pin = request.pinned_models.get(provider["id"], "").strip()
        allowed_routes = {provider.get("model", ""), *provider.get("fallback_models", [])}
        if requested_pin and requested_pin in allowed_routes:
            provider["served_model"] = requested_pin
            provider["used_fallback"] = requested_pin != provider.get("model")
    for provider in providers:
        role = request.provider_roles.get(provider["id"], "Generalist")
        if role not in allowed_roles:
            role = "Generalist"
        provider["role"] = role
    if not providers:
        raise HTTPException(status_code=503, detail="No providers configured. Add COUNCIL_PROVIDERS and the referenced API keys.")
    search_results = []
    if should_search_web(request.prompt, request.manual_search):
        try:
            search_results = await search_web(build_search_query(request.prompt), limit=5)
        except (httpx.HTTPError, ValueError):
            raise HTTPException(status_code=502, detail="Web search is temporarily unavailable. Try again shortly.")
        if not search_results:
            raise HTTPException(status_code=502, detail="Web search returned no usable results. Try a more specific query or retry shortly.")

    async def events():
        async for event in run_council(
            prompt=request.prompt,
            mode=request.mode,
            rounds=request.rounds,
            max_tokens=request.max_tokens_per_model,
            providers=providers,
            prior_context=safe_context,
            round_offset=request.round_offset,
            auto_summary=request.auto_summary,
            web_sources=search_results,
        ):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    return StreamingResponse(events(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache, no-transform",
        "X-Accel-Buffering": "no",
        "Connection": "keep-alive",
    })
