"""Stage 1 - download raw price data from DOSM PriceCatcher.

DOSM publishes the data as monthly Parquet files at a predictable URL, so there
is no scraping involved: we just request the file for a given month. The two
lookup tables (item and premise) are downloaded once and reused.

Keeping all of the "where does the data come from" logic in this one module is
deliberate. If the open-data URL ever moves, or you want to read from a local
mirror instead, this is the only file that changes.
"""

from datetime import date
from pathlib import Path

import requests

import config


# A real browser-ish user agent. The open-data CDN occasionally refuses the
# default requests agent, and a descriptive one is polite anyway.
_HEADERS = {"User-Agent": "MyKosTracker/1.0 (portfolio data pipeline)"}
_TIMEOUT = 120  # seconds; the monthly files are a few MB


def _download_file(url, destination):
    """Stream a single file from ``url`` to ``destination``.

    Args:
        url: Full URL of the file to fetch.
        destination: Path to write the bytes to.

    Returns:
        The destination Path.

    Raises:
        RuntimeError: If the server responds with a non-200 status. The HTTP
            status code is included so failures are easy to diagnose.
    """
    response = requests.get(url, headers=_HEADERS, timeout=_TIMEOUT, stream=True)
    if response.status_code != 200:
        raise RuntimeError(
            f"Download failed for {url} - HTTP {response.status_code}. "
            "The file may not be published yet or the URL has changed."
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    with open(destination, "wb") as handle:
        for chunk in response.iter_content(chunk_size=8192):
            handle.write(chunk)
    return destination


def _file_exists_remotely(url):
    """Return True if a HEAD request for ``url`` comes back 200."""
    try:
        response = requests.head(url, headers=_HEADERS, timeout=30)
        return response.status_code == 200
    except requests.RequestException:
        return False


def download_lookups(output_dir=config.RAW_DATA_DIR):
    """Download the item and premise lookup tables if they are not already local.

    These two tables almost never change, so once they are on disk we keep them.

    Args:
        output_dir: Directory to store the lookup files in.

    Returns:
        Tuple of (item_lookup_path, premise_lookup_path).
    """
    output_dir = Path(output_dir)
    paths = []
    for filename in (config.LOOKUP_ITEM_FILE, config.LOOKUP_PREMISE_FILE):
        destination = output_dir / filename
        if destination.exists():
            print(f"[ingest]   Lookup already present: {filename}")
        else:
            url = f"{config.DOSM_BASE_URL}/{filename}"
            _download_file(url, destination)
            print(f"[ingest]   Downloaded lookup: {filename}")
        paths.append(destination)
    return tuple(paths)


def download_month(year, month, output_dir=config.RAW_DATA_DIR):
    """Download the PriceCatcher file for a specific month.

    Args:
        year: Four digit year, e.g. 2026.
        month: Month number 1-12.
        output_dir: Directory to save the file in.

    Returns:
        Path to the downloaded (or already cached) monthly file.

    Raises:
        RuntimeError: If the download fails.
    """
    output_dir = Path(output_dir)
    filename = config.MONTHLY_FILE_TEMPLATE.format(year=year, month=month)
    destination = output_dir / filename

    if destination.exists():
        print(f"[ingest]   Already exists, skipping download: {filename}")
        return destination

    url = f"{config.DOSM_BASE_URL}/{filename}"
    _download_file(url, destination)
    size_mb = destination.stat().st_size / (1024 * 1024)
    print(f"[ingest]   Downloaded: {filename} ({size_mb:.1f} MB)")
    return destination


def _recent_months(count, today=None):
    """Yield (year, month) pairs for the last ``count`` months, newest first."""
    today = today or date.today()
    year, month = today.year, today.month
    for _ in range(count):
        yield year, month
        month -= 1
        if month == 0:
            month = 12
            year -= 1


def download_latest(output_dir=config.RAW_DATA_DIR):
    """Download the most recent monthly file that actually exists on the server.

    Early in a new month the current file has not been published yet, so we walk
    backwards until we find one that is available. The lookup tables are fetched
    at the same time because clean.py needs them.

    Args:
        output_dir: Directory to save the files in.

    Returns:
        Path to the latest monthly price file.

    Raises:
        RuntimeError: If no file is found within the lookback window.
    """
    download_lookups(output_dir)

    for year, month in _recent_months(config.MAX_MONTH_LOOKBACK):
        filename = config.MONTHLY_FILE_TEMPLATE.format(year=year, month=month)
        destination = Path(output_dir) / filename
        if destination.exists():
            print(f"[ingest]   Already exists, skipping download: {filename}")
            return destination
        if _file_exists_remotely(f"{config.DOSM_BASE_URL}/{filename}"):
            return download_month(year, month, output_dir)

    raise RuntimeError(
        f"No PriceCatcher file found in the last {config.MAX_MONTH_LOOKBACK} months. "
        "Check your internet connection or the DOSM base URL in config.py."
    )


def download_recent(months, output_dir=config.RAW_DATA_DIR):
    """Download the last ``months`` available monthly files, oldest first.

    Used for the one-off historical backfill so the database starts with enough
    weeks to draw a trend. Months that are not published yet are skipped rather
    than treated as an error.

    Args:
        months: How many months of history to fetch.
        output_dir: Directory to save the files in.

    Returns:
        List of Paths to the downloaded monthly files, oldest first.
    """
    download_lookups(output_dir)
    paths = []
    # Probe a slightly wider window than requested so a missing current month
    # does not cost us one of the months we actually wanted.
    for year, month in _recent_months(months + config.MAX_MONTH_LOOKBACK):
        if len(paths) >= months:
            break
        filename = config.MONTHLY_FILE_TEMPLATE.format(year=year, month=month)
        destination = Path(output_dir) / filename
        if destination.exists():
            print(f"[ingest]   Already exists, skipping download: {filename}")
            paths.append(destination)
        elif _file_exists_remotely(f"{config.DOSM_BASE_URL}/{filename}"):
            paths.append(download_month(year, month, output_dir))
    return list(reversed(paths))


if __name__ == "__main__":
    config.ensure_directories()
    path = download_latest()
    print(f"[ingest]   Latest file ready at: {path}")
