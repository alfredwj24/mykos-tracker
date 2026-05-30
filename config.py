"""Central configuration for MyKos Tracker.

Every path, URL and tunable constant the pipeline needs lives here so the rest
of the codebase never hardcodes a string. If you want to track a different item,
add another state, or point the ingest step at a mirror of the data, this is the
only file you should have to touch.
"""

from pathlib import Path

# --------------------------------------------------------------------------- #
# Filesystem layout
# --------------------------------------------------------------------------- #
# Resolve everything relative to this file so the pipeline runs the same way no
# matter which directory you launch it from.
BASE_DIR = Path(__file__).resolve().parent

DATA_DIR = BASE_DIR / "data"
RAW_DATA_DIR = DATA_DIR / "raw"              # untouched files as downloaded
PROCESSED_DATA_DIR = DATA_DIR / "processed"  # cleaned CSVs kept for inspection
DB_PATH = DATA_DIR / "mykos.db"              # the SQLite database (one file)

REPORTS_DIR = BASE_DIR / "reports" / "weekly"
TEMPLATES_DIR = BASE_DIR / "templates"
REPORT_TEMPLATE = "report_template.html"

# --------------------------------------------------------------------------- #
# Data source — DOSM PriceCatcher open data
# --------------------------------------------------------------------------- #
# The department publishes one Parquet file per month plus two small lookup
# tables (item and premise). Swapping in a mirror or a different source only
# means changing these constants and src/ingest.py.
DOSM_BASE_URL = "https://storage.data.gov.my/pricecatcher"
MONTHLY_FILE_TEMPLATE = "pricecatcher_{year:04d}-{month:02d}.parquet"
LOOKUP_ITEM_FILE = "lookup_item.parquet"
LOOKUP_PREMISE_FILE = "lookup_premise.parquet"

SOURCE_NAME = "dosm_pricecatcher"  # stored on every price row for provenance

# How many months back download_latest() will probe before giving up. Early in a
# new month the current file may not be published yet, so we fall back.
MAX_MONTH_LOOKBACK = 4

# --------------------------------------------------------------------------- #
# What we actually track
# --------------------------------------------------------------------------- #
# DOSM covers the whole country; this project narrows to four states that cover
# the Klang Valley, the north and the south.
TRACKED_STATES = [
    "Selangor",
    "W.P. Kuala Lumpur",
    "Johor",
    "Pulau Pinang",
]

# The five categories used to group items in the report. Keeping them as a fixed
# list means the report sections always appear in the same order.
CATEGORIES = ["staples", "protein", "cooking", "vegetables", "dairy"]

# Items to follow. DOSM stores hundreds of branded SKUs per product (there are a
# dozen kinds of rice alone), so instead of pinning an exact SKU that might be
# renamed, each entry is a search keyword. clean.py resolves the keyword to the
# single best-selling item in the official lookup table, which keeps the choice
# stable even when the catalogue is reshuffled.
#
# (keyword, category, english_label)
#   keyword        — case-insensitive substring matched against the DOSM item name
#   category       — one of CATEGORIES above
#   english_label  — friendlier name shown in the report (the raw names are Malay)
TRACKED_ITEMS = [
    ("BERAS SUPER", "staples", "White Rice (Super)"),
    ("TEPUNG GANDUM", "staples", "Wheat Flour"),
    ("GULA PUTIH", "staples", "White Sugar"),
    ("GARAM HALUS", "staples", "Fine Salt"),
    ("TELUR AYAM GRED A", "protein", "Chicken Eggs (Grade A)"),
    ("AYAM BERSIH - STANDARD", "protein", "Whole Chicken (standard)"),
    ("IKAN KEMBUNG", "protein", "Mackerel (Ikan Kembung)"),
    ("MINYAK MASAK", "cooking", "Cooking Oil (palm)"),
    ("MARJERIN", "cooking", "Margarine"),
    ("BAWANG BESAR", "vegetables", "Big Onion"),
    ("BAWANG PUTIH", "vegetables", "Garlic"),
    ("TOMATO", "vegetables", "Tomato"),
    ("KENTANG", "vegetables", "Potato"),
    ("BAYAM", "vegetables", "Spinach (Bayam)"),
    ("SUSU TEPUNG", "dairy", "Powdered Milk"),
    ("SUSU SEGAR DUTCH LADY", "dairy", "Fresh Milk"),
]

# Substrings that must never count as a match. "NESTUM" and "CERELAC" are infant
# cereals whose names contain "TEPUNG GANDUM" (wheat flour) / "BERAS" (rice) and
# would otherwise be mistaken for the staple itself.
ITEM_NAME_BLOCKLIST = ["NESTUM", "CERELAC"]

# --------------------------------------------------------------------------- #
# Cleaning rules
# --------------------------------------------------------------------------- #
# A price above this multiple of the item's own median is treated as a data
# entry error and dropped. 3x is deliberately loose — real groceries rarely
# triple in price, so anything past it is almost certainly a typo.
OUTLIER_MEDIAN_FACTOR = 3.0

# Fixed seed so any sampling or shuffling is reproducible run to run.
RANDOM_STATE = 42

# Number of weeks of history the report looks back over.
REPORT_WEEKS = 12


def ensure_directories():
    """Create the data and report folders if they do not already exist.

    Called at the start of the pipeline so a fresh checkout works without the
    user having to create empty directories by hand.
    """
    for directory in (RAW_DATA_DIR, PROCESSED_DATA_DIR, REPORTS_DIR):
        directory.mkdir(parents=True, exist_ok=True)


if __name__ == "__main__":
    # Quick sanity check: print the resolved configuration.
    ensure_directories()
    print("MyKos Tracker configuration")
    print(f"  database     : {DB_PATH}")
    print(f"  raw data     : {RAW_DATA_DIR}")
    print(f"  reports      : {REPORTS_DIR}")
    print(f"  data source  : {DOSM_BASE_URL}")
    print(f"  states       : {', '.join(TRACKED_STATES)}")
    print(f"  items tracked: {len(TRACKED_ITEMS)} across {len(CATEGORIES)} categories")
