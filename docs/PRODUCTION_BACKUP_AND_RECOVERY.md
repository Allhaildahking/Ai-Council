# AI Council database backup and recovery

## Current production state

- Neon project: `AI Council`
- Production branch: `main` (`br-restless-moon-bjog13t5`)
- PostgreSQL: 17
- Point-in-time history retention: 6 hours (21,600 seconds)
- Snapshot schedule: none configured
- Manual pre-authentication snapshot: `pre-auth-hardening-2026-12-13`
- Snapshot ID: `snap-aged-block-bjaox75n`

The snapshot was created before the account-authentication rollout. No production table schema was changed as part of this phase.

## Backup policy

The manual snapshot is a rollback point, not a complete ongoing backup policy. A scheduled snapshot cadence still needs an explicit retention and cost decision. Do not silently enable a paid or storage-consuming schedule.

For every production database migration:
1. Create a named manual snapshot before applying the migration.
2. Apply the migration through a reviewed change.
3. Verify table constraints, indexes, RLS, and application behavior.
4. Keep the snapshot until the release is accepted.
5. Remove old snapshots only after confirming the retention policy and recovery needs.

## Recovery procedure

1. Identify the last known-good snapshot in Neon.
2. Restore it to a **new branch** with `finalize=false`.
3. Inspect the restored branch: tables, row counts, auth schema, policies, and application smoke tests.
4. Compare the restored branch with the current production branch and determine the data-loss window.
5. Obtain explicit operator approval before any branch replacement.
6. Only after approval, finalize the restore against the intended target branch.
7. Verify both Render services and run production acceptance tests.

Never finalize a restore automatically. Restoring to a new branch is the safe inspection step; replacing production is a separate, approval-gated action.

## Ownership and access controls

All five public application tables currently have RLS enabled. Owner policies use `auth.user_id()` for session, approval, GitHub connection, OAuth state, and integration audit data. `council_sessions.user_id` and `action_approvals.user_id` reference `neon_auth.user(id)` with `ON DELETE CASCADE`.

Do not bypass RLS or use the database owner credential in browser code to implement user data access.
