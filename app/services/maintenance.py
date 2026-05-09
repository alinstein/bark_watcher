"""
Maintenance Service

Periodic housekeeping tasks:
  1. Purge old DB rows (events, alerts, daily_summaries) older than N days.
  2. Delete orphaned Frigate media (snapshots + recordings) for purged events.
  3. Compress media files (images → WebP, videos → re-encode with H.265/CRF)
     inside a configurable storage directory.

Designed to be run on a cron schedule via `scripts/maintenance_cron.py`.
"""

import logging
import os
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import psycopg2

logger = logging.getLogger(__name__)

# ── Defaults (all overridable via env) ────────────────────────────────

RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "30"))
COMPRESS_MEDIA_DIR = os.getenv("COMPRESS_MEDIA_DIR", "./storage/frigate")
COMPRESS_IMAGE_QUALITY = int(os.getenv("COMPRESS_IMAGE_QUALITY", "80"))
COMPRESS_VIDEO_CRF = int(os.getenv("COMPRESS_VIDEO_CRF", "28"))

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mkv", ".mov", ".ts"}


# ── 1. Database purge ─────────────────────────────────────────────────


def purge_old_records(
    database_url: Optional[str] = None,
    retention_days: int = RETENTION_DAYS,
    dry_run: bool = False,
) -> dict:
    """
    Delete events, alerts, and daily_summaries older than *retention_days*.

    Alerts cascade-delete via the FK on events.  Daily summaries are purged
    independently.

    Returns a dict with counts of deleted rows per table.
    """
    if database_url is None:
        database_url = os.getenv(
            "DATABASE_URL",
            "postgresql://barkwatcher:changeme@localhost:5432/barkwatcher",
        )

    cutoff = datetime.now() - timedelta(days=retention_days)
    logger.info(
        "Purging records older than %s (%d days) dry_run=%s",
        cutoff.date(),
        retention_days,
        dry_run,
    )

    conn = psycopg2.connect(database_url)
    try:
        with conn.cursor() as cur:
            # Collect frigate_ids before deletion so we can clean Frigate media
            cur.execute(
                """
                SELECT metadata->>'frigate_id' AS fid
                FROM events
                WHERE timestamp < %s
                  AND metadata->>'frigate_id' IS NOT NULL
                """,
                (cutoff,),
            )
            frigate_ids = [row[0] for row in cur.fetchall()]

            if dry_run:
                cur.execute(
                    "SELECT count(*) FROM events WHERE timestamp < %s",
                    (cutoff,),
                )
                events_count = cur.fetchone()[0]
                cur.execute(
                    "SELECT count(*) FROM alerts WHERE timestamp < %s",
                    (cutoff,),
                )
                alerts_count = cur.fetchone()[0]
                cur.execute(
                    "SELECT count(*) FROM daily_summaries WHERE date < %s",
                    (cutoff.date(),),
                )
                summaries_count = cur.fetchone()[0]
                conn.rollback()
                result = {
                    "events": events_count,
                    "alerts": alerts_count,
                    "daily_summaries": summaries_count,
                    "frigate_ids": len(frigate_ids),
                }
                logger.info("Dry-run — would delete: %s", result)
                return result

            # Alerts on old events cascade via FK, but also catch
            # alerts not linked to any event.
            cur.execute(
                "DELETE FROM alerts WHERE timestamp < %s",
                (cutoff,),
            )
            alerts_deleted = cur.rowcount

            cur.execute(
                "DELETE FROM events WHERE timestamp < %s",
                (cutoff,),
            )
            events_deleted = cur.rowcount

            cur.execute(
                "DELETE FROM daily_summaries WHERE date < %s",
                (cutoff.date(),),
            )
            summaries_deleted = cur.rowcount

        conn.commit()

        result = {
            "events": events_deleted,
            "alerts": alerts_deleted,
            "daily_summaries": summaries_deleted,
            "frigate_ids": len(frigate_ids),
        }
        logger.info("Purged: %s", result)

        # Best-effort Frigate media cleanup via API
        if frigate_ids:
            _delete_frigate_events(frigate_ids)

        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _delete_frigate_events(frigate_ids: list[str]):
    """Ask Frigate to delete events (and their media) via its REST API."""
    import urllib.error
    import urllib.request

    frigate_url = os.getenv("FRIGATE_URL", "http://localhost:5000")
    deleted = 0
    for fid in frigate_ids:
        try:
            req = urllib.request.Request(
                f"{frigate_url}/api/events/{fid}",
                method="DELETE",
            )
            urllib.request.urlopen(req, timeout=5)
            deleted += 1
        except urllib.error.HTTPError as e:
            if e.code == 404:
                pass  # already gone
            else:
                logger.warning("Frigate delete %s failed: %s", fid, e)
        except Exception as e:
            logger.warning("Frigate delete %s failed: %s", fid, e)
    logger.info("Deleted %d/%d Frigate events", deleted, len(frigate_ids))


# ── 2. Media compression ─────────────────────────────────────────────


def compress_media(
    media_dir: Optional[str] = None,
    image_quality: int = COMPRESS_IMAGE_QUALITY,
    video_crf: int = COMPRESS_VIDEO_CRF,
    min_age_hours: int = 1,
    dry_run: bool = False,
) -> dict:
    """
    Walk *media_dir* and compress images/videos that haven't been
    compressed yet (tracked by a `.compressed` marker next to each file).

    Images  → converted to WebP (lossless quality at ~60-70% file size).
    Videos  → re-encoded with H.265 (libx265) at the given CRF.

    Files younger than *min_age_hours* are skipped so we don't compress
    files that are still being written.

    Returns counts of compressed files and bytes saved.
    """
    media_dir = media_dir or COMPRESS_MEDIA_DIR
    root = Path(media_dir)
    if not root.exists():
        logger.warning("Media directory does not exist: %s", root)
        return {"images": 0, "videos": 0, "bytes_saved": 0}

    cutoff = datetime.now() - timedelta(hours=min_age_hours)
    stats = {"images": 0, "videos": 0, "bytes_saved": 0, "errors": 0}

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        # Skip already-compressed marker
        marker = path.with_suffix(path.suffix + ".compressed")
        if marker.exists():
            continue
        # Skip recent files
        mtime = datetime.fromtimestamp(path.stat().st_mtime)
        if mtime > cutoff:
            continue

        ext = path.suffix.lower()
        if ext in IMAGE_EXTENSIONS:
            saved = _compress_image(path, image_quality, dry_run)
            if saved is not None:
                stats["images"] += 1
                stats["bytes_saved"] += saved
                if not dry_run:
                    marker.touch()
            else:
                stats["errors"] += 1
        elif ext in VIDEO_EXTENSIONS:
            saved = _compress_video(path, video_crf, dry_run)
            if saved is not None:
                stats["videos"] += 1
                stats["bytes_saved"] += saved
                if not dry_run:
                    marker.touch()
            else:
                stats["errors"] += 1

    logger.info(
        "Compression done: %d images, %d videos, %.1f MB saved, %d errors",
        stats["images"],
        stats["videos"],
        stats["bytes_saved"] / (1024 * 1024),
        stats["errors"],
    )
    return stats


def _compress_image(path: Path, quality: int, dry_run: bool) -> Optional[int]:
    """Convert an image to WebP in-place. Returns bytes saved or None on error."""
    try:
        original_size = path.stat().st_size
        if dry_run:
            # Estimate ~30% saving
            return int(original_size * 0.3)

        out_path = path.with_suffix(".webp")
        result = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-quality",
                str(quality),
                str(out_path),
            ],
            capture_output=True,
            timeout=30,
        )
        if result.returncode != 0:
            logger.warning(
                "Image compress failed %s: %s",
                path,
                result.stderr.decode(errors="replace"),
            )
            return None

        new_size = out_path.stat().st_size
        if new_size < original_size:
            path.unlink()
            saved = original_size - new_size
            logger.debug("Compressed %s: %d → %d (-%d)", path.name, original_size, new_size, saved)
            return saved
        else:
            # Compressed is larger — keep original
            out_path.unlink()
            return 0
    except Exception as e:
        logger.warning("Image compress error %s: %s", path, e)
        return None


def _compress_video(path: Path, crf: int, dry_run: bool) -> Optional[int]:
    """Re-encode a video with H.265 in-place. Returns bytes saved or None on error."""
    try:
        original_size = path.stat().st_size
        # Skip tiny files (< 100KB) — not worth re-encoding
        if original_size < 100 * 1024:
            return 0
        if dry_run:
            return int(original_size * 0.4)

        tmp_path = path.with_suffix(".tmp" + path.suffix)
        result = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-c:v",
                "libx265",
                "-crf",
                str(crf),
                "-preset",
                "medium",
                "-c:a",
                "copy",
                "-tag:v",
                "hvc1",
                str(tmp_path),
            ],
            capture_output=True,
            timeout=600,
        )
        if result.returncode != 0:
            logger.warning(
                "Video compress failed %s: %s",
                path,
                result.stderr.decode(errors="replace"),
            )
            if tmp_path.exists():
                tmp_path.unlink()
            return None

        new_size = tmp_path.stat().st_size
        if new_size < original_size:
            shutil.move(str(tmp_path), str(path))
            saved = original_size - new_size
            logger.debug(
                "Compressed %s: %d → %d (-%d)",
                path.name,
                original_size,
                new_size,
                saved,
            )
            return saved
        else:
            tmp_path.unlink()
            return 0
    except Exception as e:
        logger.warning("Video compress error %s: %s", path, e)
        if tmp_path.exists():
            tmp_path.unlink()
        return None
