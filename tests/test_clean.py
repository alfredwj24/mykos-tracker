"""Tests for the cleaning stage.

These exercise ``clean.clean_frame`` directly with tiny in-memory DataFrames, so
nothing is read from disk and the assertions are easy to follow. The tracked
items and states are monkeypatched to a small, predictable set.
"""

import pandas as pd
import pytest

import config
from src import clean


@pytest.fixture(autouse=True)
def small_config(monkeypatch):
    """Narrow the tracked universe down to two items and two states."""
    monkeypatch.setattr(config, "TRACKED_ITEMS", [
        ("RICE", "staples", "Rice"),
        ("EGG", "protein", "Egg"),
    ])
    monkeypatch.setattr(config, "TRACKED_STATES", ["Selangor", "Johor"])
    monkeypatch.setattr(config, "ITEM_NAME_BLOCKLIST", [])
    monkeypatch.setattr(config, "OUTLIER_MEDIAN_FACTOR", 3.0)


def item_lookup():
    return pd.DataFrame(
        {
            "item_code": [100, 200, 300],
            "item": ["RICE BRAND A", "EGG GRED A", "SUGAR PLAIN"],
            "unit": ["10kg", "10 biji", "1kg"],
        }
    )


def premise_lookup():
    return pd.DataFrame(
        {
            "premise_code": [1, 2, 3],
            "premise": ["Shop S", "Shop J", "Shop P"],
            "premise_type": ["Hypermarket", "Pasar Mini", "Kedai Runcit"],
            "state": ["Selangor", "Johor", "Pulau Pinang"],
            "district": ["Petaling", "JB", "Timur"],
        }
    )


def raw(rows):
    """Build a raw price frame from a list of (date, premise_code, item_code, price)."""
    return pd.DataFrame(rows, columns=["date", "premise_code", "item_code", "price"])


def test_removes_missing_prices():
    df = raw([
        ("2026-05-04", 1, 100, 30.0),
        ("2026-05-04", 1, 100, None),   # missing -> dropped
    ])
    out = clean.clean_frame(df, item_lookup(), premise_lookup())
    assert len(out) == 1
    assert out["price_rm"].notna().all()


def test_removes_negative_and_zero_prices():
    df = raw([
        ("2026-05-04", 1, 100, 30.0),
        ("2026-05-04", 2, 100, -5.0),   # negative -> dropped
        ("2026-05-04", 2, 200, 0.0),    # zero -> dropped
    ])
    out = clean.clean_frame(df, item_lookup(), premise_lookup())
    assert len(out) == 1
    assert (out["price_rm"] > 0).all()


def test_filters_to_tracked_items():
    df = raw([
        ("2026-05-04", 1, 100, 30.0),   # rice, tracked
        ("2026-05-04", 1, 200, 11.0),   # egg, tracked
        ("2026-05-04", 1, 300, 4.0),    # sugar, NOT tracked -> dropped
    ])
    out = clean.clean_frame(df, item_lookup(), premise_lookup())
    assert set(out["item_name"]) == {"RICE BRAND A", "EGG GRED A"}


def test_filters_to_tracked_states():
    df = raw([
        ("2026-05-04", 1, 100, 30.0),   # Selangor, kept
        ("2026-05-04", 2, 100, 31.0),   # Johor, kept
        ("2026-05-04", 3, 100, 29.0),   # Pulau Pinang, NOT tracked -> dropped
    ])
    out = clean.clean_frame(df, item_lookup(), premise_lookup())
    assert set(out["state"]) == {"Selangor", "Johor"}


def test_removes_outliers_above_three_times_median():
    df = raw([
        ("2026-05-04", 1, 100, 30.0),
        ("2026-05-05", 1, 100, 31.0),
        ("2026-05-06", 1, 100, 32.0),
        ("2026-05-07", 2, 100, 200.0),  # ~6x the median -> dropped
    ])
    out = clean.clean_frame(df, item_lookup(), premise_lookup())
    assert out["price_rm"].max() < 100
    assert len(out) == 3


def test_removes_unparseable_dates():
    df = raw([
        ("2026-05-04", 1, 100, 30.0),
        ("not-a-date", 1, 100, 31.0),   # bad date -> dropped
    ])
    out = clean.clean_frame(df, item_lookup(), premise_lookup())
    assert len(out) == 1
    assert out.iloc[0]["recorded_date"] == "2026-05-04"


def test_output_has_expected_columns():
    df = raw([("2026-05-04", 1, 100, 30.0)])
    out = clean.clean_frame(df, item_lookup(), premise_lookup())
    assert list(out.columns) == clean.OUTPUT_COLUMNS


def test_dates_are_normalised_to_iso_text():
    df = raw([("2026-05-04", 1, 100, 30.0)])
    out = clean.clean_frame(df, item_lookup(), premise_lookup())
    value = out.iloc[0]["recorded_date"]
    assert isinstance(value, str)
    assert value == "2026-05-04"
