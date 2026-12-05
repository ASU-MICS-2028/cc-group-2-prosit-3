"""Shared FastAPI dependencies: a database connection and the caller."""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated

import psycopg
from fastapi import Depends, Request
from psycopg.rows import dict_row

from sca_core.access import Principal

from .auth import resolve


def get_conn(request: Request) -> Iterator[psycopg.Connection]:
    """One connection per request. Commits if the request succeeds, rolls back if not."""
    with request.app.state.pool.connection() as conn:
        conn.row_factory = dict_row
        yield conn


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


def get_principal(request: Request, conn: Conn) -> Principal:
    return resolve(request, conn, request.app.state.settings, request.app.state.verifier)


Caller = Annotated[Principal, Depends(get_principal)]


def get_now(request: Request) -> datetime:
    return request.app.state.settings.clock()


Now = Annotated[datetime, Depends(get_now)]
