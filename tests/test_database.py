"""
Tests for the SQLite stand-in for D1.
"""

import pytest

from app.core.database import CountingDatabase, IntegrityViolation, SqliteDatabase


async def test_round_trip(db: SqliteDatabase) -> None:
    await db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    await db.execute("INSERT INTO t (name) VALUES (?)", ["a"])
    await db.execute("INSERT INTO t (name) VALUES (?)", ["b"])
    assert await db.fetch_all("SELECT name FROM t ORDER BY id") == [{"name": "a"}, {"name": "b"}]
    assert await db.fetch_one("SELECT name FROM t WHERE name = ?", ["b"]) == {"name": "b"}
    assert await db.fetch_one("SELECT name FROM t WHERE name = ?", ["z"]) is None


async def test_parameters_are_bound_not_interpolated(db: SqliteDatabase) -> None:
    await db.execute("CREATE TABLE t (name TEXT NOT NULL)")
    hostile = "x'); DROP TABLE t; --"
    await db.execute("INSERT INTO t (name) VALUES (?)", [hostile])
    assert await db.fetch_all("SELECT name FROM t") == [{"name": hostile}]


async def test_batch_is_one_transaction(db: SqliteDatabase) -> None:
    await db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)")
    results = await db.batch(
        [
            ("INSERT INTO t (name) VALUES (?)", ["a"]),
            ("INSERT INTO t (name) VALUES (?) RETURNING id", ["b"]),
        ]
    )
    assert results[0].changes == 1 and results[1].rows == [{"id": 2}]
    with pytest.raises(IntegrityViolation):
        await db.batch(
            [("INSERT INTO t (name) VALUES (?)", ["c"]), ("INSERT INTO t (name) VALUES (?)", ["a"])]
        )
    assert [r["name"] for r in await db.fetch_all("SELECT name FROM t ORDER BY id")] == ["a", "b"]


async def test_counting_wrapper_counts_queries_and_statements(db: SqliteDatabase) -> None:
    counted = CountingDatabase(db)
    await counted.execute("CREATE TABLE t (id INTEGER)")
    await counted.batch([("INSERT INTO t VALUES (1)", []), ("INSERT INTO t VALUES (2)", [])])
    await counted.fetch_one("SELECT 1")
    assert (counted.queries, counted.statements) == (3, 4)


async def test_more_than_100_bound_parameters_are_refused_like_d1(db: SqliteDatabase) -> None:
    marks = ",".join("?" * 101)
    with pytest.raises(ValueError, match="100"):
        await db.fetch_all(f"SELECT 1 WHERE 1 IN ({marks})", list(range(101)))
    ok = ",".join("?" * 100)
    assert await db.fetch_one(f"SELECT 1 AS n WHERE 1 IN ({ok})", list(range(100))) == {"n": 1}
    with pytest.raises(ValueError, match="100"):
        await db.batch([(f"SELECT 1 WHERE 1 IN ({marks})", list(range(101)))])


def test_a_d1_row_that_is_already_a_dict_is_not_copied() -> None:
    from app.core.database import _row

    row = {"a": 1}
    assert _row(row) is row
    assert _row(type("Js", (), {"to_py": lambda self: {"b": 2}})()) == {"b": 2}
