# AI Council database backup and recovery

## Current production state

- Neon project: `AI Council`
- Production branch: `main` (`br-restless-moon-bjog13t5`)
- PostgreSQL: 17
- Point-in-time history retention: 6 hours (21,600 seconds)
- Neon scheduled snapshot schedule: unavailable on the current project plan (schedule API returned that snapshot scheduling is not enabled)
- Existing manual snapshot: `pre-auth-hardening-2026-12-13`
- Snapshot ID: `snap-aged-block-bjaox75n`

A new manual snapshot attempt was rejected because the project's snapshot limit is reached. The existing pre-authentication snapshot is being retained; do not delete it merely to make room for another snapshot.

## Automated backup workflow

The repository now includes `.github/workflows/neon-encrypted-backup.yml`. It runs daily and can also be started manually. It uses `pg_dump`, encrypts the SQL dump with age, and uploads only the encrypted artifact with a 14-day retention period.

The workflow is intentionally fail-closed and does not upload plaintext database exports. It remains inactive until these repository settings are configured:

1. Actions secret `NEON_DATABASE_URL`: the Neon production connection string, with SSL enabled.
2. Actions variable `BACKUP_AGE_RECIPIENT`: an age public recipient generated from a private key kept offline.

Generate the key pair on a trusted machine with `age-keygen`. Store the private key offline and add only its public recipient (the `age1...` value) as the repository variable. Never commit or paste the private key into GitHub. Add the connection string as an Actions secret, not a variable.

Once both settings exist, run the workflow manually once and verify that the encrypted artifact is created. Thereafter the scheduled workflow runs daily. The artifact is encrypted, but its storage and retention still depend on GitHub Actions artifact availability. For longer retention, copy encrypted artifacts to a separate private object store.

## Recovery procedure

1. Download the encrypted artifact from the relevant Actions run.
2. On a trusted machine with the offline age private key, decrypt it: `age -d -i age-key.txt backup.sql.age > backup.sql`.
3. Restore into a **new Neon branch/database**, never directly over production: `psql "$RESTORE_DATABASE_URL" -v ON_ERROR_STOP=1 -f backup.sql`.
4. Inspect restored tables, row counts, auth schema, policies, and application smoke tests.
5. Compare the restored branch with production and determine the data-loss window.
6. Obtain explicit operator approval before any production branch replacement.
7. Verify both Render services and run production acceptance tests.

Never finalize a restore automatically. Restoring to a new branch is the safe inspection step; replacing production is a separate, approval-gated action.

## Migration procedure

For every production database migration:
1. Confirm a recent backup or create a named manual snapshot if Neon permits it.
2. Apply the migration through a reviewed change.
3. Verify table constraints, indexes, RLS, and application behavior.
4. Keep the snapshot until the release is accepted.
5. Remove old snapshots only after confirming the retention policy and recovery needs.

## Ownership and access controls

All five public application tables currently have RLS enabled. Owner policies use `auth.user_id()` for session, approval, GitHub connection, OAuth state, and integration audit data. `council_sessions.user_id` and `action_approvals.user_id` reference `neon_auth.user(id)` with `ON DELETE CASCADE`.

Do not bypass RLS or use the database owner credential in browser code to implement user data access.
