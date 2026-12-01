"""
Database access.

D1 is SQLite reached through a Worker binding, not through a driver, so
there is no ORM here. Code talks to the small `Database` interface below and
writes plain SQL with `?` placeholders. Two implementations exist:

- `D1Database` wraps the binding inside the Worker.
- `SqliteDatabase` wraps the standard library's sqlite3 for tests and local
  tools. D1 is SQLite, so the same SQL and the same migration files run on
  both.

Every query uses bound parameters. No query is built by joining strings.
"""

import sqlite3
from collections.abc import Sequence
from typing import Any, Protocol

from fastapi import Request

Row = dict[str, Any]
Params = Sequence[Any]


class Database(Protocol):
    """What the rest of the app may ask of a database."""

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]: ...

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None: ...

    async def execute(self, sql: str, params: Params = ()) -> None: ...


def _to_py(value: Any) -> Any:
    """Convert a JavaScript proxy to its Python equivalent. Plain Python values pass through."""
    convert = getattr(value, "to_py", None)
    return convert() if callable(convert) else value


class D1Database:
    """A D1 binding. Only usable inside the Workers runtime."""

    def __init__(self, binding: Any) -> None:
        self._binding = binding

    def _statement(self, sql: str, params: Params) -> Any:
        statement = self._binding.prepare(sql)
        return statement.bind(*params) if params else statement

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        result = await self._statement(sql, params).all()
        return [dict(_to_py(row)) for row in _to_py(result.results)]

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        rows = await self.fetch_all(sql, params)
        return rows[0] if rows else None

    async def execute(self, sql: str, params: Params = ()) -> None:
        await self._statement(sql, params).run()


class SqliteDatabase:
    """A sqlite3 connection behind the same interface. For tests and local tools."""

    def __init__(self, path: str = ":memory:") -> None:
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        # D1 enforces foreign keys; sqlite3 does not unless asked.
        self._connection.execute("PRAGMA foreign_keys = ON")

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        cursor = self._connection.execute(sql, tuple(params))
        return [dict(row) for row in cursor.fetchall()]

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        rows = await self.fetch_all(sql, params)
        return rows[0] if rows else None

    async def execute(self, sql: str, params: Params = ()) -> None:
        self._connection.execute(sql, tuple(params))
        self._connection.commit()

    def execute_many(self, sql: str, rows: Sequence[Params]) -> None:
        """Bulk insert for benchmarks and seeding. Local tools only."""
        self._connection.executemany(sql, [tuple(r) for r in rows])
        self._connection.commit()

    def execute_script(self, script: str) -> None:
        """Run a multi-statement script. Local tools only; D1 takes one statement per call."""
        self._connection.executescript(script)

    def close(self) -> None:
        self._connection.close()


async def get_db(request: Request) -> Database:
    """
    FastAPI dependency. Inside a Worker the runtime puts the bindings in the
    ASGI scope under "env", and the D1 binding is named DB in wrangler.toml.
    Tests override this dependency.
    """
    env = request.scope.get("env")
    if env is None:
        raise RuntimeError("No Worker environment in the request scope")
    return D1Database(env.DB)
