# MyKos Tracker — Technical Specification

Internal engineering reference for the pipeline: what each piece does, how the
data flows, and the trade-offs behind the design. The portfolio-facing summary
lives in [README.md](README.md).

---

## 1. Project overview

MyKos Tracker is an automated weekly data pipeline. It downloads Malaysian
grocery prices from the government open-data portal, cleans them, stores them in
a SQLite database, and produces a self-contained HTML report showing how prices
moved week over week — with no manual steps after the initial setup.

**Problem it solves.** Staple prices in Malaysia (rice, eggs, cooking oil,
vegetables) drift constantly, but there is no easy way for an ordinary household
to see which items got more expensive this week. This pipeline answers that
automatically.

**Who it is for.** Built as the third project in my data/ML portfolio. It is the
data-engineering counterpart to my two MakanPredict projects (see section 11).

**Current dataset** (from the live run committed in `reports/weekly/`):

| Metric | Value |
|---|---|
| Price records in DB | 315,131 |
| Weeks of data | 17 |
| Items tracked | 16 |
| States covered | 4 (Selangor, W.P. Kuala Lumpur, Johor, Pulau Pinang) |
| Premises seen | 691 |
| Date range | 2026-02-03 → 2026-05-29 |
| Full pipeline runtime | ~5 s (4-month backfill) |
| Tests | 20 passing |

The 16 tracked items, resolved from the DOSM catalogue, are: white rice, wheat
flour, white sugar and fine salt (staples); chicken eggs, whole chicken and
mackerel (protein); cooking oil and margarine (cooking); big onion, garlic,
tomato, potato and spinach (vegetables); powdered milk and fresh milk (dairy).

---

## 2. Project structure

```
mykos-tracker/
├── TECHNICAL_SPEC.md          this file
├── README.md                  portfolio-facing overview
├── requirements.txt           runtime + test dependencies
├── .gitignore
├── config.py                  every path, URL and constant in one place
├── conftest.py                puts the project root on the test import path
├── data/
│   ├── raw/                    downloaded Parquet files (gitignored)
│   ├── processed/             cleaned CSVs kept for inspection (gitignored)
│   └── mykos.db               SQLite database (gitignored, built by the pipeline)
├── src/
│   ├── __init__.py
│   ├── ingest.py              stage 1 — download raw data from DOSM
│   ├── clean.py               stage 2 — validate and reshape the raw data
│   ├── store.py               stage 3 — write clean data into SQLite
│   ├── query.py               stage 4 — read data back out for the report
│   └── report.py              stage 5 — render the HTML report
├── templates/
│   └── report_template.html   Jinja2 template, inline CSS only
├── reports/
│   └── weekly/                generated reports (one example committed)
├── pipeline.py                orchestrates the full run
├── scheduler.py               runs the pipeline every Sunday at 08:00
└── tests/
    ├── test_clean.py
    ├── test_store.py
    └── test_query.py
```

---

## 3. Database schema

Four tables. Items and premises are dimension tables; `prices` is the fact
table that references them; `pipeline_runs` is an audit log.

```sql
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
```

The `UNIQUE(item_id, premise_id, recorded_date)` constraint is the heart of the
idempotency story: combined with `INSERT OR IGNORE`, running the pipeline twice
in the same week inserts nothing the second time instead of duplicating rows.

Two non-essential indexes speed up the reporting queries as the table grows:

```sql
CREATE INDEX IF NOT EXISTS idx_prices_date ON prices(recorded_date);
CREATE INDEX IF NOT EXISTS idx_prices_item ON prices(item_id);
```

---

## 4. Data flow

```
        DOSM open data  (https://storage.data.gov.my/pricecatcher)
                 │
                 │  ingest.download_latest() / download_recent(n)
                 ▼
   data/raw/pricecatcher_YYYY-MM.parquet
   data/raw/lookup_item.parquet , lookup_premise.parquet
                 │
                 │  clean.clean_raw() → clean_frame()
                 │    • join price rows to item & premise lookups
                 │    • keep tracked items + tracked states
                 │    • drop missing / non-positive prices
                 │    • drop unparseable dates
                 │    • remove per-item outliers (> 3× median)
                 ▼
   clean DataFrame  ── also written to data/processed/*.csv
                 │
                 │  store.insert_prices()   (INSERT OR IGNORE, parameterised)
                 ▼
   data/mykos.db   ──  items · premises · prices · pipeline_runs
                 │
                 │  query.*  (weekly averages, week-over-week change,
                 │            state comparison, run history)
                 ▼
   report.generate_report()  →  matplotlib charts (base64) + Jinja2
                 ▼
   reports/weekly/report_YYYY-MM-DD.html   (single file, opens offline)
```

Each stage is independent and importable on its own, so a stage can be tested or
rerun without the others.

---

## 5. Configuration constants (`config.py`)

| Constant | Purpose |
|---|---|
| `BASE_DIR` | Project root, resolved from this file's location. |
| `DATA_DIR`, `RAW_DATA_DIR`, `PROCESSED_DATA_DIR` | Data folders (all `pathlib.Path`). |
| `DB_PATH` | Location of the SQLite file. |
| `REPORTS_DIR`, `TEMPLATES_DIR`, `REPORT_TEMPLATE` | Where reports go and which template renders them. |
| `DOSM_BASE_URL` | Open-data base URL — change this to point at a mirror. |
| `MONTHLY_FILE_TEMPLATE` | Filename pattern for a monthly file, e.g. `pricecatcher_2026-04.parquet`. |
| `LOOKUP_ITEM_FILE`, `LOOKUP_PREMISE_FILE` | Lookup table filenames. |
| `SOURCE_NAME` | Provenance string stored on every price row. |
| `MAX_MONTH_LOOKBACK` | How many months back `download_latest()` probes before giving up. |
| `TRACKED_STATES` | The four states the pipeline keeps. |
| `CATEGORIES` | Fixed category order for the report. |
| `TRACKED_ITEMS` | List of `(keyword, category, english_label)` — the items to follow. |
| `ITEM_NAME_BLOCKLIST` | Substrings that must never count as a match (e.g. infant cereals). |
| `OUTLIER_MEDIAN_FACTOR` | A price above this multiple of the item median is dropped (3.0). |
| `RANDOM_STATE` | Fixed seed (42) for any sampling. |
| `REPORT_WEEKS` | How many weeks of history the report covers (12). |

`ensure_directories()` creates the data and report folders so a fresh checkout
runs without manual `mkdir`.

---

## 6. Module reference

### `src/ingest.py`
- **`download_lookups(output_dir) -> (Path, Path)`** — download the item and
  premise lookup tables if absent; returns both paths.
- **`download_month(year, month, output_dir) -> Path`** — download one monthly
  file; skips the download if it already exists. Raises `RuntimeError` (with the
  HTTP status code) on a failed download.
- **`download_latest(output_dir) -> Path`** — find and download the most recent
  month that actually exists on the server, walking back up to
  `MAX_MONTH_LOOKBACK` months. Also fetches the lookups. Raises `RuntimeError`
  if nothing is found.
- **`download_recent(months, output_dir) -> list[Path]`** — download the last
  `months` available files, oldest first; used for the one-off backfill.

### `src/clean.py`
- **`resolve_tracked_items(item_lookup, price_frame=None) -> dict`** — map each
  tracked keyword to one concrete item, choosing the best-selling SKU when price
  data is supplied. Raises `ValueError` if a keyword matches no item.
- **`clean_frame(raw_prices, item_lookup, premise_lookup) -> DataFrame`** — the
  pure cleaning logic (joins, filters, outlier removal). Returns rows shaped to
  `OUTPUT_COLUMNS`. This is what the unit tests target.
- **`clean_raw(filepath) -> DataFrame`** — load a monthly Parquet file plus the
  lookups and run `clean_frame`; also writes a CSV copy to `data/processed/`.
  Raises `FileNotFoundError` if the file or a lookup is missing.

### `src/store.py`
- **`init_db(db_path) -> None`** — create all four tables (and indexes) if
  absent; safe to call repeatedly.
- **`insert_prices(df, db_path) -> {"inserted", "skipped"}`** — upsert the items
  and premises, then insert the price rows with `INSERT OR IGNORE` inside one
  transaction. Returns how many rows were new vs duplicates.
- **`log_run(db_path, status, rows_inserted, rows_skipped, error_message, report_path) -> None`**
  — write one row to `pipeline_runs`.

### `src/query.py`
All functions take `db_path` first and return a DataFrame.
- **`get_weekly_averages(db_path, weeks)`** — `item_name, week_start, avg_price_rm`.
- **`get_price_changes(db_path)`** — `item_name, prev_week_avg, curr_week_avg,
  change_rm, change_pct`, sorted by `change_pct` descending.
- **`get_state_comparison(db_path)`** — `item_name, state, avg_price_rm` for the
  current week.
- **`get_pipeline_history(db_path, n)`** — last `n` rows of `pipeline_runs`.
- **`get_summary_stats(db_path)`** — headline counts for the report header.

### `src/report.py`
- **`generate_report(db_path, output_dir) -> Path`** — pull every query, render a
  trend chart per item as a base64 PNG, render the Jinja2 template, and write the
  HTML file. Returns its path.

---

## 7. Pipeline execution sequence (`pipeline.py`)

1. `config.ensure_directories()` and `store.init_db()`.
2. Ingest: `download_recent(N)` for a backfill, else `download_latest()`.
3. For each downloaded month: `clean.clean_raw()` then `store.insert_prices()`,
   accumulating the inserted / skipped counts.
4. `report.generate_report()`.
5. `store.log_run("success", ...)` — or `log_run("failed", error_message=...)`
   inside the `except` block, after which the error is re-raised so a scheduler
   or CI step sees a non-zero exit.
6. Print a one-line summary with the row counts and elapsed time.

---

## 8. SQL query explanations

- **`get_weekly_averages`** — groups daily rows by item and by ISO week
  (`strftime('%Y-%W', recorded_date)`) and takes `AVG(price_rm)`. A subquery on
  `MAX(recorded_date)` plus `date(..., '-N days')` keeps only the recent window.
  *Concepts: JOIN, GROUP BY, AVG, scalar subquery, date arithmetic.*
- **`get_price_changes`** — a CTE builds the weekly averages; a second CTE numbers
  each item's weeks newest-first with `ROW_NUMBER() OVER (PARTITION BY item_name
  ORDER BY week_label DESC)`; the final query self-joins recency 1 against
  recency 2 to line up this week with last week. *Concepts: CTE, window function,
  self-join, computed columns.*
- **`get_state_comparison`** — filters to the latest ISO week with a subquery,
  then `GROUP BY item_name, state`. *Concepts: JOIN across three tables, GROUP BY,
  scalar subquery.*
- **`get_pipeline_history`** — `ORDER BY run_at DESC LIMIT ?`. *Concepts: ORDER
  BY, LIMIT, parameter binding.*
- **`get_summary_stats`** — `COUNT(*)` and `COUNT(DISTINCT ...)` for the header.

Every query uses `?` placeholders; no SQL is ever built with string formatting.

---

## 9. How to run

```bash
pip install -r requirements.txt

# First-time setup: load several months so there is a trend to show.
python pipeline.py --backfill 4

# Routine weekly run (latest published month only).
python pipeline.py

# Run automatically every Sunday 08:00 (leave it running).
python scheduler.py

# Tests.
pytest tests/ -v
```

Individual stages can also be run directly, e.g. `python -m src.ingest` or
`python -m src.clean`.

---

## 10. Known limitations and how I would fix them

- **`schedule` only fires while the process is alive.** A laptop that is asleep
  on Sunday misses the run. *Fix:* a real cron entry or a systemd timer / Task
  Scheduler job calling `python pipeline.py`.
- **Full reload, not incremental.** Each run re-cleans a whole month. It is fast
  enough today (seconds) but wasteful at scale. *Fix:* track the last processed
  date and only clean newer rows.
- **One SKU per item.** Tracking a single representative SKU per staple hides
  variation between brands. *Fix:* track a small basket per category and report
  the median.
- **Single-writer database.** SQLite is perfect for one scheduled writer; it is
  not built for concurrent writers. *Fix:* move to PostgreSQL if the pipeline
  ever runs in parallel.
- **Outlier rule is simple.** A flat 3× median catches typos but not subtle
  errors. *Fix:* a proper IQR fence per item, or a rolling z-score.

---

## 11. Connection to Projects 1 and 2

- **Project 1 — MakanPredict**: an ML classifier predicting hawker-meal price
  tiers.
- **Project 2 — MakanPredict API**: a FastAPI service serving that model.

Building this pipeline gave me the concrete feel for Malaysian food pricing that
those projects assumed: how prices vary by state and by category, and how noisy
raw retail data is before cleaning. That intuition is exactly what drove two of
the features in MakanPredict — `city_tier` (prices cluster by where you are) and
`price_vs_category_median` (an item is best understood relative to its category).
Project 3 is the upstream data work that the modelling in Projects 1 and 2 takes
for granted.

---

## 12. Interview talking points

1. **What is a data pipeline and how is this one structured?** Four independent
   stages — ingest, clean, store, report — each a module with a clear input and
   output, wired together by `pipeline.py`. Independence means any stage can be
   tested or rerun alone.
2. **Why SQLite over a spreadsheet or CSV?** It is queryable with real SQL,
   enforces types and constraints, dedupes with a UNIQUE constraint, scales to
   millions of rows, and the SQL transfers directly to PostgreSQL/MySQL later —
   all from a single file with no server.
3. **What is the UNIQUE constraint doing?** It makes inserts idempotent. With
   `INSERT OR IGNORE`, rerunning the pipeline in the same week is a no-op instead
   of a crash or duplicate data.
4. **How did you handle outliers?** Per item, I drop any price above 3× that
   item's median (a data-entry safeguard) and log how many were removed each run.
5. **How would you scale this to hourly?** Replace `schedule` with cron/Airflow,
   switch from full reload to incremental loading, and move to PostgreSQL for
   concurrent writes.
6. **How does this connect to your ML work?** It produced the pricing intuition
   behind the `city_tier` and `price_vs_category_median` features in MakanPredict.

---

## Design decisions

Choices made where the brief left room, and why:

- **Parquet, not CSV.** DOSM offers both; Parquet is ~10× smaller and carries
  types, so downloads and reads are faster. The cost is one dependency
  (`pyarrow`), which pandas uses under the hood.
- **Keyword item resolution.** The real data is normalised (codes + lookup
  tables) and lists many branded SKUs per staple. Rather than pin a fragile exact
  name, `config.TRACKED_ITEMS` stores a keyword and `clean.py` resolves it to the
  best-selling matching SKU. Robust to catalogue churn, and the chosen names are
  always real. (DOSM does not actively price-track tinned condensed/evaporated
  milk, so the two dairy items resolve to powdered and fresh milk.)
- **Daily source, weekly report.** PriceCatcher publishes daily prices; the
  queries aggregate them to ISO weeks for the report.
- **Premise dedup by attributes.** The `premises` table has no natural key, so
  new premises are deduped on `(name, type, state, district)` before insert.
- **Base64-embedded charts.** Charts are inlined into the HTML so the report is a
  single file that opens offline — easy to email or commit.
- **`--backfill` flag.** A routine run only needs the latest month, but a fresh
  database needs history to show a trend, so the backfill is an explicit one-off.
