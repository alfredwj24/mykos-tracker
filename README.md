# MyKos Tracker

Every Sunday my mother asks the same question at the wet market: *did the price
of eggs go up again, or is it just me?* Nobody actually keeps a record, so the
answer is always a guess. MyKos Tracker keeps the record — it collects Malaysian
grocery prices on its own and produces a weekly report showing exactly which
staples got more expensive and which got cheaper.

It is an automated data pipeline: download official price data, clean it, store
it in SQLite, and render a self-contained HTML report — no manual steps after
setup.

---

## What a run looks like

```text
$ python pipeline.py --backfill 4
[pipeline] Starting MyKos Tracker pipeline — 2026-05-30
[ingest]   Downloaded: pricecatcher_2026-02.parquet (1.7 MB)
[ingest]   Downloaded: pricecatcher_2026-03.parquet (2.0 MB)
[ingest]   Downloaded: pricecatcher_2026-04.parquet (2.2 MB)
[ingest]   Downloaded: pricecatcher_2026-05.parquet (2.1 MB)
[clean]    Raw rows: 1,785,221 | Tracked items: 236,714 | In tracked states: 90,719
[clean]    Removed -> bad price: 0 | bad date: 0 | outliers: 120
[clean]    Clean rows out: 90,599
[store]    Inserted: 90,599 | Skipped (duplicates): 0
[report]   Report saved: reports/weekly/report_2026-05-30.html
[pipeline] Done. Inserted 315,131 new rows (0 duplicates skipped). Total time: 5.3s
```

(The four months are ingested and cleaned in turn; the April block is shown
above.) The report opens in any browser with no internet connection — the charts
are embedded in the file. A committed example lives in
[`reports/weekly/`](reports/weekly/).

## What the report shows

The top section ranks every item by its week-over-week move. From the committed
run (week ending 2026-05-29):

| Item | Last week (RM) | This week (RM) | Change |
|---|---:|---:|---:|
| Chicken Eggs (Grade A) | 12.56 | 13.12 | **+4.4%** |
| Fresh Milk | 8.56 | 8.81 | **+2.9%** |
| Tomato | 5.64 | 5.80 | +2.8% |
| White Rice (Super) | 37.26 | 36.68 | −1.6% |
| Fine Salt | 0.98 | 0.82 | −16.7% |

Below that: a price-trend chart per item over the last 12 weeks, and a table
showing which of the four states is cheapest and dearest for each staple.

---

## Results

| Metric | Value |
|---|---|
| Price records in the database | 315,131 |
| Weeks of data | 17 |
| Items tracked | 16 (across staples, protein, cooking, vegetables, dairy) |
| States covered | 4 — Selangor, Kuala Lumpur, Johor, Penang |
| Premises seen | 691 |
| Date range | 3 Feb 2026 → 29 May 2026 |
| Pipeline runtime | ~5 s for a 4-month backfill |
| Tests | 20 passing |

---

## Architecture

```
   DOSM open data  →  ingest  →  clean  →  store (SQLite)  →  query  →  report (HTML)
   storage.data.gov.my   download   join + filter    items/premises/   weekly    charts +
                         Parquet    + outliers       prices            rollups   tables
```

Four independent stages, one Python module each. Any stage can be run on its own
(`python -m src.clean`) or swapped out without touching the others — the data
source, for instance, is isolated entirely inside `src/ingest.py`.

---

## Quick start

```bash
# 1. install
pip install -r requirements.txt

# 2. build the database with a few months of history, then a report
python pipeline.py --backfill 4

# 3. open the report
open reports/weekly/report_*.html      # macOS  (use xdg-open on Linux)
```

After that, `python pipeline.py` on its own pulls the latest month, or run
`python scheduler.py` to have it fire every Sunday at 08:00.

---

## Data

The source is the **DOSM PriceCatcher** dataset published by the Department of
Statistics Malaysia at <https://open.dosm.gov.my/data-catalogue/pricecatcher>.
It records daily retail prices for hundreds of items across every state, free to
use under the official open-data terms.

I use the open data rather than scraping a retailer's site: a scraper breaks the
moment the HTML changes, while the open data is stable, documented, and legal to
redistribute. The raw files are normalised — price rows carry item and premise
*codes*, which the clean stage joins to two lookup tables to recover names,
units, states and districts.

---

## Database

SQLite, four tables: `items` and `premises` (dimensions), `prices` (the fact
table), and `pipeline_runs` (an audit log). Full schema in
[TECHNICAL_SPEC.md](TECHNICAL_SPEC.md).

A few queries you can run yourself against `data/mykos.db`:

```sql
-- Average price of each item this month
SELECT i.item_name, ROUND(AVG(p.price_rm), 2) AS avg_rm
FROM prices p JOIN items i ON i.item_id = p.item_id
GROUP BY i.item_name
ORDER BY avg_rm DESC;

-- Cheapest state for cooking oil right now
SELECT pr.state, ROUND(AVG(p.price_rm), 2) AS avg_rm
FROM prices p
JOIN items i    ON i.item_id = p.item_id
JOIN premises pr ON pr.premise_id = p.premise_id
WHERE i.item_name LIKE '%MINYAK MASAK%'
GROUP BY pr.state
ORDER BY avg_rm ASC;

-- How many price points were collected each week
SELECT strftime('%Y-W%W', recorded_date) AS week, COUNT(*) AS rows
FROM prices
GROUP BY week
ORDER BY week;
```

---

## Tests

```bash
pytest tests/ -v
```

20 tests covering the cleaning rules (missing/negative prices, item and state
filters, outlier removal, output shape), the storage layer (table creation,
idempotent inserts, duplicate handling, run logging), and the reporting queries
(weekly averages, week-over-week ordering, state breakdown, run history).

---

## Known limitations

These are deliberate trade-offs for a single-user desktop project, with the path
to fixing each:

- **The scheduler only runs while the process is alive** — a sleeping laptop
  misses Sunday. A cron job or systemd timer removes that dependency.
- **Each run reloads a whole month** rather than only new rows. It is fast enough
  now; incremental loading is the fix at scale.
- **One representative SKU per staple.** Tracking a small basket per category and
  reporting the median would capture brand variation.
- **SQLite is single-writer.** Ideal for one scheduled job; PostgreSQL is the
  move if the pipeline ever runs concurrently.

---

## Portfolio context

Third of three projects:

1. **MakanPredict** — an ML classifier for hawker-meal price tiers.
2. **MakanPredict API** — a FastAPI service serving that model.
3. **MyKos Tracker** *(this project)* — the data-engineering groundwork.

Cleaning months of real Malaysian price data is what gave me the intuition the
modelling projects assumed: how prices cluster by location and category. That
fed two MakanPredict features directly — `city_tier` and
`price_vs_category_median`.

---

*Data © Department of Statistics Malaysia (DOSM) PriceCatcher, used under the
official open-data licence.*
