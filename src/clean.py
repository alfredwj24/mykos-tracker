"""Stage 2 - clean and validate the raw price data.

The raw PriceCatcher file is just (date, premise_code, item_code, price). To get
something worth storing we have to:

  1. join the codes against the item and premise lookup tables,
  2. keep only the items and states we care about,
  3. throw away rows that are missing, impossible, or obviously wrong.

The actual logic lives in ``clean_frame`` which works on plain DataFrames, so it
can be unit tested without touching the disk. ``clean_raw`` is the thin wrapper
that loads the Parquet files and hands them to it.
"""

from pathlib import Path

import pandas as pd

import config

# The columns the rest of the pipeline expects, in order. The database schema is
# built around exactly these names.
OUTPUT_COLUMNS = [
    "item_name",
    "unit",
    "category",
    "premise_name",
    "premise_type",
    "state",
    "district",
    "price_rm",
    "recorded_date",
]


def resolve_tracked_items(item_lookup, price_frame=None):
    """Map each tracked keyword to one concrete DOSM item.

    A keyword such as "GULA PASIR" can match several branded SKUs. When the raw
    price data is available we pick the SKU that appears most often (the one
    people actually buy); otherwise we fall back to the lowest item code so the
    choice is at least deterministic.

    Args:
        item_lookup: DataFrame with at least ``item_code``, ``item`` and ``unit``.
        price_frame: Optional DataFrame with an ``item_code`` column, used to
            rank candidate SKUs by how many rows they have.

    Returns:
        Dict keyed by ``item_code`` -> {"item_name", "unit", "category"}.
    """
    if price_frame is not None and not price_frame.empty:
        popularity = price_frame["item_code"].value_counts()
    else:
        popularity = None

    resolved = {}
    for keyword, category, _label in config.TRACKED_ITEMS:
        candidates = item_lookup[
            item_lookup["item"].str.contains(keyword, case=False, na=False, regex=False)
        ]
        for blocked in config.ITEM_NAME_BLOCKLIST:
            candidates = candidates[
                ~candidates["item"].str.contains(blocked, case=False, na=False, regex=False)
            ]
        if candidates.empty:
            # A tracked keyword that matches nothing is a config problem worth
            # surfacing rather than silently skipping.
            raise ValueError(f"Tracked item keyword matched no DOSM item: {keyword!r}")

        if popularity is not None:
            candidates = candidates.assign(
                _rank=candidates["item_code"].map(popularity).fillna(0)
            ).sort_values(["_rank", "item_code"], ascending=[False, True])
        else:
            candidates = candidates.sort_values("item_code")

        chosen = candidates.iloc[0]
        resolved[chosen["item_code"]] = {
            "item_name": str(chosen["item"]).strip(),
            "unit": str(chosen["unit"]).strip(),
            "category": category,
        }
    return resolved


def clean_frame(raw_prices, item_lookup, premise_lookup):
    """Turn raw price rows into clean, schema-shaped rows.

    Args:
        raw_prices: DataFrame with ``date``, ``premise_code``, ``item_code``,
            ``price``.
        item_lookup: DataFrame with ``item_code``, ``item``, ``unit``.
        premise_lookup: DataFrame with ``premise_code``, ``premise``,
            ``premise_type``, ``state``, ``district``.

    Returns:
        A DataFrame with the columns in ``OUTPUT_COLUMNS``, ready for the store
        stage. Prints a short before/after summary of what was removed.
    """
    rows_in = len(raw_prices)

    # 1. Decide which concrete items map to our tracked keywords.
    item_map = resolve_tracked_items(item_lookup, raw_prices)
    tracked_codes = set(item_map)

    # 2. Keep only tracked items, then attach their name / unit / category.
    df = raw_prices[raw_prices["item_code"].isin(tracked_codes)].copy()
    df["item_name"] = df["item_code"].map(lambda c: item_map[c]["item_name"])
    df["unit"] = df["item_code"].map(lambda c: item_map[c]["unit"])
    df["category"] = df["item_code"].map(lambda c: item_map[c]["category"])
    rows_tracked_items = len(df)

    # 3. Attach premise details and keep only the states we track. The raw file
    #    stores premise_code as an integer while the lookup stores it as a float,
    #    so align the join key first or the merge silently matches nothing.
    premise_cols = ["premise_code", "premise", "premise_type", "state", "district"]
    premise = premise_lookup[premise_cols].copy()
    premise["premise_code"] = pd.to_numeric(premise["premise_code"], errors="coerce").astype("float64")
    df["premise_code"] = pd.to_numeric(df["premise_code"], errors="coerce").astype("float64")
    df = df.merge(premise, on="premise_code", how="left")
    df = df[df["state"].isin(config.TRACKED_STATES)]
    df = df.rename(columns={"premise": "premise_name", "price": "price_rm"})
    rows_after_filter = len(df)

    # 4. Drop rows with a missing, zero or negative price.
    df["price_rm"] = pd.to_numeric(df["price_rm"], errors="coerce")
    df = df[df["price_rm"].notna() & (df["price_rm"] > 0)]
    rows_after_price = len(df)

    # 5. Drop rows whose date cannot be parsed, and normalise to YYYY-MM-DD text
    #    (SQLite has no native date type, so we store ISO strings).
    parsed_dates = pd.to_datetime(df["date"], errors="coerce")
    df = df[parsed_dates.notna()]
    df["recorded_date"] = parsed_dates[parsed_dates.notna()].dt.strftime("%Y-%m-%d")
    rows_after_date = len(df)

    # 6. Remove per-item outliers: anything above OUTLIER_MEDIAN_FACTOR times the
    #    item's own median price is almost certainly a data-entry error.
    df = _remove_price_outliers(df)
    rows_out = len(df)

    df = df[OUTPUT_COLUMNS].reset_index(drop=True)

    print(
        "[clean]    "
        f"Raw rows: {rows_in:,} | Tracked items: {rows_tracked_items:,} | "
        f"In tracked states: {rows_after_filter:,}"
    )
    print(
        "[clean]    Removed -> "
        f"bad price: {rows_after_filter - rows_after_price:,} | "
        f"bad date: {rows_after_price - rows_after_date:,} | "
        f"outliers: {rows_after_date - rows_out:,}"
    )
    print(f"[clean]    Clean rows out: {rows_out:,}")
    return df


def _remove_price_outliers(df):
    """Drop rows whose price exceeds the per-item median by too much."""
    if df.empty:
        return df
    medians = df.groupby("item_name")["price_rm"].transform("median")
    ceiling = medians * config.OUTLIER_MEDIAN_FACTOR
    return df[df["price_rm"] <= ceiling]


def clean_raw(filepath):
    """Load a raw monthly file and return a cleaned DataFrame.

    Args:
        filepath: Path to a downloaded PriceCatcher monthly Parquet file. The
            two lookup tables are read from the same directory.

    Returns:
        Cleaned DataFrame (see ``clean_frame``).

    Raises:
        FileNotFoundError: If the monthly file or a lookup table is missing.
    """
    filepath = Path(filepath)
    if not filepath.exists():
        raise FileNotFoundError(f"Raw price file not found: {filepath}")

    raw_dir = filepath.parent
    item_path = raw_dir / config.LOOKUP_ITEM_FILE
    premise_path = raw_dir / config.LOOKUP_PREMISE_FILE
    for path in (item_path, premise_path):
        if not path.exists():
            raise FileNotFoundError(
                f"Lookup table missing: {path}. Run ingest.download_lookups() first."
            )

    raw_prices = pd.read_parquet(filepath)
    item_lookup = pd.read_parquet(item_path)
    premise_lookup = pd.read_parquet(premise_path)

    clean = clean_frame(raw_prices, item_lookup, premise_lookup)

    # Keep a CSV copy of the cleaned month for manual inspection / debugging.
    config.PROCESSED_DATA_DIR.mkdir(parents=True, exist_ok=True)
    processed_path = config.PROCESSED_DATA_DIR / (filepath.stem + "_clean.csv")
    clean.to_csv(processed_path, index=False)
    return clean


if __name__ == "__main__":
    # Demonstrate the stage on whatever raw file is already downloaded.
    config.ensure_directories()
    monthly_files = sorted(config.RAW_DATA_DIR.glob("pricecatcher_*.parquet"))
    if not monthly_files:
        print("No raw file found. Run `python -m src.ingest` first.")
    else:
        cleaned = clean_raw(monthly_files[-1])
        print(cleaned.head().to_string())
