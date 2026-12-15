"""Argparse command line parser and entry point.

``main()`` exit codes: 0 success, 1 run failure, 2 usage or validation error,
130 interrupted. Messages printed to the user never contain secrets; details
go to the log file.
"""

import argparse
import sys
from typing import List, Optional

from ceph_deploy.config import (
    SUPPORTED_CLOUDS,
    load_yaml_mapping,
    validate_conf,
    validate_vm_conf,
)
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
EXIT_INTERRUPTED = 130


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for run.py."""
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="Validate the inputs of a Ceph test cluster deployment.",
    )
    required = parser.add_argument_group("required arguments")
    required.add_argument(
        "--cluster-conf",
        required=True,
        metavar="FILE",
        help="Cluster configuration file.",
    )
    required.add_argument(
        "--cloud",
        required=True,
        choices=SUPPORTED_CLOUDS,
        help="Cloud type.",
    )
    required.add_argument(
        "--vm-conf",
        required=True,
        metavar="FILE",
        help="VM configuration file.",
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
    try:
        conf = load_yaml_mapping(args.cluster_conf, "--cluster-conf")
        validate_conf(conf)
        vm_conf = load_yaml_mapping(args.vm_conf, "--vm-conf")
        validate_vm_conf(vm_conf, args.cloud)
    except CephDeployError as exc:
        logger.error("Validation failed: %s", exc)
        logger.debug("Details", exc_info=True)
        if args.disable_console_log:
            print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE if isinstance(exc, ValidationError) else EXIT_FAILURE
    except KeyboardInterrupt:
        logger.error("Run interrupted")
        print("Interrupted.", file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as exc:
        logger.error("Run failed: unexpected error (%s)", type(exc).__name__)
        logger.debug("Details", exc_info=True)
        print(
            "error: the run failed unexpectedly; see "
            f"{run_dir / LOG_FILE_NAME} (re-run with --log-level debug for "
            "details).",
            file=sys.stderr,
        )
        return EXIT_FAILURE

    print("The cluster and VM configurations are valid.")
    return EXIT_OK
