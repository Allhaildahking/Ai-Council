# AI Council

AI Council is a multi-model collaboration room. Real models take turns, receive the shared transcript, and can challenge or build on earlier contributions. Provider failures are isolated; the app never fabricates a participant or reply.

## Stage One prototype

See [Stage One acceptance and boundaries](STAGE_ONE.md) for the shipped checklist and remaining limits.

- Next.js + TypeScript web client and FastAPI backend.
- OpenAI-compatible provider adapters, configured server-side.
- Up to five real model providers in one council.
- Independent first-round responses, followed by shared-transcript discussion across up to five rounds.
- Debate, open council, research, expert, decision, autonomous and trading-council prompt modes.
- Server-sent event streaming and a user interrupt control.
- Private server-to-server gateway authentication for provider-backed endpoints.
- Shared IP request throttling for Council and MCP routes; approval and session routes also enforce verified-Neon-account quotas. Production uses atomic Upstash Redis sliding windows, shared across API workers/instances. Local development uses a bounded process-local fallback only when Redis variables are absent.
- Per-model output-token limits, round limits and bounded provider retry behaviour.
- Provider failures are isolated; successful replies remain visible when another provider fails.
- Owner-scoped Neon session history with device-local cache (up to 30 visible sessions), optimistic concurrency and transcript metadata preservation.
- Durable owner-scoped session CRUD API backed by Neon, with transcript size limits and verified-account rate limiting; browser sign-in and cloud-history sync are not wired yet.
- Responsive dark workspace with participant, session-summary and session-control panels.
- Typed tool capability catalog, durable per-user approval/audit schema, and RLS ownership policies; no consequential external tool execution yet.
- Stateless MCP Streamable HTTP endpoint at `/mcp` (protocol `2026-07-28`) with read-only provider and integration-catalog tools. See [MCP transport and safety boundary](docs/STATELESS_MCP_TRANSPORT.md).
- API tests and a separate frontend production-build workflow.

## Development and release policy

AI Council is being built before its commercial model is decided. Subscription tiers, product pricing and free-versus-paid feature boundaries are intentionally deferred until the project is feature-complete and public-release planning begins. During development, prefer no-cost provider options where practical and never add a paid dependency or automatic paid fallback without explicit approval. Provider-level quotas and charges remain controlled by each provider.

## Important boundaries

- Signed-in workspaces sync completed Council conversations to Neon. Browser local storage remains a cache and preserves older device-only sessions; continuing and saving one imports it into the account archive. Clearing the local cache does not delete cloud sessions.
- Neon Managed Better Auth provides email/password sign-up, email verification, sign-in, password reset and logout. The workspace and account settings require a verified session. FastAPI validates caller JWTs through Neon Data API, and Postgres RLS enforces row ownership. GitHub OAuth linking remains disabled.
- Production deployment: both Render services run in Frankfurt; the API's Upstash Redis database is in `eu-central-1`. The API service has `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` configured server-side. The 2026-12-12 production smoke test sent seven requests through the web proxy: six reached the application rate-limit check and the seventh was rejected with HTTP 429; two Redis sliding-window keys were observed. See [production rate-limit verification](docs/UPSTASH_RATE_LIMITING.md). Render currently runs one API instance on the free plan, so a multi-instance Render deployment has not yet been exercised.
- Groq GPT OSS 20B and Gemini 3.1 Flash Lite are configured in production. Automated checks validate configuration and provider error handling; live completion tests are not run in routine CI to avoid consuming provider quota.
- Rate limits are not a replacement for authentication. The process-local limiter fallback is not shared across workers and must not be used as production multi-instance protection.
- Provider spend and exact token usage are not consistently exposed by every configured endpoint. The interface does not invent cost figures.
- The moderator panel reports actual response and provider-failure counts. It does not claim consensus or fabricate a moderator model.
- The autonomous mode is currently a bounded single council run, not an unrestricted agent loop.
- Live model availability, provider access terms, quotas and rate limits depend on the external providers and can change.

## Run locally

See [Connect AI models](PROVIDER_SETUP.md) for provider configuration.

API:

```bash
cd api
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Web client, in another terminal:

```bash
cd web
npm ci
npm run dev
```

Open `http://localhost:3000`.

## Tests

```bash
cd api
pytest -q
```

GitHub Actions runs the API test suite and the frontend production build on pushes and pull requests to `main`.

## Deployment

The hosted web client proxies API requests through its own server routes. Configure `API_URL` and `COUNCIL_GATEWAY_SECRET` on the web service; configure the same `COUNCIL_GATEWAY_SECRET`, `REQUIRE_GATEWAY_SECRET=true`, provider credentials, `COUNCIL_PROVIDERS`, and the Upstash REST credentials on the API service. Keep the gateway and Redis secrets server-side only. Never put provider secrets in browser-exposed `NEXT_PUBLIC_*` variables.

## Neon identity and persistence foundation

AI Council uses a Neon project separate from other applications. Managed Better Auth owns identities in the `neon_auth` schema. Application records live in `public` and reference Neon user UUIDs. GitHub tokens are designed to be stored only as authenticated ciphertext, with key versioning and per-user ownership. OAuth state records expire and are single-use. Approval records have durable status, expiry, idempotency keys and audit history.

The Neon Data API exposes only the `public` schema. Row-level security policies scope each application table to `auth.user_id()`. Backend auth endpoints pass Neon session JWTs to the Data API, which verifies signatures and evaluates the authenticated user ID inside Postgres. The browser sign-in, email verification and account lifecycle flows are enabled. GitHub OAuth callback and account linking remain unavailable. Tool execution remains disabled until each tool has a server-side permission policy and end-to-end safety tests.


## Account data lifecycle

The account page at `/account` supports JSON export of owner-scoped sessions, approval records, GitHub connection metadata and integration audit records. Encrypted provider credentials and OAuth verifier state are excluded. Account deletion uses Neon Managed Auth's current-user deletion method; owner-linked application rows cascade through foreign keys. See [account security and data lifecycle](docs/ACCOUNT_SECURITY_AND_DATA_LIFECYCLE.md) and [backup and recovery](docs/PRODUCTION_BACKUP_AND_RECOVERY.md).

## Durable session history

Cloud session CRUD is owner-scoped and protected by Neon RLS. Session updates use optimistic version checks; a conflicting update returns HTTP 409 instead of silently overwriting another device's changes. See [durable conversation history](docs/DURABLE_CONVERSATION_HISTORY.md).


## Provider usage and failover

Token usage is recorded when the provider supplies OpenAI-compatible usage fields. The chat shows per-response token counts and a conversation total; providers that omit usage data are not assigned estimated counts. Configured seat-local fallback models remain opt-in. See [provider usage and failover](docs/PROVIDER_USAGE_AND_FAILOVER.md).
