"""Stage 5 - turn the stored data into a self-contained HTML report.

The report is a single HTML file with the trend charts embedded as base64 PNGs.
That means it opens correctly with no internet connection and no sidecar image
files - you can email it or commit it and it just works.
"""

import base64
import io
from datetime import date
from pathlib import Path

import matplotlib

# Use the non-interactive backend so charts render with no display attached
# (important for the scheduler, which runs headless).
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402  (must come after backend is set)
from jinja2 import Environment, FileSystemLoader, select_autoescape  # noqa: E402

import config  # noqa: E402
from src import query  # noqa: E402

# Brand-ish palette kept deliberately small and readable.
_LINE_COLOR = "#1f6feb"
_GRID_COLOR = "#e4e8ee"

# Map the raw DOSM item name back to the friendlier English label from config.
_LABELS = {
    keyword: label for keyword, _category, label in config.TRACKED_ITEMS
}


def _english_label(item_name):
    """Best-effort friendly label for a stored (Malay) item name."""
    for keyword, label in _LABELS.items():
        if keyword.upper() in item_name.upper():
            return label
    return item_name


def _chart_data_uri(item_name, weekly):
    """Render one item's weekly trend to a base64 PNG data URI.

    Args:
        item_name: The stored item name to chart.
        weekly: DataFrame from query.get_weekly_averages.

    Returns:
        A ``data:image/png;base64,...`` string, or ``None`` if there is not
        enough data to draw a line.
    """
    series = weekly[weekly["item_name"] == item_name]
    if len(series) < 2:
        return None

    fig, ax = plt.subplots(figsize=(6.0, 2.6), dpi=110)
    ax.plot(
        series["week_start"],
        series["avg_price_rm"],
        marker="o",
        markersize=4,
        linewidth=2,
        color=_LINE_COLOR,
    )
    ax.set_title(_english_label(item_name), fontsize=11, loc="left")
    ax.set_ylabel("RM", fontsize=9)
    ax.grid(True, color=_GRID_COLOR, linewidth=0.8)
    ax.tick_params(axis="x", labelrotation=45, labelsize=7)
    ax.tick_params(axis="y", labelsize=8)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    fig.tight_layout()

    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", bbox_inches="tight")
    plt.close(fig)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _build_charts(weekly):
    """Build a chart for every tracked item that has data, preserving order."""
    charts = []
    for item_name in weekly["item_name"].drop_duplicates():
        uri = _chart_data_uri(item_name, weekly)
        if uri:
            charts.append({"label": _english_label(item_name), "image": uri})
    return charts


def _state_comparison_pivot(state_df):
    """Reshape the long state-comparison frame into a per-item table.

    Returns a list of dicts: one row per item with a price per state plus which
    state is cheapest and which is dearest.
    """
    if state_df.empty:
        return []

    rows = []
    pivot = state_df.pivot_table(
        index="item_name", columns="state", values="avg_price_rm"
    )
    for item_name, prices in pivot.iterrows():
        present = prices.dropna()
        if present.empty:
            continue
        rows.append(
            {
                "label": _english_label(item_name),
                "prices": {state: present.get(state) for state in config.TRACKED_STATES},
                "cheapest": present.idxmin(),
                "dearest": present.idxmax(),
            }
        )
    return rows


def _classify_change(change_pct):
    """Tag a percentage change so the template can colour the row."""
    if change_pct is None:
        return "stable"
    if change_pct > 0.5:
        return "up"
    if change_pct < -0.5:
        return "down"
    return "stable"


def generate_report(db_path=config.DB_PATH, output_dir=config.REPORTS_DIR):
    """Generate the weekly HTML report from the current database contents.

    Args:
        db_path: Path to the database to read.
        output_dir: Directory the report is written to.

    Returns:
        Path to the written HTML file.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    stats = query.get_summary_stats(db_path)
    changes = query.get_price_changes(db_path)
    weekly = get_weekly_for_report(db_path)
    states = query.get_state_comparison(db_path)
    history = query.get_pipeline_history(db_path, n=5)

    # Decorate the price-change rows for the template.
    change_rows = []
    for row in changes.itertuples(index=False):
        change_rows.append(
            {
                "label": _english_label(row.item_name),
                "prev": row.prev_week_avg,
                "curr": row.curr_week_avg,
                "change_rm": row.change_rm,
                "change_pct": row.change_pct,
                "direction": _classify_change(row.change_pct),
            }
        )

    last_status = history.iloc[0]["status"] if not history.empty else "n/a"
    context = {
        "generated_on": date.today().strftime("%d %B %Y"),
        "stats": stats,
        "last_status": last_status,
        "states": config.TRACKED_STATES,
        "change_rows": change_rows,
        "charts": _build_charts(weekly),
        "state_rows": _state_comparison_pivot(states),
        "history": history.to_dict("records"),
    }

    environment = Environment(
        loader=FileSystemLoader(str(config.TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
    )
    template = environment.get_template(config.REPORT_TEMPLATE)
    html = template.render(**context)

    output_path = output_dir / f"report_{date.today():%Y-%m-%d}.html"
    output_path.write_text(html, encoding="utf-8")
    print(f"[report]   Report saved: {output_path}")
    return output_path


def get_weekly_for_report(db_path=config.DB_PATH):
    """Weekly averages across the report window (thin wrapper for clarity)."""
    return query.get_weekly_averages(db_path, weeks=config.REPORT_WEEKS)


if __name__ == "__main__":
    config.ensure_directories()
    path = generate_report()
    print(f"[report]   Open it in a browser: {path}")
