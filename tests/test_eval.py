"""Tests for vela.eval — evaluation framework."""

import json
import tempfile
from pathlib import Path

import pytest

from vela.eval import (
    EvalTestCase,
    VelaEvaluator,
    _compute_precision_at_k,
    load_test_set,
)


class TestPrecisionAtK:
    def test_perfect_precision(self) -> None:
        returned = ["https://a.com", "https://b.com"]
        expected = ["https://a.com", "https://b.com"]
        assert _compute_precision_at_k(returned, expected) == 1.0

    def test_zero_precision(self) -> None:
        returned = ["https://a.com"]
        expected = ["https://b.com"]
        assert _compute_precision_at_k(returned, expected) == 0.0

    def test_partial_precision(self) -> None:
        returned = ["https://a.com", "https://c.com"]
        expected = ["https://a.com", "https://b.com"]
        assert _compute_precision_at_k(returned, expected) == 0.5

    def test_empty_returned(self) -> None:
        assert _compute_precision_at_k([], ["https://a.com"]) == 0.0

    def test_empty_expected(self) -> None:
        assert _compute_precision_at_k(["https://a.com"], []) == 0.0

    def test_case_insensitive(self) -> None:
        returned = ["HTTPS://A.COM/"]
        expected = ["https://a.com"]
        assert _compute_precision_at_k(returned, expected) == 1.0


class TestLoadTestSet:
    def test_load_valid_yaml(self, tmp_path: Path) -> None:
        config = tmp_path / "eval.yaml"
        config.write_text(
            "test_cases:\n"
            "  - question: What is X?\n"
            "    expected_answer: X is Y.\n"
            "    expected_sources:\n"
            "      - https://example.com\n"
        )
        cases = load_test_set(str(config))
        assert len(cases) == 1
        assert cases[0].question == "What is X?"
        assert cases[0].expected_answer == "X is Y."

    def test_load_missing_file(self) -> None:
        with pytest.raises(FileNotFoundError):
            load_test_set("/nonexistent/eval.yaml")


class TestEvalTestCase:
    def test_properties(self) -> None:
        case = EvalTestCase({
            "question": "Q?",
            "expected_answer": "A.",
            "expected_sources": ["https://s.com"],
        })
        assert case.question == "Q?"
        assert case.expected_answer == "A."
        assert case.expected_sources == ["https://s.com"]

    def test_missing_optional_fields(self) -> None:
        case = EvalTestCase({"question": "Q?"})
        assert case.expected_answer == ""
        assert case.expected_sources == []


class TestVelaEvaluator:
    def test_load_empty_history(self, tmp_path: Path) -> None:
        evaluator = VelaEvaluator(history_dir=tmp_path)
        assert evaluator.load_history() == []

    def test_load_history_with_data(self, tmp_path: Path) -> None:
        history_file = tmp_path / "eval_history.jsonl"
        entry = {"run_id": "1", "timestamp": "2026-01-01", "total_cases": 3,
                 "avg_precision_at_k": 0.8, "avg_faithfulness": 0.7,
                 "latency_p50": 1.0, "latency_p95": 2.0, "results": []}
        history_file.write_text(json.dumps(entry) + "\n")
        evaluator = VelaEvaluator(history_dir=tmp_path)
        runs = evaluator.load_history()
        assert len(runs) == 1
        assert runs[0]["run_id"] == "1"
