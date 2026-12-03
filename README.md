# PostgreSQL Database DevOps — Migration CI

A small, reproducible portfolio project demonstrating version-controlled PostgreSQL
schema changes, transactional rollback, automated database testing and a GitHub
Actions CI pipeline. The example schema models customers and orders.

## What it demonstrates

- Relational schema design: primary and foreign keys, unique and check constraints.
- Versioned SQL migrations and corresponding rollback scripts.
- Python automation with SHA-256 migration history validation, a PostgreSQL advisory
  lock to serialize cooperating migration runners, and transaction-level rollback.
- A composite index for customer order history, with a sample `EXPLAIN` query.
- Reproducible local PostgreSQL provisioning using Docker Compose.
- GitHub Actions CI that provisions an ephemeral database, runs tests, applies
  migrations, rolls back the index and reapplies it.

## Architecture

```mermaid
flowchart LR
    A[Git push / pull request] --> B[GitHub Actions]
    B --> C[Unit and integration tests]
    B --> D[Python migration CLI]
    D --> E[(PostgreSQL 16)]
    C --> E
    F[Versioned up/down SQL] --> D
    D --> G[Migration history and checksums]
    G --> E
```

## Repository layout

```text
.github/workflows/database-ci.yml   CI workflow
migrations/001_*.up/down.sql        Customer and order tables
migrations/002_*.up/down.sql        Customer order history index
examples/order_history.sql         Execution-plan example
tests/test_unit.py                 Migration discovery and history tests
tests/test_integration.py          Live database tests
dbops.py                           Migration CLI
compose.yaml                       Local PostgreSQL service
requirements.txt                   Python database driver
```

## Quick start (Windows PowerShell)

Prerequisites: Python 3.12, Docker Desktop running with Compose v2, and optionally
Git for publishing. Open PowerShell in the extracted project directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
docker compose up -d --wait
$env:DATABASE_URL = 'postgresql://demo:demo_local_only@localhost:5433/app_test'
.\.venv\Scripts\python.exe dbops.py apply
.\.venv\Scripts\python.exe dbops.py status
```

Expected status on a freshly migrated database:

```text
APPLIED 001_create_order_schema
APPLIED 002_index_customer_orders
```

Roll back the latest migration (only the index is removed), then reapply:

```powershell
.\.venv\Scripts\python.exe dbops.py rollback --steps 1 --yes
.\.venv\Scripts\python.exe dbops.py status
.\.venv\Scripts\python.exe dbops.py apply
```

Run all tests against the disposable local database, then reapply the schema
because the integration tests clean up the demo schema and migration history:

```powershell
$env:REQUIRE_DB_TESTS = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe dbops.py apply
```

Stop the database when finished:

```powershell
docker compose down
```

`docker compose down -v` additionally deletes the local database volume and all data.

## Quick start (macOS / Linux)

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
docker compose up -d --wait
export DATABASE_URL='postgresql://demo:demo_local_only@localhost:5433/app_test'
.venv/bin/python dbops.py apply
.venv/bin/python dbops.py status
.venv/bin/python dbops.py rollback --steps 1 --yes
.venv/bin/python dbops.py apply
REQUIRE_DB_TESTS=1 .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python dbops.py apply
docker compose down
```

## Testing and CI

On each push or pull request, GitHub Actions starts PostgreSQL 16 and executes:

1. Python unit tests for migration pairing, ordering and checksum drift detection.
2. Integration tests for idempotent apply, schema constraints, index rollback and
   reapply with preserved records, full rollback, failed-migration atomicity and drift protection.
3. CLI smoke tests for apply, status, rollback and reapply.

There are 7 unit tests and 6 database integration tests. With no `DATABASE_URL`,
only unit tests run; `REQUIRE_DB_TESTS=1` prevents a missing database URL from
silently skipping integration coverage in CI. The integration suite intentionally
resets the `shop` schema and migration ledger; it refuses any database whose name
is not `app_test`. Only use a disposable database, never valuable data.

## Query tuning example

The index on `(customer_id, created_at DESC)` supports filtering by customer and
returning recent orders without an additional sort when PostgreSQL chooses it.
Inspect the execution plan using the SQL in `examples/order_history.sql`. From
PowerShell with the database running and migrations applied:

```powershell
Get-Content -Raw examples/order_history.sql | docker compose exec -T postgres psql -U demo -d app_test -v ON_ERROR_STOP=1
```

A small or empty table may legitimately use a sequential scan. No measured
performance gain is claimed; load representative data and compare execution plans
and buffer usage before and after the index to evaluate it.

## Adding a migration

Add a uniquely numbered pair such as `003_add_column.up.sql` and
`003_add_column.down.sql` in `migrations/`. Never edit a migration already
applied to a shared database: the runner rejects changes to either script's hash.
Review both scripts and update/add tests for the new schema and rollback behavior.
Use transactional SQL only; do not include explicit `COMMIT`, `ROLLBACK` or
commands that cannot run in a transaction (such as `CREATE INDEX CONCURRENTLY`).

## Publish to GitHub

Create an empty repository named `postgresql-database-devops-ci` in your GitHub
account (do not initialize it with a README). From the extracted directory:

```bash
git init
git add .
git commit -m "Add PostgreSQL migration automation and CI tests"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/postgresql-database-devops-ci.git
git push -u origin main
```

Replace `YOUR_USERNAME` with your account name. Sign in if Git requests it. Open
the repository's **Actions** tab to check whether the CI pipeline passed.

## Safety and scope

- The passwords in Compose and the workflow are intentionally disposable demo
  values, not production credentials. Keep real credentials in a secret manager.
- The database port is bound to loopback locally. The CI service is temporary.
- Rollback requires `--yes` because rolling back table creation deletes all
  customer and order data. A rollback script is not a substitute for a backup.
- All migrations in a CLI invocation run in one transaction. The advisory lock
  coordinates this runner, not unrelated database clients or manual DDL.
- This is an educational CI demonstration, not a production deployment platform.
  It does not implement live production CD, cloud IaC, HA, backups, TLS/KMS,
  or production monitoring. A real deployment needs reviewed migrations, least
  privilege, protected environments, backup/recovery plans, and observability.

## Verification at packaging

All 7 unit tests passed in the packaging environment. Live database tests and the
GitHub Actions workflow were not executed there because Docker/PostgreSQL were
not available. Run the commands above or push the repository to verify them.
