# Production acceptance work

This document separates verified automation from steps that require a human mailbox, physical device, or repository/Neon credential.

## Authentication mailbox

- Neon Auth is configured to require verified email addresses and use one-time verification codes.
- A verification message was observed in the connected Gmail inbox for the demo tester address `destinygrowrich+demo@gmail.com`.
- The email was sent by Neon's shared sender `auth@mail.myneon.app`.
- This proves delivery to the mailbox. It does not by itself prove that the OTP verification, sign-in, sign-out, or password-reset flow completes successfully.
- Complete the OTP and password-reset flows from the browser using the demo account. Do not mark the acceptance test passed until sign-in, refresh persistence, sign-out, and reset are all exercised.

## Two-account and multi-device isolation

Automated API tests cover owner-scoped create, read, update and delete behavior, and now include transcript search isolation. The database RLS policy remains the final enforcement layer.

A real browser acceptance test still needs two verified accounts and their credentials, used in two separate browser contexts/devices. Verify:
1. Account A cannot list, search, read, update or delete Account B's sessions.
2. Account B cannot list, search, read, update or delete Account A's sessions.
3. Two devices editing the same owned session produce a version conflict rather than silently overwriting one another.
4. Sign-out on one browser does not leave a usable authenticated session in that browser.

Do not put passwords or OTPs in source code or commit them as Actions variables.

## Mobile browser coverage

The repository includes a Chromium responsive smoke test at 360, 393, 430, 768 and 1440 CSS pixels. It checks the authentication page, key controls, browser errors and horizontal overflow. CI is not a physical Android device.

A physical Android pass still requires opening the production site in Chrome on a real phone and checking the keyboard, OTP autofill, drawer layering, scroll restoration, safe-area insets, orientation changes and long conversation scrolling.

## Database backups

Neon snapshot scheduling is not enabled for the current project plan, and a new manual snapshot was blocked by the current snapshot limit. The existing pre-authentication snapshot is retained.

An encrypted daily backup workflow is ready in GitHub Actions. It requires the `NEON_DATABASE_URL` Actions secret and `BACKUP_AGE_RECIPIENT` Actions variable. It deliberately stores only age-encrypted artifacts. Until both settings are added and one manual workflow run produces an artifact, automated backups are not active.

## Monitoring

A 15-minute GitHub Actions availability monitor probes the production API health endpoint and web authentication page. On failure it opens one deduplicated GitHub issue mentioning the repository owner; on recovery it closes that issue. GitHub notification delivery depends on the owner's GitHub notification settings. This is lightweight availability monitoring, not full APM or guaranteed SMS paging.

## Conversation search

A new owner-scoped PostgreSQL function searches session titles and every transcript event's content. It is SECURITY INVOKER, uses the authenticated user's existing RLS policy, bounds queries to 120 characters and returns at most 50 results. The web sidebar calls the server search endpoint instead of filtering only the current in-memory list.

Migration: `api/migrations/0005_full_text_session_search.sql`.

## Tool execution

Write-capable adapters remain disabled. The MCP server exposes only the existing read-only provider and integration catalog tools. The approval service records approval intent but does not execute external actions. Do not enable a write tool until its connected-account credential flow, exact permission check, user approval, idempotency, audit record, timeout, rollback/compensation and end-to-end tests are implemented.

## Acceptance rule

Never call a feature production-accepted based only on mocked unit tests. Mark the relevant checklist item complete only after the actual external system or physical device has been exercised.
