"""MyKos Tracker — main entry point.

Running this file executes the whole pipeline end to end:

    ingest -> clean -> store -> report -> log

    python pipeline.py            # process the latest published month
    python pipeline.py --backfill 3   # load the last 3 months (first-time setup)

Every run is recorded in the pipeline_runs table, success or failure, so the
report can always show what happened last.
"""

import argparse
import time
import traceback
from datetime import date

import config
from src import ingest, clean, store, report


def run_once(backfill=0):
    """Run the full pipeline a single time.

    Args:
        backfill: If greater than zero, ingest that many months of history
            instead of just the latest month. Use it once when setting up.

    Returns:
        Path to the generated report.

    Raises:
        Exception: Re-raises whatever failed after logging it as a failed run,
            so a scheduler or CI step sees a non-zero exit.
    """
    config.ensure_directories()
    store.init_db()

    started = time.perf_counter()
    print(f"[pipeline] Starting MyKos Tracker pipeline — {date.today()}")

    total_inserted = 0
    total_skipped = 0
    try:
        if backfill and backfill > 0:
            raw_paths = ingest.download_recent(backfill)
        else:
            raw_paths = [ingest.download_latest()]

        for raw_path in raw_paths:
            cleaned = clean.clean_raw(raw_path)
            result = store.insert_prices(cleaned)
            total_inserted += result["inserted"]
            total_skipped += result["skipped"]
            print(
                f"[store]    Inserted: {result['inserted']:,} | "
                f"Skipped (duplicates): {result['skipped']:,}"
            )

        report_path = report.generate_report()
        store.log_run(
            config.DB_PATH,
            status="success",
            rows_inserted=total_inserted,
            rows_skipped=total_skipped,
            report_path=report_path,
        )

        elapsed = time.perf_counter() - started
        print(
            f"[pipeline] Done. Inserted {total_inserted:,} new rows "
            f"({total_skipped:,} duplicates skipped). Total time: {elapsed:.1f}s"
        )
        return report_path

    except Exception as error:  # noqa: BLE001 - we log then re-raise
        store.log_run(
            config.DB_PATH,
            status="failed",
            rows_inserted=total_inserted,
            rows_skipped=total_skipped,
            error_message=str(error),
        )
        print(f"[pipeline] FAILED: {error}")
        traceback.print_exc()
        raise


def _parse_args():
    parser = argparse.ArgumentParser(description="Run the MyKos Tracker pipeline.")
    parser.add_argument(
        "--backfill",
        type=int,
        default=0,
        metavar="N",
        help="Load the last N months of history (use once on first setup).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    run_once(backfill=args.backfill)
