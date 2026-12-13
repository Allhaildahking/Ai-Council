# AI Council Production Security & Engineering Audit

**Audit date:** 2026-12-13
**Baseline:** `efc589764d5c5282c948d1417673685d4c9b8081` (`main`, PR #46 merge)
**Audit branch:** `audit/full-production-hardening`
**Scope:** FastAPI routes and middleware, provider configuration and retries, council orchestration and prompt construction, web search parsing, Neon auth/session/approval storage, MCP transport, Next.js proxy/UI, CI workflows, dependencies, and live Render deployment checks.

## Executive summary

The merged application has a solid baseline: gateway authentication fails closed, user identity is verified by Neon rather than decoded from unsigned JWT claims, durable session and approval records use owner-scoped RLS, shared Upstash limits are atomic, request validation errors avoid echoing user input, tool adapters remain disabled, API docs are disabled, and the web proxy bounds Council request bodies.

This pass added two targeted hardening changes: search requests no longer follow external redirects, and web search evidence is now bounded and JSON-serialized with markup characters escaped before it is added to model context. Regression tests cover both behaviors and source-text prompt-injection attempts.

## Changes made in this audit branch

### 1. Web search redirect boundary — fixed

The server-side Bing search client previously followed redirects. Search itself only needs the response from the known Bing endpoint; following arbitrary redirect destinations was unnecessary. Redirect following is now disabled. Parsed result URLs still pass through the existing strict HTTP(S), credential, host, and provider-redirect validation before they can be displayed.

### 2. Search-result prompt injection boundary — strengthened

Search result titles and snippets are external, attacker-controlled content. They were previously appended as free-form lines to the system message. They are now serialized as bounded JSON records, with `<`, `>`, and `&` escaped, and introduced as explicitly untrusted evidence. Source count and field lengths are capped again at the model-context boundary.

### 3. Regression coverage — added

- A malicious title cannot close the source-data wrapper with literal markup.
- HTML/script-like snippet content is escaped.
- Only six sources are passed to model context, with title/snippet limits.
- Search HTTP client is configured not to follow external redirects.

## Verification performed

- API test suite: **128 passed**. One upstream Starlette/httpx TestClient deprecation warning remains; it is not a failing test.
- Next.js production build: **passed**.
- `npm audit`: **0 vulnerabilities** (full dependency tree).
- Production API `/health`: HTTP 200.
- Production web homepage: HTTP 200.
- Production web capabilities proxy: HTTP 200; it currently reports **Groq GPT OSS 20B** and **Gemini 3.1 Flash Lite** configured. This checks provider configuration, not a paid/live model completion.
- Production API `/docs` and `/openapi.json`: HTTP 404 as intended.
- Both Render services report deployment status `live` on merge commit `efc589764d5c5282c948d1417673685d4c9b8081`.
- Full Git-history Gitleaks and CodeQL workflows exist; PR #46's CodeQL check reported no new alerts in changed code.

## Findings still open

### MEDIUM — branch protection is disabled

GitHub reports `main` as unprotected. Required checks, review requirements, and force-push restrictions are therefore not enforced. The available GitHub connection in this session can read repository metadata but does not have the administration write capability required to configure branch protection. A repository administrator must enable a ruleset or branch protection in GitHub Settings. Recommended baseline: require PRs, require API tests, web build, CodeQL, and secret scan; block force pushes and deletion.

### MEDIUM — chat history is still browser-local in the UI

The API has authenticated durable session endpoints, but the current chat UI still loads and saves its primary session list in browser `localStorage`. The frontend does not yet have a complete sign-in/session lifecycle wired to those endpoints. This remains a cross-device sync and recoverability gap. It was not patched by bypassing auth or weakening ownership checks.

### MEDIUM — public Council quota is network-scoped

The public chat endpoint is gateway-protected behind the web proxy and rate-limited by network address. It is not yet account-scoped because the chat UX is not authenticated. Rotating networks can evade this quota; edge-level abuse controls or authenticated account quotas should precede broad public growth.

### LOW — live model completion not exercised

The production capabilities endpoint confirms provider configuration. This audit deliberately did not send a live model prompt, because that would consume provider quota/credits. Provider response quality, live latency, provider quota pressure, and streaming cancellation therefore remain unverified in production.

### LOW — mobile visual regression still needs a physical device

The web production build passes, but drawer layering, Android keyboard behavior, safe-area spacing, and long-stream scrolling need a real mobile browser pass.

## Explicitly not enabled

No autonomous integration execution, GitHub writes, YouTube publishing, deployment writes, or trading actions were enabled. Approval persistence records human intent only; a real execution worker must re-check approval, ownership, expiry, exact request hash, and idempotency immediately before any external write.

## Next steps

1. Enable GitHub `main` branch protection / ruleset.
2. Implement the frontend sign-in and connect the existing durable session API without weakening Neon RLS.
3. Add authenticated account quotas or edge abuse controls before increasing public exposure.
4. Perform a real Android browser interaction pass.
5. Keep provider live-call verification separate and explicitly budgeted.
