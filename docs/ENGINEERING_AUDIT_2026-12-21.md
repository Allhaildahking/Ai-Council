# AI Council Engineering Audit

**Audit date:** 2026-12-21
**Reviewed baseline:** `8e240475cfd7f129258908ee9a84c0773dff49b3` (`main`)
**Audit branch:** `audit/least-privilege-and-ci`
**Scope:** FastAPI authentication and authorization, provider routing, orchestration, shared rate limiting, session persistence, SQL migrations, Next.js proxies and auth UI, dependency security, CI workflows, backup/restore workflow, and available production health probes.

## Changes in this audit

### CI token permissions and reproducibility — hardened

- Added explicit `contents: read` permissions to the standalone API-test and web-build workflows. These workflows only need to check out source; they do not need a write-capable `GITHUB_TOKEN`.
- Changed the standalone web-build workflow from `npm install` to `npm ci`, ensuring the CI build uses the committed lockfile rather than resolving a potentially different dependency tree.

## Code controls reviewed

- Gateway authentication fails closed when the secret is missing and compares UTF-8 bytes safely, including non-ASCII invalid headers.
- Neon identity is verified through the Neon Data API; the API does not trust decoded, unsigned JWT claims.
- Session and approval endpoints require a verified identity and rely on Neon RLS for ownership enforcement.
- Session updates use optimistic version checks; transcript content is bounded before storage and before model context construction.
- Shared Upstash rate limiting uses an atomic Redis script, applies separate endpoint scopes, and includes verified-account buckets where identity is required.
- The web proxy validates JSON, caps request bodies, forwards only the signed-in bearer token and gateway credential, and disables cache for private session responses.
- BYOK provider configuration is typed and restricted to an allowlist; provider keys are request-scoped and are not persisted to local storage.
- Search results are treated as untrusted data, bounded, serialized, and escaped before model-context insertion; search redirect following is disabled.
- Tool execution remains disabled. Approval records do not independently authorize or execute external writes.
- SQL migrations enable owner-scoped RLS on account data; session search uses `SECURITY INVOKER` so the caller's RLS policy remains in force.
- The encrypted backup workflow checks for its required Actions settings, encrypts dumps with age, verifies the checksum, decrypts and restores into an isolated PostgreSQL instance, checks expected application tables/RLS, and uploads only the encrypted artifact.

## Verification performed in the audit environment

- API test suite: **149 passed** (Python 3.11; one upstream Starlette/httpx deprecation warning).
- Next.js production build: **passed**.
- TypeScript `tsc --noEmit`: **passed**.
- Full `npm audit`: **0 vulnerabilities**.
- Responsive Playwright smoke: **not completed** in this container because Chromium could not start; the container lacks the system library `libglib-2.0.so.0`. The committed GitHub workflow installs Chromium with its OS dependencies and remains the authoritative browser run.
- Python dependency audit: **not completed** locally because the restricted container cannot create the isolated environment used by `pip-audit`; the API workflow runs `pip-audit` in GitHub Actions.

## Production checks and open items

- The API liveness endpoint and web auth route returned HTTP 200 in the prior production probe.
- The API readiness endpoint returned HTTP 503 because the database TCP readiness check failed. This is an infrastructure/configuration issue to resolve against the live Neon connection; it must not be hidden by weakening readiness checks.
- Live Groq/Gemini completions, sign-up/verification/password-reset end-to-end, two-account/device isolation, and physical Android interaction were not exercised by this code-only audit.
- The daily encrypted backup workflow is present, but a successful run and uploaded restore-tested artifact are not verified until the repository Actions secrets/variable are configured and the workflow completes.
- `main` branch protection remains a repository-administration setting and was not changed here.

## Acceptance boundary

Passing unit tests and a production build do not prove that external services, email delivery, provider quotas, backups, or physical devices work. Keep each production acceptance item open until its real dependency has been exercised. No production database, provider configuration, or user account was modified during this audit.
