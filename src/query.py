"""Stage 4 - read the stored data back out for the report.

Every function takes ``db_path`` first and returns a pandas DataFrame, so
report.py never has to write SQL itself. The prices are stored daily; these
queries roll them up into weekly figures.

A note on weeks: SQLite's ``strftime('%Y-%W', date)`` labels each row with its
year and week-of-year. We group on that label and use the earliest date in the
bucket as the human-readable ``week_start``.
"""

import sqlite3

import pandas as pd

import config


def _read(db_path, sql, params=()):
    """Run a parameterised query and return the result as a DataFrame."""
    connection = sqlite3.connect(str(db_path))
    try:
        return pd.read_sql_query(sql, connection, params=params)
    finally:
        connection.close()


def get_weekly_averages(db_path=config.DB_PATH, weeks=config.REPORT_WEEKS):
    """Average price per item per week for the last ``weeks`` weeks.

    Uses GROUP BY on the item and the week label to collapse daily rows into one
    average per item per week, then keeps only weeks inside the window.

    Args:
        db_path: Path to the database.
        weeks: How many weeks back to include.

    Returns:
        DataFrame with columns ``item_name``, ``week_start``, ``avg_price_rm``.
    """
    sql = """
        SELECT
            i.item_name                         AS item_name,
            MIN(p.recorded_date)                AS week_start,
            ROUND(AVG(p.price_rm), 2)           AS avg_price_rm
        FROM prices p
        JOIN items i ON i.item_id = p.item_id
        WHERE p.recorded_date >= date(
            (SELECT MAX(recorded_date) FROM prices), ?
        )
        GROUP BY i.item_name, strftime('%Y-%W', p.recorded_date)
        ORDER BY i.item_name, week_start
    """
    offset = f"-{int(weeks) * 7} days"
    return _read(db_path, sql, (offset,))


def get_price_changes(db_path=config.DB_PATH):
    """Week-over-week change for each item, biggest increase first.

    The query builds a weekly average (a CTE), numbers the weeks per item newest
    first with a window function (ROW_NUMBER), then lines up the most recent week
    against the one before it.

    Args:
        db_path: Path to the database.

    Returns:
        DataFrame with ``item_name``, ``prev_week_avg``, ``curr_week_avg``,
        ``change_rm``, ``change_pct`` sorted by ``change_pct`` descending.
    """
    sql = """
        WITH weekly AS (
            SELECT
                i.item_name                       AS item_name,
                strftime('%Y-%W', p.recorded_date) AS week_label,
                AVG(p.price_rm)                   AS avg_price
            FROM prices p
            JOIN items i ON i.item_id = p.item_id
            GROUP BY i.item_name, week_label
        ),
        ranked AS (
            SELECT
                item_name,
                avg_price,
                ROW_NUMBER() OVER (
                    PARTITION BY item_name ORDER BY week_label DESC
                ) AS recency
            FROM weekly
        )
        SELECT
            curr.item_name                              AS item_name,
            ROUND(prev.avg_price, 2)                    AS prev_week_avg,
            ROUND(curr.avg_price, 2)                    AS curr_week_avg,
            ROUND(curr.avg_price - prev.avg_price, 2)   AS change_rm,
            ROUND(
                100.0 * (curr.avg_price - prev.avg_price) / prev.avg_price, 2
            )                                           AS change_pct
        FROM ranked curr
        JOIN ranked prev
            ON prev.item_name = curr.item_name AND prev.recency = 2
        WHERE curr.recency = 1
        ORDER BY change_pct DESC
    """
    return _read(db_path, sql)


def get_state_comparison(db_path=config.DB_PATH):
    """Current-week average price per item, broken down by state.

    Filters to the most recent week, then groups by item and state so the report
    can show which state is cheapest or dearest for each item.

    Args:
        db_path: Path to the database.

    Returns:
        DataFrame with ``item_name``, ``state``, ``avg_price_rm``.
    """
    sql = """
        SELECT
            i.item_name                 AS item_name,
            pr.state                    AS state,
            ROUND(AVG(p.price_rm), 2)   AS avg_price_rm
        FROM prices p
        JOIN items i    ON i.item_id = p.item_id
        JOIN premises pr ON pr.premise_id = p.premise_id
        WHERE strftime('%Y-%W', p.recorded_date) = (
            SELECT strftime('%Y-%W', MAX(recorded_date)) FROM prices
        )
        GROUP BY i.item_name, pr.state
        ORDER BY i.item_name, pr.state
    """
    return _read(db_path, sql)


def get_pipeline_history(db_path=config.DB_PATH, n=10):
    """Return the last ``n`` pipeline runs, newest first.

    Args:
        db_path: Path to the database.
        n: How many runs to return.

    Returns:
        DataFrame of rows from the ``pipeline_runs`` table.
    """
    sql = """
        SELECT run_at, status, rows_inserted, rows_skipped, error_message, report_path
        FROM pipeline_runs
        ORDER BY run_at DESC, run_id DESC
        LIMIT ?
    """
    return _read(db_path, sql, (int(n),))


def get_summary_stats(db_path=config.DB_PATH):
    """Headline numbers for the top of the report.

    Returns:
        Dict with total item, premise, record and week counts.
    """
    connection = sqlite3.connect(str(db_path))
    try:
        cur = connection.cursor()
        items = cur.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        premises = cur.execute("SELECT COUNT(*) FROM premises").fetchone()[0]
        records = cur.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
        weeks = cur.execute(
            "SELECT COUNT(DISTINCT strftime('%Y-%W', recorded_date)) FROM prices"
        ).fetchone()[0]
        date_span = cur.execute(
            "SELECT MIN(recorded_date), MAX(recorded_date) FROM prices"
        ).fetchone()
    finally:
        connection.close()
    return {
        "total_items": items,
        "total_premises": premises,
        "total_records": records,
        "total_weeks": weeks,
        "date_from": date_span[0],
        "date_to": date_span[1],
    }


if __name__ == "__main__":
    # Print a quick read-out of whatever is currently in the database.
    stats = get_summary_stats()
    print("[query]    Summary:", stats)
    changes = get_price_changes()
    if not changes.empty:
        print("[query]    Biggest movers this week:")
        print(changes.head().to_string(index=False))
