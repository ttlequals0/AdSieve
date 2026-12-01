"""
Apply the plain SQL files in the repo-root migrations/ directory, in name order.

For tests and local tools. On D1, `pywrangler d1 migrations apply` does this and
keeps its own bookkeeping. Files must hold one statement per `;` at a line end
and no `;` inside a string.
"""

from pathlib import Path

from app.core.database import Database

MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"


def split_statements(sql: str) -> list[str]:
    statements: list[str] = []
    current: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        current.append(line)
        if stripped.endswith(";"):
            statements.append("\n".join(current))
            current = []
    if current:
        raise ValueError("migration ends inside a statement")
    return statements


async def apply_migrations(db: Database, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply files not yet recorded; return their names."""
    await db.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations "
        "(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    done = {row["name"] for row in await db.fetch_all("SELECT name FROM schema_migrations")}
    applied: list[str] = []
    for path in sorted(directory.glob("*.sql")):
        if path.name in done:
            continue
        for statement in split_statements(path.read_text(encoding="utf-8")):
            await db.execute(statement)
        await db.execute("INSERT INTO schema_migrations (name) VALUES (?)", [path.name])
        applied.append(path.name)
    return applied
