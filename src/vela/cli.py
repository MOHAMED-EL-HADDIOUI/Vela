import argparse
import asyncio
import sys

from vela.config import Config
from vela.logger import logger
from vela.process import process_from_config


def main() -> None:
    """Main CLI entry point for vela."""
    parser = argparse.ArgumentParser(
        description="Vela — Navigate your knowledge. Web crawler and document processor for RAG applications.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command")

    # Default behavior (no subcommand) — process config
    parser.add_argument(
        "--config",
        type=str,
        help="Path to YAML configuration file",
    )

    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume from existing crawl/processing data (skip already processed URLs/files)",
    )

    parser.add_argument(
        "--incremental",
        action="store_true",
        help="Enable incremental crawling: skip unchanged content, re-feed updated content",
    )

    # Eval subcommand
    eval_parser = subparsers.add_parser(
        "eval",
        help="Run evaluation test set against the Vela API",
    )
    eval_parser.add_argument(
        "--config",
        type=str,
        required=True,
        help="Path to eval YAML config file",
    )
    eval_parser.add_argument(
        "--api-url",
        type=str,
        default="http://localhost:8000",
        help="Vela API base URL (default: http://localhost:8000)",
    )
    eval_parser.add_argument(
        "--watch",
        action="store_true",
        help="Re-run evaluation on source file changes",
    )

    args = parser.parse_args()

    if args.command == "eval":
        _run_eval(args)
    elif args.config:
        _run_process(args)
    else:
        parser.print_help()
        sys.exit(1)


def _run_process(args: argparse.Namespace) -> None:
    """Run the main crawl/process pipeline."""
    try:
        config = Config.from_yaml(args.config)

        logger.info(f"Project: {config.name}")
        logger.info(f"Mode: {config.mode}")
        logger.info(f"Output directory: {config.get_output_path()}")

        if args.resume:
            logger.info("Resume mode enabled - will skip already processed items")
        if args.incremental:
            logger.info("Incremental mode enabled - will track content changes")

        logger.info("Vespa feeding enabled - documents will be fed to Vespa as they are processed")

        process_from_config(
            config,
            resume=args.resume,
            incremental=args.incremental,
        )

        logger.success(f"Processing complete! Output saved to {config.get_output_path()}")

    except FileNotFoundError:
        logger.error(f"Configuration file not found: {args.config}")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Error during processing: {str(e)}")
        sys.exit(1)


def _run_eval(args: argparse.Namespace) -> None:
    """Run the evaluation framework."""
    try:
        from vela.eval import VelaEvaluator, load_test_set

        test_cases = load_test_set(args.config)
        evaluator = VelaEvaluator(api_base_url=args.api_url)

        if args.watch:
            _run_eval_watch(args, evaluator, test_cases)
        else:
            summary = asyncio.run(evaluator.run(test_cases))
            logger.info(
                f"Results: precision={summary['avg_precision_at_k']}, "
                f"faithfulness={summary['avg_faithfulness']}, "
                f"p50={summary['latency_p50']}s, p95={summary['latency_p95']}s"
            )

    except FileNotFoundError:
        logger.error(f"Eval config not found: {args.config}")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Evaluation failed: {str(e)}")
        sys.exit(1)


def _run_eval_watch(
    args: argparse.Namespace,
    evaluator: object,
    test_cases: list,
) -> None:
    """Watch for source file changes and re-run evaluation."""
    try:
        from watchfiles import run_process
    except ImportError:
        logger.error("watchfiles not installed. Run: pip install watchfiles")
        sys.exit(1)

    import functools

    logger.info(f"Watching for changes in src/vela/ — will re-run eval on change")

    def _on_change(changes: set) -> None:
        logger.info(f"Detected {len(changes)} file change(s), re-running eval...")
        asyncio.run(evaluator.run(test_cases))  # type: ignore[union-attr]

    try:
        for changes in __import__("watchfiles").watch("src/vela", "configs"):
            _on_change(changes)
    except KeyboardInterrupt:
        logger.info("Watch mode stopped")


if __name__ == "__main__":
    main()
