"""Evaluation framework for Vela RAG pipelines.

Provides the VelaEvaluator class that runs test sets against the API,
computes retrieval precision@k and answer faithfulness, and persists
run history for trend analysis.
"""

import json
import os
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import httpx
import yaml

from vela.logger import get_logger


logger = get_logger("eval")

_DEFAULT_HISTORY_DIR = Path(".vela")
_DEFAULT_HISTORY_FILE = "eval_history.jsonl"


class EvalTestCase(dict):
    """A single evaluation test case loaded from YAML.

    Keys:
        question: The question to ask.
        expected_answer: The expected answer text.
        expected_sources: Optional list of expected source URLs/paths.
    """

    @property
    def question(self) -> str:
        return self["question"]

    @property
    def expected_answer(self) -> str:
        return self.get("expected_answer", "")

    @property
    def expected_sources(self) -> List[str]:
        return self.get("expected_sources", [])


class EvalResult(dict):
    """Result of evaluating a single test case.

    Keys:
        question, expected_answer, actual_answer, sources_returned,
        precision_at_k, faithfulness_score, latency_seconds.
    """

    pass


class EvalRunSummary(dict):
    """Summary of a complete evaluation run.

    Keys:
        run_id, timestamp, total_cases, avg_precision_at_k,
        avg_faithfulness, latency_p50, latency_p95, results.
    """

    pass


def load_test_set(config_path: str) -> List[EvalTestCase]:
    """Load evaluation test cases from a YAML file.

    Expected format:
        test_cases:
          - question: "What is X?"
            expected_answer: "X is ..."
            expected_sources:
              - "https://example.com/x"

    Args:
        config_path: Path to the eval YAML config.

    Returns:
        List of EvalTestCase instances.
    """
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Eval config not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    cases = []
    for entry in data.get("test_cases", []):
        cases.append(EvalTestCase(entry))

    logger.info(f"Loaded {len(cases)} test cases from {path}")
    return cases


def _compute_precision_at_k(
    returned_sources: List[str], expected_sources: List[str]
) -> float:
    """Compute precision@k for retrieved sources.

    Args:
        returned_sources: List of source URLs/paths returned by the API.
        expected_sources: List of expected source URLs/paths.

    Returns:
        Precision score between 0.0 and 1.0.
    """
    if not expected_sources or not returned_sources:
        return 0.0

    expected_set = {s.strip().rstrip("/").lower() for s in expected_sources}
    hits = sum(
        1
        for s in returned_sources
        if s.strip().rstrip("/").lower() in expected_set
    )
    return hits / len(returned_sources)


async def _judge_faithfulness(
    question: str,
    expected_answer: str,
    actual_answer: str,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> float:
    """Use LLM-as-judge to score answer faithfulness.

    Returns:
        A score between 0.0 and 1.0.
    """
    if not api_key:
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        logger.warning("No OPENROUTER_API_KEY — skipping faithfulness check")
        return 0.0

    if not model:
        model = os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini")

    base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")

    prompt = (
        "You are an evaluation judge. Score the faithfulness of an answer.\n\n"
        f"Question: {question}\n\n"
        f"Expected Answer: {expected_answer}\n\n"
        f"Actual Answer: {actual_answer}\n\n"
        "Score the actual answer from 0.0 to 1.0 based on how faithfully it "
        "captures the meaning of the expected answer. Respond with ONLY a "
        "number between 0.0 and 1.0, nothing else."
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 10,
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"].strip()
            return max(0.0, min(1.0, float(content)))
    except Exception as e:
        logger.warning(f"Faithfulness judge failed: {e}")
        return 0.0


class VelaEvaluator:
    """Run evaluation test sets against the Vela API.

    Args:
        api_base_url: The Vela API base URL.
        history_dir: Directory for persisting eval history.
    """

    def __init__(
        self,
        api_base_url: str = "http://localhost:8000",
        history_dir: Optional[Path] = None,
    ) -> None:
        self._api_base_url = api_base_url.rstrip("/")
        self._history_dir = history_dir or _DEFAULT_HISTORY_DIR
        self._history_dir.mkdir(parents=True, exist_ok=True)

    async def run(
        self,
        test_cases: List[EvalTestCase],
        auth_token: Optional[str] = None,
    ) -> EvalRunSummary:
        """Execute all test cases and return aggregated results.

        Args:
            test_cases: The test cases to evaluate.
            auth_token: Optional JWT token for authenticated requests.

        Returns:
            EvalRunSummary with per-case results and aggregate metrics.
        """
        results: List[EvalResult] = []
        latencies: List[float] = []

        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"

        async with httpx.AsyncClient(timeout=60.0) as client:
            for i, case in enumerate(test_cases):
                logger.info(f"Evaluating [{i + 1}/{len(test_cases)}]: {case.question[:60]}...")
                result = await self._evaluate_single(client, case, headers)
                results.append(result)
                latencies.append(result.get("latency_seconds", 0.0))

        # Compute aggregate metrics
        precisions = [r.get("precision_at_k", 0.0) for r in results]
        faithfulness_scores = [r.get("faithfulness_score", 0.0) for r in results]

        sorted_latencies = sorted(latencies) if latencies else [0.0]
        p50_idx = max(0, int(len(sorted_latencies) * 0.5) - 1)
        p95_idx = max(0, int(len(sorted_latencies) * 0.95) - 1)

        summary = EvalRunSummary(
            {
                "run_id": datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "total_cases": len(test_cases),
                "avg_precision_at_k": round(statistics.mean(precisions), 4) if precisions else 0.0,
                "avg_faithfulness": round(statistics.mean(faithfulness_scores), 4)
                if faithfulness_scores
                else 0.0,
                "latency_p50": round(sorted_latencies[p50_idx], 3),
                "latency_p95": round(sorted_latencies[p95_idx], 3),
                "results": results,
            }
        )

        self._persist(summary)
        logger.success(
            f"Eval run complete: {summary['total_cases']} cases, "
            f"precision={summary['avg_precision_at_k']}, "
            f"faithfulness={summary['avg_faithfulness']}"
        )
        return summary

    async def _evaluate_single(
        self,
        client: httpx.AsyncClient,
        case: EvalTestCase,
        headers: Dict[str, str],
    ) -> EvalResult:
        """Evaluate a single test case against the API."""
        t0 = time.monotonic()
        actual_answer = ""
        sources_returned: List[str] = []

        try:
            resp = await client.post(
                f"{self._api_base_url}/chat",
                headers=headers,
                json={"message": case.question, "hits": 5, "k": 3, "query_k": 3},
            )
            resp.raise_for_status()
            data = resp.json()
            actual_answer = data.get("answer", "")
            chunks = data.get("chunks", [])
            sources_returned = list({c.get("loc", "") for c in chunks if c.get("loc")})
        except Exception as e:
            logger.error(f"API call failed for '{case.question[:40]}...': {e}")
            actual_answer = f"ERROR: {e}"

        latency = time.monotonic() - t0

        # Compute metrics
        precision = _compute_precision_at_k(sources_returned, case.expected_sources)
        faithfulness = await _judge_faithfulness(
            case.question, case.expected_answer, actual_answer
        )

        return EvalResult(
            {
                "question": case.question,
                "expected_answer": case.expected_answer,
                "actual_answer": actual_answer,
                "sources_returned": sources_returned,
                "expected_sources": case.expected_sources,
                "precision_at_k": precision,
                "faithfulness_score": faithfulness,
                "latency_seconds": round(latency, 3),
            }
        )

    def _persist(self, summary: EvalRunSummary) -> None:
        """Append run summary to the history JSONL file."""
        history_file = self._history_dir / _DEFAULT_HISTORY_FILE
        try:
            with open(history_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(dict(summary), default=str, ensure_ascii=False) + "\n")
            logger.info(f"Eval history persisted to {history_file}")
        except Exception as e:
            logger.error(f"Failed to persist eval history: {e}")

    def load_history(self, limit: int = 10) -> List[EvalRunSummary]:
        """Load the most recent eval runs from history.

        Args:
            limit: Maximum number of runs to return.

        Returns:
            List of EvalRunSummary dicts, most recent first.
        """
        history_file = self._history_dir / _DEFAULT_HISTORY_FILE
        if not history_file.exists():
            return []

        runs: List[EvalRunSummary] = []
        try:
            with open(history_file, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        runs.append(EvalRunSummary(json.loads(line)))
        except Exception as e:
            logger.error(f"Failed to load eval history: {e}")
            return []

        # Return most recent first
        return list(reversed(runs[-limit:]))
