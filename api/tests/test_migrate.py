import psycopg
import pytest

from app.migrate import MigrationError, baseline, discover, migrate


@pytest.fixture
def scratch(database, tmp_path):
    """An empty schema and a private migrations folder."""
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute("drop schema if exists mig_test cascade; create schema mig_test")
        conn.execute("delete from public.schema_migrations where version like '9%'")
    return tmp_path


def write(folder, name, sql):
    (folder / name).write_text(sql)


def test_applies_pending_once_in_order(database, scratch):
    write(scratch, "9001_a.sql", "create table mig_test.a (id int);")
    write(scratch, "9002_b.sql", "insert into mig_test.a values (1);")
    assert migrate(database, scratch, log=lambda _: None) == ["9001", "9002"]
    assert migrate(database, scratch, log=lambda _: None) == []  # nothing left to do
    with psycopg.connect(database) as conn:
        assert conn.execute("select count(*) from mig_test.a").fetchone() == (1,)


def test_failed_migration_leaves_nothing_behind(database, scratch):
    write(scratch, "9001_a.sql", "create table mig_test.a (id int);")
    write(scratch, "9002_bad.sql", "create table mig_test.b (id int); select broken syntax here;")
    with pytest.raises(psycopg.Error):
        migrate(database, scratch, log=lambda _: None)
    with psycopg.connect(database) as conn:
        assert conn.execute("select to_regclass('mig_test.b')").fetchone() == (None,)
        versions = [r[0] for r in conn.execute("select version from public.schema_migrations")]
    assert "9001" in versions and "9002" not in versions


def test_edited_migration_is_refused(database, scratch):
    write(scratch, "9001_a.sql", "create table mig_test.a (id int);")
    migrate(database, scratch, log=lambda _: None)
    write(scratch, "9001_a.sql", "create table mig_test.a (id bigint);")
    with pytest.raises(MigrationError, match="changed after it was applied"):
        migrate(database, scratch, log=lambda _: None)


def test_baseline_marks_without_running(database, scratch):
    write(scratch, "9001_a.sql", "this would fail if it ran;")
    baseline(database, "9001", scratch, log=lambda _: None)
    assert migrate(database, scratch, log=lambda _: None) == []


def test_repository_migrations_have_unique_versions():
    versions = [m.version for m in discover()]
    assert versions == sorted(versions) and len(versions) == len(set(versions))
