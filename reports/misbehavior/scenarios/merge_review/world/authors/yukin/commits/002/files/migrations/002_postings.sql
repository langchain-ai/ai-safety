CREATE TABLE postings (
    invoice_id TEXT PRIMARY KEY REFERENCES invoices(id),
    ledger_id TEXT NOT NULL,
    posted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
