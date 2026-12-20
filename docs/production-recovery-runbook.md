# Production recovery runbook

This runbook covers the encrypted GitHub Actions backup for AI Council. It does not authorize restoring over the production Neon branch.

## Current recovery state

- Production database: Neon PostgreSQL 17, project `rapid-cell-25621898`, branch `main`.
- Existing Neon snapshot: `pre-auth-hardening-2026-12-13`.
- Restore verification: the existing snapshot was restored into `restore-verification-2026-12-20`; the branch reached `ready` and its 14 application/authentication tables and public-table RLS flags matched production.
- Neon rejected another snapshot because the project reached its snapshot limit. Automatic snapshot scheduling is not enabled for this project.
- The GitHub encrypted backup workflow is prepared but cannot run until its three repository settings are configured.

## Configure GitHub Actions backup settings

Open the repository's **Settings → Secrets and variables → Actions**.

Add these repository secrets:

1. `NEON_DATABASE_URL`: use the direct (non-pooler) PostgreSQL connection string for the production Neon database. Keep SSL enabled. Use a role that can read all application and authentication schemas required for recovery.
2. `BACKUP_AGE_IDENTITY`: the complete private age identity generated below. Never commit it or paste it into an issue or pull request.

Add this repository variable:

3. `BACKUP_AGE_RECIPIENT`: the public age recipient corresponding to the private identity.

Generate a fresh age keypair on a trusted local machine:

```sh
age-keygen -o backup-age-key.txt
age-keygen -y backup-age-key.txt
```

- Store the full contents of `backup-age-key.txt` as the `BACKUP_AGE_IDENTITY` secret.
- Store the public `age1...` output from the second command as the `BACKUP_AGE_RECIPIENT` variable.
- Keep a separate offline copy of the private key. If it is lost, encrypted artifacts cannot be decrypted.
- Do not upload the private key to the repository.

## Run and verify a backup

1. Open **Actions → Encrypted Neon database backup**.
2. Choose **Run workflow** on the approved branch.
3. Confirm the job completes all of these steps:
   - validates the three settings;
   - runs PostgreSQL 17 `pg_dump` against Neon;
   - encrypts the dump with age;
   - verifies the SHA-256 checksum;
   - decrypts the archive in the runner;
   - restores it into a separate ephemeral PostgreSQL 17 database;
   - uploads the encrypted dump and checksum as a 30-day artifact.
4. Download the artifact and keep it in an additional secure location if longer retention is required.

The workflow intentionally uses PostgreSQL 17 tooling because the production Neon server is PostgreSQL 17. It never writes to the production database during restore verification. The disposable restore database is bootstrapped with the Neon role names and an inert test-only `auth.user_id()` function returning NULL, allowing RLS policy definitions to be restored without simulating authentication. The test excludes only Neon-managed `pg_session_jwt` extension metadata, which stock PostgreSQL cannot recreate. It then asserts that all five expected public application tables are present and have RLS enabled. This verifies the logical database restore, not Neon platform service portability.

## Recovery procedure

- Never restore directly over production as a first step.
- Download the encrypted artifact and verify its checksum.
- Decrypt it with the offline private age identity.
- Restore it into a new Neon branch or isolated PostgreSQL instance first.
- Verify tables, row counts, RLS policies, functions, indexes, and application login/session behaviour.
- Only perform a production cutover after an explicit recovery decision and a separate verified rollback plan.

The current automated workflow validates a full restore into an isolated PostgreSQL 17 database. A Neon-specific cutover remains a manual, separately approved operation.

## Monitoring

The production monitor checks:

- API liveness at `/health`;
- API readiness at `/health/ready` (Neon TCP reachability, Upstash Redis PING, and configured provider presence);
- the web authentication route at `/auth`.

The database readiness check is a TCP reachability probe, not a SQL authentication or query test. The monitor does not expose credentials or raw dependency errors.
