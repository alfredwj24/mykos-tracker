"""Run the pipeline automatically once a week.

This keeps a small foreground process alive that wakes the pipeline every Sunday
at 08:00. It is deliberately the simplest thing that works: for a single-user
desktop project a cron-style library beats standing up a real scheduler.

    python scheduler.py

Leave it running (or start it at login) and the weekly report takes care of
itself. Stop it with Ctrl-C.
"""

import time

try:
    import schedule
except ImportError:  # pragma: no cover - clearer message than a raw traceback
    raise SystemExit(
        "The 'schedule' package is not installed. Run: pip install -r requirements.txt"
    )

import pipeline

RUN_DAY = "sunday"
RUN_TIME = "08:00"
POLL_SECONDS = 30  # how often we check whether it is time to run


def _job():
    """Wrapper so one bad week does not kill the scheduler."""
    try:
        pipeline.run_once()
    except Exception as error:  # noqa: BLE001 - keep the loop alive
        print(f"[scheduler] Run failed, will try again next week: {error}")


def main():
    # schedule.every().sunday.at("08:00"); RUN_DAY/RUN_TIME keep it configurable.
    getattr(schedule.every(), RUN_DAY).at(RUN_TIME).do(_job)

    next_run = schedule.next_run()
    print("[scheduler] MyKos Tracker scheduler started.")
    print(f"[scheduler] Pipeline will run every {RUN_DAY.title()} at {RUN_TIME}.")
    print(f"[scheduler] Next run: {next_run}")
    print("[scheduler] Press Ctrl-C to stop.")

    while True:
        schedule.run_pending()
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[scheduler] Stopped.")
