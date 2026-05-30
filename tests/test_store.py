"""Tests for the storage stage, using a throwaway SQLite file per test."""

import sqlite3

import pandas as pd
import pytest

from src import clean, store


def clean_df(rows):
    """Build a frame shaped like clean.clean_frame output."""
    return pd.DataFrame(rows, columns=clean.OUTPUT_COLUMNS)


def sample_rows():
    return [
        ["Rice", "10kg", "staples", "Shop S", "Hypermarket", "Selangor", "Petaling", 30.0, "2026-05-04"],
        ["Rice", "10kg", "staples", "Shop J", "Pasar Mini", "Johor", "JB", 31.0, "2026-05-04"],
        ["Egg", "10 biji", "protein", "Shop S", "Hypermarket", "Selangor", "Petaling", 11.0, "2026-05-04"],
    ]


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "test.db"
    store.init_db(path)
    return path


def table_names(path):
    connection = sqlite3.connect(str(path))
    try:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    finally:
        connection.close()
    return {row[0] for row in rows}


def test_init_db_creates_all_tables(db_path):
    assert {"items", "premises", "prices", "pipeline_runs"} <= table_names(db_path)


def test_init_db_is_idempotent(tmp_path):
    path = tmp_path / "twice.db"
    store.init_db(path)
    store.init_db(path)  # must not raise
    assert {"items", "premises", "prices", "pipeline_runs"} <= table_names(path)


def test_insert_prices_inserts_rows(db_path):
    result = store.insert_prices(clean_df(sample_rows()), db_path)
    assert result == {"inserted": 3, "skipped": 0}

    connection = sqlite3.connect(str(db_path))
    try:
        count = connection.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
        items = connection.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        premises = connection.execute("SELECT COUNT(*) FROM premises").fetchone()[0]
    finally:
        connection.close()
    assert count == 3
    assert items == 2       # Rice, Egg
    assert premises == 2    # Shop S (Selangor), Shop J (Johor)


def test_insert_prices_handles_duplicates(db_path):
    df = clean_df(sample_rows())
    first = store.insert_prices(df, db_path)
    second = store.insert_prices(df, db_path)  # exact same rows again
    assert first["inserted"] == 3
    assert second == {"inserted": 0, "skipped": 3}

    connection = sqlite3.connect(str(db_path))
    try:
        count = connection.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    finally:
        connection.close()
    assert count == 3  # no duplicates stored


def test_insert_prices_returns_counts(db_path):
    store.insert_prices(clean_df(sample_rows()), db_path)
    extra = sample_rows() + [
        ["Egg", "10 biji", "protein", "Shop J", "Pasar Mini", "Johor", "JB", 10.5, "2026-05-04"],
    ]
    result = store.insert_prices(clean_df(extra), db_path)
    assert result == {"inserted": 1, "skipped": 3}


def test_insert_empty_frame_is_safe(db_path):
    assert store.insert_prices(clean_df([]), db_path) == {"inserted": 0, "skipped": 0}


def test_log_run_writes_a_row(db_path):
    store.log_run(db_path, status="success", rows_inserted=10, rows_skipped=2,
                  report_path="reports/weekly/report.html")
    connection = sqlite3.connect(str(db_path))
    try:
        row = connection.execute(
            "SELECT status, rows_inserted, rows_skipped FROM pipeline_runs"
        ).fetchone()
    finally:
        connection.close()
    assert row == ("success", 10, 2)
