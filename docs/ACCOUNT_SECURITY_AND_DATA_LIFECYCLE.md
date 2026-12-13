# Account security and data lifecycle

## Authentication

The web app uses Neon Managed Better Auth through the Next.js server SDK and same-origin auth proxy.

- `/auth`: sign-up, sign-in, email verification, password reset and sign-out.
- `/`: protected Council workspace.
- `/account`: protected account settings.
- `NEON_AUTH_BASE_URL`: production Neon Auth URL.
- `NEON_AUTH_COOKIE_SECRET`: unique random server-only secret (32+ characters).

Email/password sign-up is enabled. Email OTP verification is required before sign-in. Verification mail is sent at sign-up; the application does not request another verification email on every subsequent sign-in. Password resets revoke existing sessions.

The browser retrieves the current session JWT from Neon Auth and sends it to the same-origin Council proxy. The proxy forwards the bearer token and server-side gateway key to FastAPI. The browser never receives the gateway key or the cookie-signing secret.

## Authorization and data ownership

FastAPI validates each bearer token through the Neon Data API; it does not trust unsigned client claims. Council requests are rate-limited by both network identity and verified user identity. Session and approval APIs require a verified user.

All five public application tables have RLS enabled. Owner policies use `auth.user_id()`. The user foreign keys cascade on account deletion.

Tool execution remains disabled: the current tool gateway exposes a manifest and approval records only. Do not enable execution until every tool has an explicit server-side permission policy, ownership check, argument schema, timeout and audit trail.

## Data export

The account export endpoint returns owner-scoped application data from:

- Council sessions and transcripts
- Tool approval records (excluding capability hashes, idempotency keys and request hashes)
- GitHub connection metadata (excluding encrypted access tokens and nonce material)
- Integration audit records

The export uses the caller's JWT and RLS. OAuth verifier state and encrypted credentials are not exported. The current endpoint paginates results and has a 5,000-row per-table safety cap.

## Account deletion

The account page requires the user to type `DELETE`. The server action calls Neon Managed Auth's current-user deletion method. Foreign keys remove the user's linked application rows. No user ID is accepted from the browser, and no service-role credential is used.

## Remaining production verification

- Complete a real sign-up, email verification, sign-in, password-reset and sign-out test with a mailbox-controlled test account.
- Verify export content and account deletion end-to-end before advertising these features to users.
- Set repository branch protection and required status checks in GitHub repository settings.
- Test the Android/mobile experience on a physical device.
