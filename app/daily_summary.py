"""
Daily Summary Generator

Aggregates the day's events from PostgreSQL and writes a human-readable
summary to the daily_summaries table. Designed to be run once per day
(e.g. via cron or docker exec at 20:00 as configured in config.yaml).

Usage:
    uv run python app/daily_summary.py            # summarises today
    uv run python app/daily_summary.py 2026-03-24  # summarise a specific date
"""

import logging
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

# Ensure app/ is in sys.path when run from the project root
_app_dir = str(Path(__file__).parent)
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)

from services.database import get_db  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def generate_summary(target_date: date) -> str:
    """Build a readable daily summary string from the day's events."""
    db = get_db()
    events = db.get_events_by_date(target_date)

    if not events:
        return f"No activity recorded on {target_date}."

    # Aggregate counts and total duration per event type
    counts: dict[str, int] = defaultdict(int)
    durations: dict[str, float] = defaultdict(float)
    for ev in events:
        etype = ev.get("event_type", "unknown")
        counts[etype] += 1
        durations[etype] += ev.get("duration_seconds") or 0.0

    total = sum(counts.values())
    lines = [f"**Daily Summary for {target_date}** — {total} event(s) recorded.\n"]

    for etype, count in sorted(counts.items(), key=lambda x: -x[1]):
        dur = durations[etype]
        if dur > 0:
            mins = int(dur // 60)
            secs = int(dur % 60)
            dur_str = f" (~{mins}m {secs}s total)" if mins else f" (~{secs}s total)"
        else:
            dur_str = ""
        lines.append(f"- **{etype.replace('_', ' ').title()}**: {count}x{dur_str}")

    # Highlight any alerts fired that day
    try:
        with db.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT alert_type, priority, COUNT(*) as n
                    FROM alerts
                    WHERE DATE(timestamp) = %s
                    GROUP BY alert_type, priority
                    ORDER BY n DESC
                    """,
                    (target_date,),
                )
                alert_rows = cur.fetchall()
    except Exception as e:
        logger.warning("Could not fetch alerts for summary: %s", e)
        alert_rows = []

    if alert_rows:
        lines.append("\n**Alerts fired:**")
        for alert_type, priority, n in alert_rows:
            lines.append(f"- {alert_type.replace('_', ' ').title()} [{priority}]: {n}x")

    return "\n".join(lines)


def compute_activity_score(target_date: date) -> float:
    """
    Simple 0-100 activity score based on event count relative to a
    rolling 7-day average (capped at 100).
    """
    db = get_db()
    stats = db.get_activity_stats(days=7)

    daily_counts: dict[str, int] = defaultdict(int)
    for row in stats:
        d = row.get("date")
        if d:
            daily_counts[d.isoformat()] += row.get("count", 0)

    today_count = daily_counts.get(target_date.isoformat(), 0)
    past = {k: v for k, v in daily_counts.items() if k != target_date.isoformat()}
    avg = sum(past.values()) / len(past) if past else 0

    if avg == 0:
        return min(100.0, float(today_count) * 10)

    return min(100.0, (today_count / avg) * 50)


def run(target_date: date):
    """Generate and persist the daily summary for the given date."""
    logger.info("Generating daily summary for %s", target_date)

    summary = generate_summary(target_date)
    activity_score = compute_activity_score(target_date)

    db = get_db()
    row_id = db.upsert_daily_summary(
        target_date=target_date,
        summary=summary,
        activity_score=round(activity_score, 1),
        metadata={"generated_at": datetime.now().isoformat()},
    )

    logger.info(
        "Daily summary saved (id=%s, score=%.1f):\n%s",
        row_id,
        activity_score,
        summary,
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        try:
            target = date.fromisoformat(sys.argv[1])
        except ValueError:
            print(f"Invalid date '{sys.argv[1]}'. Use YYYY-MM-DD format.")
            sys.exit(1)
    else:
        target = date.today()

    run(target)
