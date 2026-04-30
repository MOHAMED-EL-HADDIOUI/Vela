"""Tests for vela.utils — chunking and helper functions."""

import pytest

from vela.utils import chunks, _truthy_env


class TestChunks:
    def test_single_chunk(self) -> None:
        result = chunks("hello world", chunk_size=10, overlap=0)
        assert result == ["hello world"]

    def test_multiple_chunks(self) -> None:
        text = " ".join(f"word{i}" for i in range(10))
        result = chunks(text, chunk_size=3, overlap=0)
        assert len(result) == 4  # 10 words / 3 = ceil(3.33)

    def test_overlap(self) -> None:
        text = "a b c d e f"
        result = chunks(text, chunk_size=3, overlap=1)
        assert len(result) >= 2
        # Second chunk should start 2 words in (3-1=2)

    def test_invalid_chunk_size(self) -> None:
        with pytest.raises(ValueError):
            chunks("hello", chunk_size=0, overlap=0)

    def test_negative_overlap(self) -> None:
        with pytest.raises(ValueError):
            chunks("hello", chunk_size=5, overlap=-1)

    def test_overlap_exceeds_chunk_size(self) -> None:
        with pytest.raises(ValueError):
            chunks("hello world test", chunk_size=2, overlap=3)


class TestTruthyEnv:
    def test_truthy_values(self) -> None:
        for val in ("1", "true", "yes", "y", "on", "  TRUE  "):
            assert _truthy_env(val) is True

    def test_falsy_values(self) -> None:
        for val in ("0", "false", "no", "", "  "):
            assert _truthy_env(val) is False
