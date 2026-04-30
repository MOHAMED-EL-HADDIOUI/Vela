"""SQLite-backed crawl state for incremental crawling.

Tracks each URL's content hash, Vespa document ID, and crawl timestamp
so that subsequent crawls can skip unchanged pages, re-feed changed ones,
and detect deletions.
"""

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple

from vela.logger import get_logger


logger = get_logger("crawl_state")

CrawlStatus = Literal["new", "updated", "unchanged", "deleted"]

_DEFAULT_DB_DIR = Path(".vela")
_DEFAULT_DB_NAME = "crawl_state.db"


def content_hash(content: str) -> str:
    """Compute SHA-256 hex digest of content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class CrawlStateRow:
    """Represents a single row in the crawl state table."""

    __slots__ = ("url", "last_crawled_at", "content_hash", "vespa_doc_id", "status")

    def __init__(
        self,
        url: str,
        last_crawled_at: str,
        content_hash: str,
        vespa_doc_id: str,
        status: str,
    ) -> None:
        self.url = url
        self.last_crawled_at = last_crawled_at
        self.content_hash = content_hash
        self.vespa_doc_id = vespa_doc_id
        self.status = status

    def to_dict(self) -> Dict[str, str]:
        return {
            "url": self.url,
            "last_crawled_at": self.last_crawled_at,
            "content_hash": self.content_hash,
            "vespa_doc_id": self.vespa_doc_id,
            "status": self.status,
        }


class CrawlStateStore:
    """SQLite store tracking URL → (last_crawled_at, content_hash, vespa_doc_id).

    Args:
        db_path: Path to the SQLite database file. Created if absent.
    """

    def __init__(self, db_path: Optional[Path] = None) -> None:
        if db_path is None:
            db_path = _DEFAULT_DB_DIR / _DEFAULT_DB_NAME
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db_path = db_path
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._create_tables()

    def _create_tables(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS crawl_state (
                url          TEXT PRIMARY KEY,
                last_crawled_at TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                vespa_doc_id TEXT NOT NULL,
                status       TEXT NOT NULL DEFAULT 'new'
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS crawl_runs (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                new_count   INTEGER DEFAULT 0,
                updated_count INTEGER DEFAULT 0,
                unchanged_count INTEGER DEFAULT 0,
                deleted_count INTEGER DEFAULT 0
            )
            """
        )
        self._conn.commit()

    def get(self, url: str) -> Optional[CrawlStateRow]:
        """Retrieve state for a single URL."""
        cursor = self._conn.execute(
            "SELECT url, last_crawled_at, content_hash, vespa_doc_id, status "
            "FROM crawl_state WHERE url = ?",
            (url,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return CrawlStateRow(*row)

    def upsert(
        self,
        url: str,
        hash_value: str,
        vespa_doc_id: str,
        status: CrawlStatus,
    ) -> None:
        """Insert or update a URL's crawl state."""
        now = datetime.now(timezone.utc).isoformat()
        self._conn.execute(
            """
            INSERT INTO crawl_state (url, last_crawled_at, content_hash, vespa_doc_id, status)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                last_crawled_at = excluded.last_crawled_at,
                content_hash = excluded.content_hash,
                vespa_doc_id = excluded.vespa_doc_id,
                status = excluded.status
            """,
            (url, now, hash_value, vespa_doc_id, status),
        )
        self._conn.commit()

    def mark_deleted(self, url: str) -> None:
        """Mark a URL as deleted."""
        now = datetime.now(timezone.utc).isoformat()
        self._conn.execute(
            "UPDATE crawl_state SET status = 'deleted', last_crawled_at = ? WHERE url = ?",
            (now, url),
        )
        self._conn.commit()

    def remove(self, url: str) -> None:
        """Remove a URL from the state entirely."""
        self._conn.execute("DELETE FROM crawl_state WHERE url = ?", (url,))
        self._conn.commit()

    def get_all(self) -> List[CrawlStateRow]:
        """Return all tracked URLs."""
        cursor = self._conn.execute(
            "SELECT url, last_crawled_at, content_hash, vespa_doc_id, status FROM crawl_state"
        )
        return [CrawlStateRow(*row) for row in cursor.fetchall()]

    def get_status_counts(self) -> Dict[str, int]:
        """Return counts grouped by status."""
        cursor = self._conn.execute(
            "SELECT status, COUNT(*) FROM crawl_state GROUP BY status"
        )
        counts: Dict[str, int] = {"new": 0, "updated": 0, "unchanged": 0, "deleted": 0}
        for status, count in cursor.fetchall():
            counts[status] = count
        return counts

    def get_last_run(self) -> Optional[Dict[str, object]]:
        """Return metadata for the most recent crawl run."""
        cursor = self._conn.execute(
            "SELECT started_at, finished_at, new_count, updated_count, "
            "unchanged_count, deleted_count FROM crawl_runs ORDER BY id DESC LIMIT 1"
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return {
            "started_at": row[0],
            "finished_at": row[1],
            "new": row[2],
            "updated": row[3],
            "unchanged": row[4],
            "deleted": row[5],
        }

    def start_run(self) -> int:
        """Record the start of a new crawl run. Returns the run ID."""
        now = datetime.now(timezone.utc).isoformat()
        cursor = self._conn.execute(
            "INSERT INTO crawl_runs (started_at) VALUES (?)", (now,)
        )
        self._conn.commit()
        return cursor.lastrowid or 0

    def finish_run(self, run_id: int, counts: Dict[str, int]) -> None:
        """Record the end of a crawl run with final counts."""
        now = datetime.now(timezone.utc).isoformat()
        self._conn.execute(
            """
            UPDATE crawl_runs SET
                finished_at = ?,
                new_count = ?,
                updated_count = ?,
                unchanged_count = ?,
                deleted_count = ?
            WHERE id = ?
            """,
            (
                now,
                counts.get("new", 0),
                counts.get("updated", 0),
                counts.get("unchanged", 0),
                counts.get("deleted", 0),
                run_id,
            ),
        )
        self._conn.commit()

    def determine_action(
        self, url: str, new_hash: str
    ) -> Tuple[CrawlStatus, Optional[str]]:
        """Compare new content hash against stored state.

        Returns:
            Tuple of (status, existing_vespa_doc_id).
            - ("new", None) if the URL has never been crawled.
            - ("unchanged", doc_id) if the hash matches.
            - ("updated", doc_id) if the hash differs.
        """
        existing = self.get(url)
        if existing is None:
            return "new", None
        if existing.content_hash == new_hash:
            return "unchanged", existing.vespa_doc_id
        return "updated", existing.vespa_doc_id

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()
