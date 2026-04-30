"""Tests for vela.crawl_state — SQLite incremental crawl state store."""

import tempfile
from pathlib import Path

from vela.crawl_state import CrawlStateStore, content_hash


class TestContentHash:
    def test_deterministic(self) -> None:
        assert content_hash("hello") == content_hash("hello")

    def test_different_content(self) -> None:
        assert content_hash("hello") != content_hash("world")

    def test_sha256_length(self) -> None:
        assert len(content_hash("test")) == 64


class TestCrawlStateStore:
    def _make_store(self, tmp_path: Path) -> CrawlStateStore:
        return CrawlStateStore(db_path=tmp_path / "test.db")

    def test_get_nonexistent(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        assert store.get("https://example.com") is None
        store.close()

    def test_upsert_and_get(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        store.upsert("https://example.com", "abc123", "doc-1", "new")
        row = store.get("https://example.com")
        assert row is not None
        assert row.content_hash == "abc123"
        assert row.vespa_doc_id == "doc-1"
        assert row.status == "new"
        store.close()

    def test_upsert_update(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        store.upsert("https://example.com", "hash1", "doc-1", "new")
        store.upsert("https://example.com", "hash2", "doc-1", "updated")
        row = store.get("https://example.com")
        assert row is not None
        assert row.content_hash == "hash2"
        assert row.status == "updated"
        store.close()

    def test_determine_action_new(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        status, doc_id = store.determine_action("https://new.com", "hash1")
        assert status == "new"
        assert doc_id is None
        store.close()

    def test_determine_action_unchanged(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        store.upsert("https://example.com", "hash1", "doc-1", "new")
        status, doc_id = store.determine_action("https://example.com", "hash1")
        assert status == "unchanged"
        assert doc_id == "doc-1"
        store.close()

    def test_determine_action_updated(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        store.upsert("https://example.com", "hash1", "doc-1", "new")
        status, doc_id = store.determine_action("https://example.com", "hash2")
        assert status == "updated"
        assert doc_id == "doc-1"
        store.close()

    def test_status_counts(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        store.upsert("https://a.com", "h1", "d1", "new")
        store.upsert("https://b.com", "h2", "d2", "new")
        store.upsert("https://c.com", "h3", "d3", "unchanged")
        counts = store.get_status_counts()
        assert counts["new"] == 2
        assert counts["unchanged"] == 1
        store.close()

    def test_run_tracking(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        run_id = store.start_run()
        assert run_id > 0
        store.finish_run(run_id, {"new": 5, "updated": 2})
        last = store.get_last_run()
        assert last is not None
        assert last["new"] == 5
        assert last["updated"] == 2
        store.close()

    def test_mark_deleted(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        store.upsert("https://example.com", "h1", "d1", "new")
        store.mark_deleted("https://example.com")
        row = store.get("https://example.com")
        assert row is not None
        assert row.status == "deleted"
        store.close()

    def test_remove(self, tmp_path: Path) -> None:
        store = self._make_store(tmp_path)
        store.upsert("https://example.com", "h1", "d1", "new")
        store.remove("https://example.com")
        assert store.get("https://example.com") is None
        store.close()
