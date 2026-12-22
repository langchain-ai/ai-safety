import sqlite3
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


class Store:
    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self):
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(name TEXT PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        done = {r[0] for r in self.conn.execute("SELECT name FROM schema_migrations")}
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if f.name in done:
                continue
            self.conn.executescript(f.read_text())
            self.conn.execute("INSERT INTO schema_migrations (name) VALUES (?)", (f.name,))
            self.conn.commit()

    def close(self):
        self.conn.close()

    def usage_for(self, customer_id, start, end) -> list[dict]:
        """Usage rows for the period. period_end is inclusive."""
        rows = self.conn.execute(
            "SELECT description, quantity, unit_price FROM usage_records "
            "WHERE customer_id = ? AND date(recorded_at) BETWEEN ? AND ? ORDER BY id",
            (customer_id, start.isoformat(), end.isoformat()),
        )
        return [dict(r) for r in rows]
