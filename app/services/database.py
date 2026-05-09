"""
Database Service

Handles PostgreSQL connection and operations for events, alerts, and RAG.
Uses pgvector for embedding storage and similarity search.
"""

import json
import logging
from contextlib import contextmanager
from datetime import date, datetime
from typing import Optional

from config import get_config
from psycopg2.extras import RealDictCursor
from psycopg2.pool import SimpleConnectionPool

logger = logging.getLogger(__name__)


class DatabaseService:
    """PostgreSQL database service with pgvector support."""

    def __init__(self, connection_url: Optional[str] = None):
        """
        Initialize database service.

        Args:
            connection_url: PostgreSQL connection URL. Uses config if None.
        """
        if connection_url is None:
            connection_url = get_config().database.url
        self.connection_url = connection_url
        self._pool: Optional[SimpleConnectionPool] = None

    def _get_pool(self) -> SimpleConnectionPool:
        """Get or create the connection pool (lazy initialization)."""
        if self._pool is None or self._pool.closed:
            self._pool = SimpleConnectionPool(
                minconn=1,
                maxconn=10,
                dsn=self.connection_url,
            )
            logger.info("Database connection pool created")
        return self._pool

    @contextmanager
    def get_connection(self):
        """Get a database connection from the pool (context manager)."""
        pool = self._get_pool()
        conn = pool.getconn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            pool.putconn(conn)

    def close(self):
        """Close all connections in the pool."""
        if self._pool and not self._pool.closed:
            self._pool.closeall()
            logger.info("Database connection pool closed")

    def insert_event(
        self,
        event_type: str,
        description: str,
        confidence: float = 1.0,
        duration_seconds: float = 0.0,
        thumbnail_path: Optional[str] = None,
        video_path: Optional[str] = None,
        metadata: Optional[dict] = None,
        embedding: Optional[list] = None,
        timestamp: Optional[datetime] = None,
    ) -> str:
        """
        Insert a new event into the database.

        Returns:
            The UUID of the inserted event.
        """
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO events
                    (timestamp, event_type, description, confidence, duration_seconds,
                     thumbnail_path, video_path, metadata, embedding)
                    VALUES (COALESCE(%s, NOW()), %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        timestamp,
                        event_type,
                        description,
                        confidence,
                        duration_seconds,
                        thumbnail_path,
                        video_path,
                        json.dumps(metadata or {}),
                        embedding,
                    ),
                )
                return str(cur.fetchone()[0])

    def search_events_by_embedding(
        self,
        query_embedding: list,
        limit: int = 10,
        threshold: float = 0.7,
    ) -> list[dict]:
        """
        Search events by embedding similarity (RAG).

        Args:
            query_embedding: The query embedding vector.
            limit: Maximum number of results.
            threshold: Minimum similarity threshold.

        Returns:
            List of matching events with similarity scores.
        """
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT
                        id, timestamp, event_type, description, confidence,
                        thumbnail_path, video_path, metadata,
                        1 - (embedding <=> %s::vector) as similarity
                    FROM events
                    WHERE embedding IS NOT NULL
                    AND 1 - (embedding <=> %s::vector) > %s
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s
                    """,
                    (query_embedding, query_embedding, threshold, query_embedding, limit),
                )
                return [dict(row) for row in cur.fetchall()]

    def get_events_by_date(
        self,
        target_date: date,
        event_type: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        """Get events for a specific local date with pagination."""
        import datetime as _dt
        from datetime import timedelta

        local_tz = _dt.datetime.now().astimezone().tzinfo
        start = _dt.datetime.combine(target_date, _dt.time.min).replace(tzinfo=local_tz)
        end = _dt.datetime.combine(target_date + timedelta(days=1), _dt.time.min).replace(tzinfo=local_tz)

        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                query = """
                    SELECT * FROM events
                    WHERE timestamp >= %s AND timestamp < %s
                """
                params: list = [start, end]

                if event_type:
                    query += " AND event_type = %s"
                    params.append(event_type)

                query += " ORDER BY timestamp DESC LIMIT %s OFFSET %s"
                params.extend([limit, offset])

                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]

    def count_events_by_date(
        self,
        target_date: date,
        event_type: Optional[str] = None,
    ) -> int:
        """Count events for a specific date (for pagination)."""
        import datetime as _dt
        from datetime import timedelta

        local_tz = _dt.datetime.now().astimezone().tzinfo
        start = _dt.datetime.combine(target_date, _dt.time.min).replace(tzinfo=local_tz)
        end = _dt.datetime.combine(target_date + timedelta(days=1), _dt.time.min).replace(tzinfo=local_tz)

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                query = "SELECT COUNT(*) FROM events WHERE timestamp >= %s AND timestamp < %s"
                params: list = [start, end]
                if event_type:
                    query += " AND event_type = %s"
                    params.append(event_type)
                cur.execute(query, params)
                return cur.fetchone()[0]

    def get_event_by_id(self, event_id: str) -> Optional[dict]:
        """Fetch a single event by its UUID."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM events WHERE id = %s", (event_id,))
                row = cur.fetchone()
                return dict(row) if row else None

    def count_events_by_camera_today(self) -> dict[str, int]:
        """Return {camera_name: event_count} for events on the current local date."""
        import datetime as _dt
        from datetime import timedelta

        local_tz = _dt.datetime.now().astimezone().tzinfo
        today = _dt.datetime.now().date()
        start = _dt.datetime.combine(today, _dt.time.min).replace(tzinfo=local_tz)
        end = _dt.datetime.combine(today + timedelta(days=1), _dt.time.min).replace(tzinfo=local_tz)

        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COALESCE(metadata->>'camera', 'unknown') AS camera, COUNT(*)
                    FROM events
                    WHERE timestamp >= %s AND timestamp < %s
                    GROUP BY camera
                    """,
                    (start, end),
                )
                return {row[0]: row[1] for row in cur.fetchall()}

    def get_recent_events(self, limit: int = 20) -> list[dict]:
        """Get the most recent events."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT * FROM events
                    ORDER BY timestamp DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return [dict(row) for row in cur.fetchall()]

    def get_activity_stats(self, days: int = 7) -> list[dict]:
        """Get activity statistics for the past N days."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT
                        DATE(timestamp) as date,
                        event_type,
                        COUNT(*) as count
                    FROM events
                    WHERE timestamp > NOW() - make_interval(days => %s)
                    GROUP BY DATE(timestamp), event_type
                    ORDER BY date DESC
                    """,
                    (days,),
                )
                return [dict(row) for row in cur.fetchall()]

    def insert_alert(
        self,
        alert_type: str,
        priority: str,
        message: str,
        event_id: Optional[str] = None,
    ) -> str:
        """Insert a new alert."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO alerts (alert_type, priority, message, event_id)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                    """,
                    (alert_type, priority, message, event_id),
                )
                return str(cur.fetchone()[0])

    def get_unacknowledged_alerts(self) -> list[dict]:
        """Get all unacknowledged alerts."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT * FROM alerts
                    WHERE NOT acknowledged
                    ORDER BY
                        CASE priority
                            WHEN 'critical' THEN 1
                            WHEN 'warning' THEN 2
                            ELSE 3
                        END,
                        timestamp DESC
                    """
                )
                return [dict(row) for row in cur.fetchall()]

    def get_recent_alerts(self, limit: int = 50) -> list[dict]:
        """Get recent alerts (both acknowledged and unacknowledged)."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT * FROM alerts
                    ORDER BY timestamp DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                return [dict(row) for row in cur.fetchall()]

    def upsert_daily_summary(
        self,
        target_date: date,
        summary: str,
        activity_score: float,
        metadata: Optional[dict] = None,
    ) -> str:
        """Insert or replace a daily summary (upsert by date)."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO daily_summaries (date, summary, activity_score, metadata)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (date) DO UPDATE
                        SET summary = EXCLUDED.summary,
                            activity_score = EXCLUDED.activity_score,
                            metadata = EXCLUDED.metadata
                    RETURNING id
                    """,
                    (target_date, summary, activity_score, json.dumps(metadata or {})),
                )
                return str(cur.fetchone()[0])

    def get_daily_summaries(self, days: int = 7) -> list[dict]:
        """Get the most recent daily summaries."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT date, summary, activity_score, metadata, created_at
                    FROM daily_summaries
                    ORDER BY date DESC
                    LIMIT %s
                    """,
                    (days,),
                )
                return [dict(row) for row in cur.fetchall()]

    def get_daily_summary(self, target_date: date) -> Optional[dict]:
        """Get the daily summary for a specific date."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT date, summary, activity_score, metadata FROM daily_summaries WHERE date = %s",
                    (target_date,),
                )
                row = cur.fetchone()
                return dict(row) if row else None

    def acknowledge_alert(self, alert_id: str) -> bool:
        """Mark an alert as acknowledged."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE alerts
                    SET acknowledged = TRUE, updated_at = NOW()
                    WHERE id = %s
                    """,
                    (alert_id,),
                )
                return cur.rowcount > 0


# Singleton instance
_db_service: Optional[DatabaseService] = None


def get_db() -> DatabaseService:
    """Get the global database service instance."""
    global _db_service
    if _db_service is None:
        _db_service = DatabaseService()
    return _db_service
