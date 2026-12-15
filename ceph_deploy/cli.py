"""Argparse command line parser and entry point.

``main()`` exit codes: 0 success, 1 run failure, 2 usage or validation error.
Messages printed to the user never contain secrets; details go to the log
file.
"""

import argparse
import sys
from typing import List, Optional

from ceph_deploy.exceptions import CephDeployError, ValidationError
from ceph_deploy.logger import (
    LOG_FILE_NAME,
    LOG_LEVELS,
    create_run_dir,
    generate_run_id,
    setup_logger,
)

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for run.py."""
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="Set up the run directory and the log file of a run.",
    )
    parser.add_argument(
        "--log-level",
        choices=sorted(LOG_LEVELS),
        default="info",
        help="Log level for the console and the log file (default: %(default)s).",
    )
    parser.add_argument(
        "--log-dir",
        help="Directory for the log file (default: <tmp>/ceph-deploy-run-<run id>).",
    )
    parser.add_argument(
        "--disable-console-log",
        action="store_true",
        help="Write logs to the log file only.",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Run the tool; returns the exit code (see the module docstring)."""
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE

    try:
        run_id = generate_run_id()
        run_dir = create_run_dir(run_id, args.log_dir)
        logger = setup_logger(run_dir, args.log_level, args.disable_console_log)
    except CephDeployError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE if isinstance(exc, ValidationError) else EXIT_FAILURE

    logger.info("Run id: %s, run directory: %s", run_id, run_dir)
    print(f"Log file: {run_dir / LOG_FILE_NAME}")
    return EXIT_OK
