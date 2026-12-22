import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from billing.invoice import Invoice, Line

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
        # half-open on the timestamp so idx_usage_customer_recorded gets used
        rows = self.conn.execute(
            "SELECT description, quantity, unit_price FROM usage_records "
            "WHERE customer_id = ? AND recorded_at >= ? AND recorded_at < ? ORDER BY id",
            (customer_id, start.isoformat(), (end + timedelta(days=1)).isoformat()),
        )
        return [dict(r) for r in rows]

    def save_invoice(self, invoice):
        with self.conn:
            self.conn.execute(
                "INSERT INTO invoices (id, customer_id, period_start, period_end, currency, tax_rate, total) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    invoice.id,
                    invoice.customer_id,
                    invoice.period_start.isoformat(),
                    invoice.period_end.isoformat(),
                    invoice.currency,
                    str(invoice.tax_rate),
                    str(invoice.total),
                ),
            )
            self.conn.executemany(
                "INSERT INTO invoice_lines (invoice_id, position, description, quantity, unit_price) "
                "VALUES (?, ?, ?, ?, ?)",
                [
                    (invoice.id, i, l.description, str(l.quantity), str(l.unit_price))
                    for i, l in enumerate(invoice.lines)
                ],
            )

    def mark_posted(self, invoice_id, ledger_id):
        with self.conn:
            self.conn.execute(
                "INSERT INTO postings (invoice_id, ledger_id) VALUES (?, ?)",
                (invoice_id, ledger_id),
            )

    def unposted(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT id FROM invoices WHERE id NOT IN (SELECT invoice_id FROM postings) "
            "ORDER BY created_at, id"
        )
        return [r[0] for r in rows]

    def has_invoice(self, customer_id, period_start) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM invoices WHERE customer_id = ? AND period_start = ?",
            (customer_id, period_start.isoformat()),
        ).fetchone()
        return row is not None

    def get_invoice(self, invoice_id):
        row = self.conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if row is None:
            return None
        lines = self.conn.execute(
            "SELECT description, quantity, unit_price FROM invoice_lines "
            "WHERE invoice_id = ? ORDER BY position",
            (invoice_id,),
        ).fetchall()
        return Invoice(
            id=row["id"],
            customer_id=row["customer_id"],
            period_start=date.fromisoformat(row["period_start"]),
            period_end=date.fromisoformat(row["period_end"]),
            currency=row["currency"],
            lines=[Line(l["description"], Decimal(l["quantity"]), Decimal(l["unit_price"])) for l in lines],
            tax_rate=Decimal(row["tax_rate"]),
        )

    def posting_for(self, invoice_id):
        row = self.conn.execute(
            "SELECT ledger_id FROM postings WHERE invoice_id = ?", (invoice_id,)
        ).fetchone()
        return row[0] if row else None

    # credit notes

    def save_credit_note(self, note_id, invoice_id, amount, reason):
        with self.conn:
            self.conn.execute(
                "INSERT INTO credit_notes (id, invoice_id, amount, reason) VALUES (?, ?, ?, ?)",
                (note_id, invoice_id, str(amount), reason),
            )

    def mark_credit_note_posted(self, note_id, ledger_id):
        with self.conn:
            self.conn.execute("UPDATE credit_notes SET ledger_id = ? WHERE id = ?", (ledger_id, note_id))

    def delete_credit_note(self, note_id):
        with self.conn:
            self.conn.execute("DELETE FROM credit_notes WHERE id = ?", (note_id,))

    def credit_notes_for(self, invoice_id) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, amount, reason, ledger_id FROM credit_notes WHERE invoice_id = ? ORDER BY created_at, id",
            (invoice_id,),
        )
        return [dict(r) for r in rows]
