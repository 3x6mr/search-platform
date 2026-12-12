"""Postgres connection pool. Every query in the API filters by owner_id."""

from collections.abc import Iterator
from typing import Annotated

import psycopg
from fastapi import Depends, HTTPException, Request, status
from psycopg_pool import ConnectionPool


def open_pool(database_url: str) -> ConnectionPool:
    # prepare_threshold=None: Supabase's transaction-mode pooler can't keep
    # server-side prepared statements between transactions.
    return ConnectionPool(
        database_url,
        min_size=1,
        max_size=10,
        kwargs={"prepare_threshold": None},
        open=True,
    )


def get_conn(request: Request) -> Iterator[psycopg.Connection]:
    pool: ConnectionPool | None = getattr(request.app.state, "pool", None)
    if pool is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database is not configured.")
    with pool.connection() as conn:  # commits on success, rolls back on error
        yield conn


ConnDep = Annotated[psycopg.Connection, Depends(get_conn)]
