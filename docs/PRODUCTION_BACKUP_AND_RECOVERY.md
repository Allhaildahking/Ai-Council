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

The repository includes `.github/workflows/neon-encrypted-backup.yml`. It runs daily and can also be started manually. It uses PostgreSQL 17 `pg_dump`, encrypts the custom-format dump with age, verifies a SHA-256 checksum, decrypts it in the runner, and restores it into a disposable PostgreSQL 17 database before uploading only the encrypted artifact and checksum. Artifact retention is 30 days.

The workflow is fail-closed and does not upload plaintext database exports. It requires all three repository settings:

1. Actions secret `NEON_DATABASE_URL`: a production Neon connection string using a role with read access to every required application and authentication schema.
2. Actions variable `BACKUP_AGE_RECIPIENT`: the public age recipient (`age1...`).
3. Actions secret `BACKUP_AGE_IDENTITY`: the matching private age identity, used only in the isolated runner to verify decryption and restore. Keep an offline copy; never commit it or paste it into an issue or pull request.

The restore test excludes only Neon-managed `pg_session_jwt` extension metadata that is unavailable in stock PostgreSQL. It creates a test-only, inert `auth.user_id()` stub so Neon RLS policies can be restored; that stub always returns NULL and does not authenticate users. The test then verifies the five expected public application tables exist and all have RLS enabled. This is a logical restore test of the database dump, not a test of recreating Neon-managed services on another provider.

After all three settings are configured, run the workflow manually and verify that decryption, restore verification, and artifact upload all succeed. The scheduled workflow then runs daily. For longer retention, copy encrypted artifacts to a separate private object store.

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
