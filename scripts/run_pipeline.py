"""
Master pipeline script to run the complete MIMIC-III citation analysis workflow.

This script orchestrates the execution of all data collection and processing steps:
1. Resolve paper IDs
2. Collect citations from APIs
3. Normalize data
4. Deduplicate papers
"""

import sys
import subprocess
from pathlib import Path

# Add parent directory to path
sys.path.append(str(Path(__file__).parent.parent))

from utils.logging_config import setup_logging, get_logger

logger = get_logger(__name__)


def run_script(script_path: Path, description: str) -> int:
    """
    Run a Python script and log the output.

    Args:
        script_path: Path to the script to run
        description: Description of what the script does

    Returns:
        Exit code from the script
    """
    logger.info("="*60)
    logger.info(f"Running: {description}")
    logger.info(f"Script: {script_path}")
    logger.info("="*60)

    try:
        result = subprocess.run(
            [sys.executable, str(script_path)],
            check=False,
            capture_output=False
        )
        return result.returncode
    except Exception as e:
        logger.error(f"Error running {script_path}: {e}")
        return 1


def main():
    """Main entry point for pipeline execution."""
    setup_logging(level="INFO", log_to_console=True, log_to_file=True)

    logger.info("="*60)
    logger.info("MIMIC-III Citation Analysis Pipeline")
    logger.info("="*60)

    scripts_dir = Path(__file__).parent
    analysis_dir = Path(__file__).parent.parent / "analysis"

    # Define pipeline steps
    steps = [
        (scripts_dir / "resolve_paper_ids.py", "Phase 1.1: Resolve Paper IDs"),
        (scripts_dir / "collect_citations.py", "Phase 1.2: Collect Citations"),
        (scripts_dir / "normalize_data.py", "Phase 2: Normalize Data"),
        (analysis_dir / "deduplication.py", "Phase 3: Deduplicate Papers"),
    ]

    # Run each step
    for script_path, description in steps:
        if not script_path.exists():
            logger.error(f"Script not found: {script_path}")
            return 1

        exit_code = run_script(script_path, description)

        if exit_code != 0:
            logger.error(f"Step failed with exit code {exit_code}: {description}")
            logger.error("Pipeline execution stopped.")
            return exit_code

        logger.info(f"✓ Completed: {description}")
        logger.info("")

    # Pipeline completed successfully
    logger.info("="*60)
    logger.info("Pipeline completed successfully!")
    logger.info("="*60)
    logger.info("\nNext steps:")
    logger.info("1. Review deduplication statistics in data/processed/")
    logger.info("2. Run domain classification and usage pattern extraction (Phase 4-5)")
    logger.info("3. Generate aggregated statistics (Phase 6)")
    logger.info("4. Create visualization notebook (Phase 7)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
