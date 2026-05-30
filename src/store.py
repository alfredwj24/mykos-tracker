"""Stage 3 - store the clean data in SQLite.

Three things matter here:

  * The schema is normalised - items and premises live in their own tables and
    the big ``prices`` table only holds foreign keys. That keeps it small and
    makes the reporting queries simple.
  * Inserts are idempotent. A UNIQUE constraint on (item, premise, date) plus
    INSERT OR IGNORE means running the pipeline twice in one week adds nothing
    the second time instead of crashing or duplicating.
  * Every query is parameterised (the ``?`` placeholders). SQL is never built by
    string formatting, so a premise called "O'Brien's" or a malicious value
    cannot break or inject into a statement.
"""

import sqlite3
from pathlib import Path

import config

# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    item_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    item_name   TEXT NOT NULL UNIQUE,
    unit        TEXT NOT NULL,
    category    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS premises (
    premise_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    premise_name    TEXT NOT NULL,
    premise_type    TEXT,
    state           TEXT NOT NULL,
    district        TEXT
);

CREATE TABLE IF NOT EXISTS prices (
    price_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id         INTEGER NOT NULL REFERENCES items(item_id),
    premise_id      INTEGER NOT NULL REFERENCES premises(premise_id),
    price_rm        REAL NOT NULL,
    recorded_date   TEXT NOT NULL,
    source          TEXT DEFAULT 'dosm_pricecatcher',
    inserted_at     TEXT DEFAULT (datetime('now')),
    UNIQUE(item_id, premise_id, recorded_date)
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at          TEXT DEFAULT (datetime('now')),
    status          TEXT NOT NULL,
    rows_inserted   INTEGER DEFAULT 0,
    rows_skipped    INTEGER DEFAULT 0,
    error_message   TEXT,
    report_path     TEXT
);

-- Indexes that the reporting queries lean on. Not part of the core schema but
-- they keep the weekly aggregation fast as the table grows.
CREATE INDEX IF NOT EXISTS idx_prices_date ON prices(recorded_date);
CREATE INDEX IF NOT EXISTS idx_prices_item ON prices(item_id);
"""


def _connect(db_path):
    """Open a connection with foreign-key enforcement turned on."""
    connection = sqlite3.connect(str(db_path))
    connection.execute("PRAGMA foreign_keys = ON;")
    return connection


def init_db(db_path=config.DB_PATH):
    """Create all four tables if they do not already exist.

    Safe to call any number of times - every statement uses IF NOT EXISTS.

    Args:
        db_path: Where the SQLite file should live.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = _connect(db_path)
    try:
        connection.executescript(_SCHEMA)
        connection.commit()
    finally:
        connection.close()


def _upsert_items(cursor, df):
    """Insert any new items and return a {item_name: item_id} map."""
    records = (
        df[["item_name", "unit", "category"]]
        .drop_duplicates(subset="item_name")
        .itertuples(index=False)
    )
    for name, unit, category in records:
        cursor.execute(
            "INSERT OR IGNORE INTO items (item_name, unit, category) VALUES (?, ?, ?)",
            (name, unit, category),
        )
    cursor.execute("SELECT item_name, item_id FROM items")
    return dict(cursor.fetchall())


def _upsert_premises(cursor, df):
    """Insert any new premises and return a {(name, type, state, district): id} map.

    The schema has no natural unique key for a premise, so we dedupe on the full
    attribute tuple: read what already exists, then insert only the rows we have
    not seen before.
    """
    cursor.execute(
        "SELECT premise_name, premise_type, state, district, premise_id FROM premises"
    )
    existing = {(n, t, s, d): pid for n, t, s, d, pid in cursor.fetchall()}

    unique_premises = df[
        ["premise_name", "premise_type", "state", "district"]
    ].drop_duplicates()

    for name, ptype, state, district in unique_premises.itertuples(index=False):
        key = (name, ptype, state, district)
        if key in existing:
            continue
        cursor.execute(
            "INSERT INTO premises (premise_name, premise_type, state, district) "
            "VALUES (?, ?, ?, ?)",
            key,
        )
        existing[key] = cursor.lastrowid
    return existing


def insert_prices(df, db_path=config.DB_PATH):
    """Insert cleaned price rows, skipping anything already stored.

    Args:
        df: Cleaned DataFrame from clean.clean_frame / clean.clean_raw.
        db_path: Path to the SQLite database.

    Returns:
        Dict ``{"inserted": int, "skipped": int}`` - how many rows were new and
        how many were duplicates the UNIQUE constraint absorbed.
    """
    if df.empty:
        return {"inserted": 0, "skipped": 0}

    connection = _connect(db_path)
    try:
        cursor = connection.cursor()

        item_ids = _upsert_items(cursor, df)
        premise_ids = _upsert_premises(cursor, df)

        # Build the price rows as foreign keys. Done as one list so the whole
        # batch goes in under a single transaction (one commit, not one per row).
        price_rows = []
        for row in df.itertuples(index=False):
            premise_key = (row.premise_name, row.premise_type, row.state, row.district)
            price_rows.append(
                (
                    item_ids[row.item_name],
                    premise_ids[premise_key],
                    float(row.price_rm),
                    row.recorded_date,
                    config.SOURCE_NAME,
                )
            )

        before = connection.total_changes
        cursor.executemany(
            "INSERT OR IGNORE INTO prices "
            "(item_id, premise_id, price_rm, recorded_date, source) "
            "VALUES (?, ?, ?, ?, ?)",
            price_rows,
        )
        connection.commit()
        inserted = connection.total_changes - before
        skipped = len(price_rows) - inserted
        return {"inserted": inserted, "skipped": skipped}
    finally:
        connection.close()


def log_run(
    db_path,
    status,
    rows_inserted=0,
    rows_skipped=0,
    error_message=None,
    report_path=None,
):
    """Record one pipeline run in the audit table.

    Args:
        db_path: Path to the SQLite database.
        status: "success" or "failed".
        rows_inserted: New rows written this run.
        rows_skipped: Duplicate rows ignored this run.
        error_message: Failure detail, if any.
        report_path: Where the generated report was saved, if any.
    """
    connection = _connect(db_path)
    try:
        connection.execute(
            "INSERT INTO pipeline_runs "
            "(status, rows_inserted, rows_skipped, error_message, report_path) "
            "VALUES (?, ?, ?, ?, ?)",
            (status, rows_inserted, rows_skipped, error_message, str(report_path) if report_path else None),
        )
        connection.commit()
    finally:
        connection.close()


if __name__ == "__main__":
    # Create an empty database and confirm the tables exist.
    config.ensure_directories()
    init_db()
    conn = _connect(config.DB_PATH)
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    conn.close()
    print(f"[store]    Database ready at {config.DB_PATH}")
    print(f"[store]    Tables: {', '.join(t[0] for t in tables)}")
