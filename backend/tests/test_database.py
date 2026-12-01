"""
Tests for the SQLite stand-in for D1.
"""

from app.core.database import SqliteDatabase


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
