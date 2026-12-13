# Security hardening status

This repository currently has no checkout/payment, coupon, user-upload, or application-managed signup/OTP implementation. Those checks are not applicable to the current codebase; they must be implemented securely before those features are introduced.

## Enforced in code

- Gateway-protected routes fail closed when `COUNCIL_GATEWAY_SECRET` is missing. The API and web services use the same server-side secret; it must never be exposed through `NEXT_PUBLIC_*`.
- Approval create/read/decision endpoints require a Neon-verified user JWT. Approval records are persisted in Neon `public.action_approvals`, protected by owner RLS, and use a one-way SHA-256 hash of a random capability token. The decision RPC checks owner, token hash, pending state, and expiry atomically.
- Council session CRUD requires a Neon-verified user JWT and is scoped by `council_sessions` owner RLS. The database trigger assigns ownership on insert and preserves it on update; clients cannot choose or transfer `user_id`. Session messages accept only user/assistant roles, and transcripts are bounded to 256 KB.
- The database trigger overwrites caller-supplied ownership and status, sets creation/expiry timestamps, and clears decision/execution/result fields on insert.
- Client-provided approval cost estimates are ignored; records say `not calculated by server` until an authoritative server-side cost calculation exists.
- Client-supplied assistant turns are discarded from prior context. Only user-authored context is accepted. Trusted assistant history must come from server-side persistence before it can be restored.
- Council and MCP endpoints are throttled by network address. Approval create/read/decision and session routes enforce both network-address and verified-Neon-account buckets; account identifiers are SHA-256 hashed before being used as limiter keys. When both Upstash REST variables are configured, all protected scopes use atomic Redis sliding windows. If configured Redis fails, requests fail closed with HTTP 503; quota exhaustion returns HTTP 429 and `Retry-After`. Local process memory is used only when both Redis variables are absent.
- Tool adapters remain disabled. An approval records intent only; it does not execute an external action.
- CORS is configured with an explicit origin allowlist and restricted methods/headers. API authentication validates bearer sessions through the Neon Data API; it does not trust unsigned JWT claims.

## Production verification (2026-12-13)

- Render API and web services are both configured in Frankfurt. The API is connected to Upstash Redis primary region `eu-central-1`; the API service has both Redis environment variable names configured.
- A seven-request production smoke test through the web proxy reached the Council limiter: requests 1–6 passed the limiter and then returned the expected `503 No providers configured`; request 7 returned `429 Request rate limit reached`. Redis then contained the expected minute/hour sliding-window keys. No model-provider request was made by this test.
- A two-client Redis Lua test used the same one-request quota key. The first independent client was admitted and the second was rejected with the same shared key state. This confirms shared Redis storage/atomic behavior, but it is not a live two-Render-instance test.
- Render currently reports one API instance on the free plan. A true production cross-instance test requires a second concurrently running API instance; that remains unverified.
- The API regression suite passed on the latest audit branch: `128 passed` (one upstream Starlette/httpx TestClient deprecation warning).
- Production path checks returned 404 for `/.git/config`, `/.env`, `/api/.env`, and `/api/app/main.py`.
- A tracked-file pattern scan found no obvious provider-token, GitHub-token, private-key, Upstash-token, or gateway-secret assignment. The repository's GitHub Actions workflow also runs Gitleaks over full reachable Git history and CodeQL. The full history scan result should be checked in the latest GitHub Actions run; a local pattern scan is not a substitute.
- Production `/docs` and `/openapi.json` now return `404`; FastAPI interactive docs, ReDoc, and the OpenAPI schema are disabled in the application.
- Thirty production `/health` requests measured approximately 114 ms minimum, 126.5 ms median, 211.1 ms p95, and 300.2 ms maximum from the audit runner. These are end-to-end public health-check timings, not isolated Redis latency. Render's HTTP latency metrics returned no series in this query.

## Remaining deployment and product work

1. Keep at least one model provider and its corresponding `COUNCIL_PROVIDERS` entry configured on the API service. The 2026-12-13 production capabilities check reports Groq GPT OSS 20B and Gemini 3.1 Flash Lite configured. This confirms configuration visibility, not a live billable completion.
2. Upgrade or otherwise provision a second API instance before claiming production multi-instance behavior; then repeat the shared quota test through two live instances. Do not assume the one-instance test proves multi-instance deployment.
3. Re-check the disabled API docs endpoints after any FastAPI configuration change.
4. Neon Managed Auth owns login and OTP. Configure provider-side per-account/IP limits and lockout protections in Neon Auth; this repository does not implement login or OTP endpoints.
5. Verify GitHub Actions Gitleaks and CodeQL results on every release commit. Repository inspection cannot prove host routing or historical secret safety. The latest merged CodeQL run reported zero new alerts in changed code.
6. No payment webhooks, coupons, upload endpoint, or application role assignment exist yet. When added: verify provider signatures against the raw body, enforce replay/idempotency, calculate prices server-side, atomically redeem coupons, assign roles server-side, and validate uploaded bytes/size/type/storage ownership.
7. Keep SQL parameterized and React-escaped. No unsafe SQL construction or raw HTML sink was identified in the audited paths.

## Important boundary

This hardening does not make the application ready for real-world autonomous writes. Approval persistence is durable, but adapters remain disabled by design. Before enabling any privileged write adapter, add an execution worker that re-checks the persisted approval immediately before execution, binds the exact request hash, enforces idempotency at the destination, and records immutable audit outcomes. Never let model output directly authorize an action.
