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
from dataclasses import dataclass, field
from typing import Any, Protocol

from fastapi import Request

MAX_BOUND_PARAMETERS = 100  # D1 refuses a statement with more ("too many SQL variables")

Row = dict[str, Any]
Params = Sequence[Any]
Statement = tuple[str, Params]


class IntegrityViolation(Exception):
    """A UNIQUE, CHECK or foreign key constraint refused a write. The whole batch is undone."""


@dataclass
class Result:
    """One statement's outcome: its RETURNING rows and the rows it changed."""

    rows: list[Row] = field(default_factory=list)
    changes: int = 0


class Database(Protocol):
    """What the rest of the app may ask of a database."""

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]: ...

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None: ...

    async def execute(self, sql: str, params: Params = ()) -> None: ...

    async def batch(self, statements: Sequence[Statement]) -> list[Result]:
        """Run the statements in order as one transaction: all take effect or none do."""
        ...


def _to_py(value: Any) -> Any:
    """Convert a JavaScript proxy to its Python equivalent. Plain Python values pass through."""
    convert = getattr(value, "to_py", None)
    return convert() if callable(convert) else value


def _row(value: Any) -> Row:
    """A row as a dict, copied only when it is not one already (to_py of a JS object is a dict)."""
    return value if isinstance(value, dict) else dict(_to_py(value))


def _is_constraint_error(exc: Exception) -> bool:
    return "constraint failed" in str(exc).lower()


class D1Database:
    """A D1 binding. Only usable inside the Workers runtime."""

    def __init__(self, binding: Any) -> None:
        self._binding = binding

    def _statement(self, sql: str, params: Params) -> Any:
        statement = self._binding.prepare(sql)
        return statement.bind(*params) if params else statement

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        try:
            result = await self._statement(sql, params).all()
        except Exception as exc:
            if _is_constraint_error(exc):
                raise IntegrityViolation("constraint failed") from None
            raise
        return [_row(row) for row in _to_py(result.results)]

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        rows = await self.fetch_all(sql, params)
        return rows[0] if rows else None

    async def execute(self, sql: str, params: Params = ()) -> None:
        try:
            await self._statement(sql, params).run()
        except Exception as exc:
            if _is_constraint_error(exc):
                raise IntegrityViolation("constraint failed") from None
            raise

    async def batch(self, statements: Sequence[Statement]) -> list[Result]:
        """One `db.batch` call: a single query for the free tier limit, one transaction."""
        prepared = [self._statement(sql, params) for sql, params in statements]
        try:
            results = await self._binding.batch(prepared)
        except Exception as exc:
            if _is_constraint_error(exc):
                raise IntegrityViolation("constraint failed") from None
            raise
        out: list[Result] = []
        for item in _to_py(results):
            meta = item.get("meta") or {}
            out.append(Result([_row(r) for r in item.get("results") or []], meta.get("changes", 0)))
        return out


class SqliteDatabase:
    """A sqlite3 connection behind the same interface. For tests and local tools."""

    def __init__(self, path: str = ":memory:") -> None:
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        # D1 enforces foreign keys; sqlite3 does not unless asked.
        self._connection.execute("PRAGMA foreign_keys = ON")

    def _run(self, sql: str, params: Params) -> Result:
        if len(params) > MAX_BOUND_PARAMETERS:
            raise ValueError(f"a statement binds at most {MAX_BOUND_PARAMETERS} parameters on D1")
        try:
            cursor = self._connection.execute(sql, tuple(params))
            return Result([dict(row) for row in cursor.fetchall()], max(cursor.rowcount, 0))
        except sqlite3.IntegrityError:
            raise IntegrityViolation("constraint failed") from None

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        rows = self._run(sql, params).rows
        if self._connection.in_transaction:
            self._connection.commit()
        return rows

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        rows = await self.fetch_all(sql, params)
        return rows[0] if rows else None

    async def execute(self, sql: str, params: Params = ()) -> None:
        try:
            self._run(sql, params)
            self._connection.commit()
        except IntegrityViolation:
            self._connection.rollback()
            raise

    async def batch(self, statements: Sequence[Statement]) -> list[Result]:
        """Like D1's batch: one transaction, undone as a whole when any statement fails."""
        self._connection.commit()
        self._connection.execute("BEGIN")
        try:
            results = [self._run(sql, params) for sql, params in statements]
        except BaseException:
            self._connection.rollback()
            raise
        self._connection.commit()
        return results

    def execute_many(self, sql: str, rows: Sequence[Params]) -> None:
        """Bulk insert for benchmarks and seeding. Local tools only."""
        self._connection.executemany(sql, [tuple(r) for r in rows])
        self._connection.commit()

    def execute_script(self, script: str) -> None:
        """Run a multi-statement script. Local tools only; D1 takes one statement per call."""
        self._connection.executescript(script)

    def close(self) -> None:
        self._connection.close()


class CountingDatabase:
    """Wraps a Database and counts what a request costs: queries (round trips) and statements."""

    def __init__(self, inner: Database) -> None:
        self._inner = inner
        self.queries = 0
        self.statements = 0

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        self.queries += 1
        self.statements += 1
        return await self._inner.fetch_all(sql, params)

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        self.queries += 1
        self.statements += 1
        return await self._inner.fetch_one(sql, params)

    async def execute(self, sql: str, params: Params = ()) -> None:
        self.queries += 1
        self.statements += 1
        await self._inner.execute(sql, params)

    async def batch(self, statements: Sequence[Statement]) -> list[Result]:
        self.queries += 1
        self.statements += len(statements)
        return await self._inner.batch(statements)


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
