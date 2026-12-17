"""init_db()'s name/port migration for the attackvector and footholdattackvector
tables, run against a database whose tables predate those columns. It uses its
own scratch database inside the session container so the shared schema that
every other integration test relies on is never altered."""

import uuid

import pytest
from sqlalchemy import create_engine, text

from src.core.database_manager import DatabaseManager
from src.schemas.attack_vector_scheme import MAX_VECTOR_NAME_LENGTH

VECTOR_TABLES = ("attackvector", "footholdattackvector")
SCRATCH_DATABASE = "momos_vector_migration"


@pytest.fixture
def old_shape_manager(postgres_dsn):
    server_dsn, _ = postgres_dsn.rsplit("/", 1)
    admin_engine = create_engine(postgres_dsn, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DATABASE}"))
        conn.execute(text(f"CREATE DATABASE {SCRATCH_DATABASE}"))

    manager = DatabaseManager(f"{server_dsn}/{SCRATCH_DATABASE}")
    manager.init_db()
    with manager.engine.connect() as conn:
        for table in VECTOR_TABLES:
            conn.execute(text(f"ALTER TABLE {table} DROP COLUMN name, DROP COLUMN port"))
        conn.commit()

    yield manager

    manager.engine.dispose()
    with admin_engine.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH_DATABASE} WITH (FORCE)"))
    admin_engine.dispose()


def _insert_old_shape_vector(manager, table, description) -> uuid.UUID:
    vector_id = uuid.uuid4()
    columns = ["id", "project_id", "target_id", "status", "description", "created_at", "updated_at"]
    values = [":id", ":parent", ":parent", "'PENDING'", ":description", "now()", "now()"]
    if table == "footholdattackvector":
        columns.append("foothold_id")
        values.append(":parent")
    with manager.engine.connect() as conn:
        # Parent project/target/foothold rows are irrelevant to this migration, so FK checks are skipped.
        conn.execute(text("SET session_replication_role = replica"))
        conn.execute(
            text(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(values)})"),
            {"id": vector_id, "parent": uuid.uuid4(), "description": description},
        )
        conn.commit()
    return vector_id


def _fetch_row(manager, table, vector_id):
    with manager.engine.connect() as conn:
        return conn.execute(
            text(f"SELECT name, port, description FROM {table} WHERE id = :id"), {"id": vector_id}
        ).one()


def _name_is_nullable(manager, table) -> bool:
    with manager.engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT is_nullable = 'YES' FROM information_schema.columns "
                "WHERE table_name = :table AND column_name = 'name'"
            ),
            {"table": table},
        ).scalar_one()


@pytest.mark.parametrize("table", VECTOR_TABLES)
def test_init_db_backfills_name_from_description_and_leaves_port_null(old_shape_manager, table):
    long_description = "x" * (MAX_VECTOR_NAME_LENGTH + 50)
    short_description = "short description"
    long_id = _insert_old_shape_vector(old_shape_manager, table, long_description)
    short_id = _insert_old_shape_vector(old_shape_manager, table, short_description)

    old_shape_manager.init_db()

    long_row = _fetch_row(old_shape_manager, table, long_id)
    short_row = _fetch_row(old_shape_manager, table, short_id)
    assert long_row.name == long_description[:MAX_VECTOR_NAME_LENGTH]
    assert short_row.name == short_description
    assert long_row.port is None and short_row.port is None
    assert long_row.description == long_description


@pytest.mark.parametrize("table", VECTOR_TABLES)
def test_init_db_makes_name_not_null(old_shape_manager, table):
    old_shape_manager.init_db()

    assert _name_is_nullable(old_shape_manager, table) is False


@pytest.mark.parametrize("table", VECTOR_TABLES)
def test_init_db_run_again_keeps_names_already_set(old_shape_manager, table):
    vector_id = _insert_old_shape_vector(old_shape_manager, table, "original description")
    old_shape_manager.init_db()
    with old_shape_manager.engine.connect() as conn:
        conn.execute(
            text(f"UPDATE {table} SET name = 'renamed', port = 8080 WHERE id = :id"), {"id": vector_id}
        )
        conn.commit()

    old_shape_manager.init_db()

    row = _fetch_row(old_shape_manager, table, vector_id)
    assert (row.name, row.port) == ("renamed", 8080)
