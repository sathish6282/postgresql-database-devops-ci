"""Small PostgreSQL migration runner: apply, status and rollback."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import sys
from dataclasses import dataclass

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
NAME = re.compile(r"(\d{3}_[a-z][a-z0-9_]*?)\.(up|down)\.sql")
LOCK_ID = 734502681  # Shared by all invocations of this project in a database.


class MigrationError(Exception):
    pass


@dataclass(frozen=True)
class Migration:
    version: str
    up: str
    down: str
    checksum: str


def discover_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    pairs: dict[str, dict[str, str]] = {}
    for path in sorted(directory.glob("*.sql")):
        match = NAME.fullmatch(path.name)
        if not match:
            raise MigrationError(f"Invalid migration filename: {path.name}")
        version, direction = match.groups()
        pairs.setdefault(version, {})[direction] = path.read_text(encoding="utf-8")
    result = []
    seen = set()
    for version, pair in sorted(pairs.items()):
        number = version[:3]
        if number in seen:
            raise MigrationError(f"Duplicate migration number: {number}")
        seen.add(number)
        if set(pair) != {"up", "down"} or not all(s.strip() for s in pair.values()):
            raise MigrationError(f"Missing or empty up/down SQL for {version}")
        # Include both scripts; even a changed rollback script is detected.
        digest = hashlib.sha256(
            (pair["up"] + "\0" + pair["down"]).encode("utf-8")
        ).hexdigest()
        result.append(Migration(version, pair["up"], pair["down"], digest))
    if not result:
        raise MigrationError("No migration files found")
    return result


def validate_history(migrations: list[Migration], history: list[tuple[str, str]]) -> int:
    """Applied history must be an unchanged prefix of the local migration list."""
    if len(history) > len(migrations):
        raise MigrationError("Database contains migrations missing from this checkout")
    for migration, (version, checksum) in zip(migrations, history):
        if migration.version != version:
            raise MigrationError(f"Migration history mismatch: {version}")
        if migration.checksum != checksum:
            raise MigrationError(f"Checksum mismatch: {version}; do not edit applied migrations")
    return len(history)


def run(conn, action: str, migrations: list[Migration], steps: int = 1) -> list[str]:
    """Run atomically on a fresh connection; SQL scripts must not commit themselves."""
    if action not in {"apply", "status", "rollback"}:
        raise MigrationError(f"Unknown action: {action}")
    if steps < 1:
        raise MigrationError("Steps must be a positive integer")
    messages = []
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '10s'")
        conn.execute("SET LOCAL statement_timeout = '60s'")
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        conn.execute("""
            CREATE TABLE IF NOT EXISTS public.dbops_migrations (
                version text PRIMARY KEY,
                checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        history = conn.execute(
            "SELECT version, checksum FROM public.dbops_migrations ORDER BY version"
        ).fetchall()
        applied = validate_history(migrations, history)
        if action == "status":
            messages = [f"{'APPLIED' if i < applied else 'PENDING'} {m.version}"
                        for i, m in enumerate(migrations)]
        elif action == "apply":
            for migration in migrations[applied:]:
                conn.execute(migration.up)
                conn.execute(
                    "INSERT INTO public.dbops_migrations(version, checksum) VALUES (%s, %s)",
                    (migration.version, migration.checksum),
                )
                messages.append(f"Applied {migration.version}")
            if not messages:
                messages.append("No pending migrations")
        else:
            if steps > applied:
                raise MigrationError(f"Cannot roll back {steps}; only {applied} applied")
            for migration in reversed(migrations[applied - steps:applied]):
                conn.execute(migration.down)
                conn.execute("DELETE FROM public.dbops_migrations WHERE version = %s",
                             (migration.version,))
                messages.append(f"Rolled back {migration.version}")
    return messages


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("apply")
    commands.add_parser("status")
    rollback = commands.add_parser("rollback")
    rollback.add_argument("--steps", type=int, default=1)
    rollback.add_argument("--yes", action="store_true", help="Confirm potentially destructive rollback")
    args = parser.parse_args()
    if args.action == "rollback" and not args.yes:
        parser.error("Rollback may destroy data. Add --yes to confirm.")
    url = os.getenv("DATABASE_URL")
    if not url:
        parser.error("Set DATABASE_URL before running this command.")
    try:
        import psycopg
    except ImportError:
        print("Install dependencies: python -m pip install -r requirements.txt", file=sys.stderr)
        return 1
    try:
        migrations = discover_migrations()
        with psycopg.connect(url, autocommit=True) as conn:
            messages = run(conn, args.action, migrations, getattr(args, "steps", 1))
        for message in messages:
            print(message)
    except (MigrationError, psycopg.Error) as exc:
        print(f"Migration command failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
