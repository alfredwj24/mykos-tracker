"""Tests for the reporting queries, against a temporary pre-populated database."""

import pandas as pd
import pytest

from src import clean, store, query

# Three Mondays => three distinct ISO weeks. Rice trends up, Egg trends down, so
# the sign and ordering of the week-over-week change are predictable.
WEEKS = ["2026-05-04", "2026-05-11", "2026-05-18"]
PREMISES = [
    ("Shop S", "Hypermarket", "Selangor", "Petaling"),
    ("Shop J", "Pasar Mini", "Johor", "JB"),
]


def populated_db(path):
    rows = []
    for premise_name, premise_type, state, district in PREMISES:
        for week_index, recorded_date in enumerate(WEEKS):
            rows.append(["Rice", "10kg", "staples", premise_name, premise_type,
                         state, district, 30.0 + week_index * 2, recorded_date])
            rows.append(["Egg", "10 biji", "protein", premise_name, premise_type,
                         state, district, 12.0 - week_index, recorded_date])
    store.init_db(path)
    store.insert_prices(pd.DataFrame(rows, columns=clean.OUTPUT_COLUMNS), path)


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "query.db"
    populated_db(path)
    return path


def test_weekly_averages_columns(db_path):
    result = query.get_weekly_averages(db_path)
    assert list(result.columns) == ["item_name", "week_start", "avg_price_rm"]
    assert not result.empty
    # Rice in week 1 averages 30 across both premises.
    rice_week1 = result[(result["item_name"] == "Rice")].iloc[0]
    assert rice_week1["avg_price_rm"] == 30.0


def test_price_changes_sorted_descending(db_path):
    result = query.get_price_changes(db_path)
    assert list(result.columns) == [
        "item_name", "prev_week_avg", "curr_week_avg", "change_rm", "change_pct",
    ]
    changes = result["change_pct"].tolist()
    assert changes == sorted(changes, reverse=True)
    # Rice rose, Egg fell, so Rice must be listed first.
    assert result.iloc[0]["item_name"] == "Rice"
    assert result.iloc[0]["change_pct"] > 0
    assert result.iloc[-1]["item_name"] == "Egg"
    assert result.iloc[-1]["change_pct"] < 0


def test_state_comparison_one_row_per_item_per_state(db_path):
    result = query.get_state_comparison(db_path)
    assert list(result.columns) == ["item_name", "state", "avg_price_rm"]
    # 2 items x 2 states, current week only.
    assert len(result) == 4
    assert set(result["state"]) == {"Selangor", "Johor"}


def test_pipeline_history_returns_recent_runs(db_path):
    store.log_run(db_path, status="success", rows_inserted=5)
    store.log_run(db_path, status="failed", error_message="boom")
    history = query.get_pipeline_history(db_path, n=10)
    assert len(history) == 2
    # Newest first.
    assert history.iloc[0]["status"] == "failed"


def test_summary_stats(db_path):
    stats = query.get_summary_stats(db_path)
    assert stats["total_items"] == 2
    assert stats["total_records"] == 12   # 2 items x 2 premises x 3 weeks
    assert stats["total_weeks"] == 3
