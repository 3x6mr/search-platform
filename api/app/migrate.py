"""Apply infra/migrations/*.sql in order, recording each one in public.schema_migrations.

    uv run python -m app.migrate              # apply pending migrations (DATABASE_URL)
    uv run python -m app.migrate --status     # list applied / pending
    uv run python -m app.migrate --baseline 0003   # mark 0001..0003 as already applied

Each file runs in its own transaction together with its bookkeeping row, so a failed
migration leaves nothing half-applied. A file that was edited after being applied is
refused (checksum mismatch): write a new migration instead.
"""

import argparse
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).resolve().parents[2] / "infra" / "migrations"
LOCK_KEY = 7_204_311  # advisory lock: two deploys never migrate at the same time

_TABLE = """
create table if not exists public.schema_migrations (
  version    text primary key,
  checksum   text not null,
  applied_at timestamptz not null default now()
);
alter table public.schema_migrations enable row level security;
revoke all on public.schema_migrations from anon, authenticated;
"""


@dataclass
class Migration:
    version: str
    path: Path

    @property
    def sql(self) -> str:
        return self.path.read_text()

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()


class MigrationError(Exception):
    pass


def discover(directory: Path = MIGRATIONS) -> list[Migration]:
    files = sorted(directory.glob("*.sql"))
    versions = [f.name.split("_", 1)[0] for f in files]
    if len(set(versions)) != len(versions):
        raise MigrationError("Two migration files share a version number.")
    return [Migration(v, f) for v, f in zip(versions, files, strict=True)]


def _applied(conn: psycopg.Connection) -> dict[str, str]:
    conn.execute(_TABLE)
    return dict(conn.execute("select version, checksum from public.schema_migrations").fetchall())


def plan(conn: psycopg.Connection, migrations: list[Migration]) -> list[Migration]:
    applied = _applied(conn)
    for m in migrations:
        if m.version in applied and applied[m.version] != m.checksum:
            raise MigrationError(
                f"{m.path.name} changed after it was applied. Add a new migration instead."
            )
    return [m for m in migrations if m.version not in applied]


def migrate(url: str, directory: Path = MIGRATIONS, log=print) -> list[str]:
    """Apply every pending migration; returns the versions applied."""
    migrations = discover(directory)
    done: list[str] = []
    with psycopg.connect(url, autocommit=True, prepare_threshold=None) as conn:
        conn.execute("select pg_advisory_lock(%s)", (LOCK_KEY,))
        try:
            for m in plan(conn, migrations):
                with conn.transaction():
                    conn.execute(m.sql)
                    conn.execute(
                        "insert into public.schema_migrations (version, checksum) values (%s, %s)",
                        (m.version, m.checksum),
                    )
                log(f"applied {m.path.name}")
                done.append(m.version)
        finally:
            conn.execute("select pg_advisory_unlock(%s)", (LOCK_KEY,))
    if not done:
        log("database is up to date")
    return done


def baseline(url: str, upto: str, directory: Path = MIGRATIONS, log=print) -> None:
    """Record migrations up to `upto` as applied without running them (existing databases)."""
    with psycopg.connect(url, autocommit=True, prepare_threshold=None) as conn:
        _applied(conn)
        for m in discover(directory):
            if m.version <= upto:
                conn.execute(
                    """insert into public.schema_migrations (version, checksum) values (%s, %s)
                       on conflict (version) do nothing""",
                    (m.version, m.checksum),
                )
                log(f"baselined {m.path.name}")


def status(url: str, directory: Path = MIGRATIONS) -> None:
    with psycopg.connect(url, autocommit=True, prepare_threshold=None) as conn:
        applied = _applied(conn)
    for m in discover(directory):
        state = "applied" if m.version in applied else "PENDING"
        if m.version in applied and applied[m.version] != m.checksum:
            state = "CHANGED SINCE APPLIED"
        print(f"{state:<22} {m.path.name}")


def main() -> None:
    from app.config import get_settings

    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--status", action="store_true")
    p.add_argument("--baseline", metavar="VERSION")
    args = p.parse_args()
    settings = get_settings()
    url = settings.migrate_database_url or settings.database_url
    if not url:
        sys.exit("DATABASE_URL is not set.")
    try:
        if args.status:
            status(url)
        elif args.baseline:
            baseline(url, args.baseline)
        else:
            migrate(url)
    except MigrationError as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
