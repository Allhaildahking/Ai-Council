# AI Council Engineering Audit

**Audit date:** 2026-12-12  
**Reviewed baseline:** `main` at `c3ef6ba5dc694a1bd39ef7425739fba5764c601a`  
**Scope:** FastAPI API, provider routing, orchestration, Neon authentication/session storage, tool gateway, Next.js API proxy, chat UI, tests, and CI configuration.

## Executive summary

The project already has a meaningful security foundation: server-side gateway authentication, verified Neon identity for account-owned resources, owner-scoped database access, atomic Upstash rate limiting, bounded request bodies, restricted CORS, disabled tool execution, and regression tests.

This pass found and addressed one concrete API hardening gap in BYOK provider input validation. The API previously accepted loosely typed provider dictionaries, silently ignored unknown vendors, and allowed the client to select any model name at a supported vendor endpoint. The provider endpoint itself was fixed per vendor, so this was not an arbitrary-URL/SSRF path, but it allowed unapproved model routing and made request validation weaker than necessary.

## Finding fixed in this pass

### MEDIUM — BYOK provider configuration was too permissive

**Before**
- BYOK provider entries were unstructured dictionaries.
- Unknown vendor names were silently skipped rather than rejected.
- The client could select any model string for a supported provider endpoint.
- Extra fields were ignored, making unsupported routing fields easy to pass accidentally.
- Provider IDs could collide, creating ambiguous participant state.

**Changes**
- Added a typed BYOK request model with a strict vendor allowlist.
- Rejects unknown fields, including client-supplied `base_url` values.
- Restricts each vendor to the model currently exposed by the UI.
- Validates Cloudflare account IDs and provider/vendor ID consistency.
- Rejects duplicate provider IDs, including collisions with generated IDs.
- Normalizes API keys and model names before use.
- Added regression tests for unapproved models, unknown vendors, custom routing fields, mismatched IDs, duplicate IDs, and ensuring BYOK secrets are not included in streamed output or rejected-request validation errors.

BYOK keys remain request-scoped in the application code; they are not added to durable session records.

## Existing controls confirmed by code review

- API gateway routes fail closed when the gateway secret is absent or invalid.
- Neon JWTs are verified through the Neon Data API; unsigned client claims are not trusted.
- Session and approval records use account-scoped database authorization.
- Client-supplied assistant history is discarded before orchestration.
- Shared Upstash rate limiting uses an atomic Redis script and fails closed if configured Redis is unavailable.
- The Next.js proxy enforces JSON content type and a 256 KB request-body limit.
- API validation errors omit rejected input values and exception context, preventing accidental reflection of BYOK keys or user-submitted content.
- Provider endpoints are selected server-side; client BYOK entries cannot supply arbitrary provider URLs.
- Tool adapters remain disabled. Approval records do not themselves execute actions.
- API docs and OpenAPI are disabled in the FastAPI application configuration and covered by a regression test.

## Remaining risks and product gaps

### MEDIUM — Council usage is network-limited, not account-limited

The public Council route currently uses shared IP/network buckets because the chat route does not require a signed-in user. This is effective against ordinary bursts, but users with rotating networks can evade per-IP limits. If Council becomes a public multi-user product, add authenticated account buckets or an edge-level abuse control before expanding usage.

### MEDIUM — Local chat history is device-bound

The current web UI persists its visible session history in browser local storage. The API has authenticated durable session endpoints, but the chat UI does not yet use them as its primary history store. This means history is not automatically synchronized across devices or browsers. Treat this as a product capability gap, not a confirmed data-loss bug.

### LOW — Provider latency and stream resilience need production measurement

Provider calls are sequential by design so later members see earlier replies. That preserves the group-chat behavior, but a slow or rate-limited provider delays the next participant. The current provider retry policy is bounded; production latency should be measured per provider before changing retry or timeout behavior.

### LOW — Visual verification remains device-dependent

Automated web build checks do not replace interaction testing on real mobile browsers. Drawer layering, keyboard behavior, safe-area spacing, and long-response scrolling should still be exercised on an Android device.

## Repository governance status

- The full-history Gitleaks scan passed on this change.
- CodeQL static analysis passed on this change.
- API regression tests, dependency audit, and web production build passed on this change.
- GitHub repository rulesets currently return an empty list. The connected GitHub integration cannot read the classic `main` branch-protection endpoint (HTTP 403), and no branch-protection write capability is available in this session. Therefore required reviews, required status checks, and force-push restrictions are **not verified or enabled by this audit**. A repository administrator must configure them in GitHub Settings → Branches (or add a repository ruleset).

## Verification boundary

This is a repository/code audit, not a penetration test or a claim that every production control has been exercised. The BYOK regression tests are included in this change and should pass in CI before merge. No real provider key was used, no billable provider request was made, and no privileged tool action was executed. Production multi-instance rate limiting, provider failover under live quota pressure, and physical-device rendering remain unverified.

## Recommended next engineering milestone

1. Connect the chat UI to the existing authenticated durable session API.
2. Add account-aware Council quotas when chat authentication is introduced.
3. Add provider-level latency/error telemetry without recording prompts, API keys, or sensitive response content.
4. Add mobile browser interaction checks for the session and Group info drawers.
5. Keep tool execution disabled until an execution worker can re-check persisted approval, idempotency, ownership, and audit outcome immediately before each external write.
