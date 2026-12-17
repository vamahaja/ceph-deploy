"""Argparse command line parser and entry point.

``main()`` exit codes: 0 success, 1 run failure, 2 usage or validation error,
130 interrupted (systems that were created are kept). Messages printed to the
user never contain secrets; details go to the log file.
"""

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from ceph_deploy.config import (
    RunInputs,
    expand_path,
    load_yaml_mapping,
    parse_custom_config,
    prepare_vm_confs,
    read_ssh_pub_key,
    resolve_ssh_pub_key_path,
    validate_conf,
    validate_vm_conf,
)
from ceph_deploy.exceptions import CephDeployError, ValidationError
from ceph_deploy.logger import (
    LOG_FILE_NAME,
    LOG_LEVELS,
    create_run_dir,
    generate_run_id,
    get_logger,
    setup_logger,
)
from ceph_deploy.providers.factory import registered_providers
from ceph_deploy.provisioner import Provisioner

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = 130

OCPVIRT_CONF_DIR = (
    Path(__file__).resolve().parent.parent / "conf" / "providers" / "ocpvirt"
)

_NAMESPACE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")
_ENV_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")
_CUSTOM_CONFIG_ARG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*=")


def _custom_config_arg(value: str) -> str:
    """argparse type for ``--custom-config``; never echoes the value."""
    if not _CUSTOM_CONFIG_ARG_RE.match(value):
        raise argparse.ArgumentTypeError(
            "expected KEY=VALUE where KEY contains only letters, digits, "
            "'_', '.' or '-'"
        )
    return value


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for run.py."""
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="Provision the systems of Ceph test clusters.",
    )
    required = parser.add_argument_group("required arguments")
    required.add_argument(
        "--topology",
        required=True,
        metavar="FILE",
        help="Cluster topology file.",
    )
    required.add_argument(
        "--provider",
        required=True,
        choices=registered_providers(),
        help="Provider type.",
    )
    required.add_argument(
        "--os-conf",
        required=True,
        metavar="FILE",
        help="OS configuration file.",
    )
    required.add_argument(
        "--env",
        required=True,
        metavar="NAME",
        help="Environment name used for the instances ('.' is replaced by '-').",
    )

    parser.add_argument(
        "--credentials",
        required=True,
        metavar="FILE",
        help="Credentials file.",
    )
    parser.add_argument(
        "--ssh-private-key",
        metavar="PATH",
        help="Private key used to access the systems as cephuser.",
    )
    parser.add_argument(
        "--ssh-pub-key",
        metavar="PATH",
        help="Public key authorized for cephuser and root on the systems "
        "(default: <ssh-private-key>.pub).",
    )
    parser.add_argument(
        "-c",
        "--custom-config",
        action="append",
        default=[],
        type=_custom_config_arg,
        metavar="KEY=VALUE",
        help="Provisioning option of the provider, e.g. ocpvirt_namespace "
        "(mandatory for ocpvirt). Repeatable.",
    )
    parser.add_argument(
        "--strict-host-key-checking",
        action="store_true",
        help="Reject SSH host keys that are not already known instead of "
        "accepting the keys of newly created systems (default: accept).",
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


def _require_file(path: Any, option: str) -> Path:
    """Return the expanded path of an existing regular file."""
    resolved = expand_path(path)
    if not resolved.is_file():
        raise ValidationError(f"The file provided to {option} does not exist.")
    return resolved


def _validate_ocpvirt_namespace(custom_config: Dict[str, str]) -> None:
    """Require ``ocpvirt_namespace`` and its namespace config file."""
    namespace = custom_config.get("ocpvirt_namespace")
    if not namespace:
        raise ValidationError(
            "ocpvirt requires --custom-config ocpvirt_namespace=<name>."
        )
    if not _NAMESPACE_RE.match(namespace):
        raise ValidationError(
            "ocpvirt_namespace may only contain letters, digits, '_' and '-' "
            "(at most 63 characters, starting with a letter or digit)."
        )
    if not (OCPVIRT_CONF_DIR / f"{namespace}.yaml").is_file():
        raise ValidationError(
            "OCP Virt namespace config "
            f"conf/providers/ocpvirt/{namespace}.yaml not found."
        )


def validate_inputs(args: argparse.Namespace) -> RunInputs:
    """Validate parsed arguments before any resource is touched.

    Returns:
        :class:`RunInputs` with expanded paths and the resolved options.

    Raises:
        ValidationError: When an input is missing or the combination is
            unusable. Messages name options only, never file contents.
    """
    provider = args.provider
    if provider not in registered_providers():
        supported = ", ".join(registered_providers())
        raise ValidationError(
            f"Unsupported provider. Supported providers are: {supported}"
        )

    topology = _require_file(args.topology, "--topology")
    os_conf = _require_file(args.os_conf, "--os-conf")
    credentials = _require_file(args.credentials, "--credentials")

    env = (args.env or "").replace(".", "-")
    if not _ENV_RE.match(env):
        raise ValidationError(
            "--env must be 1-63 characters of letters, digits, '_', '-' "
            "or '.', starting with a letter or digit."
        )

    custom_config = parse_custom_config(args.custom_config)
    if provider == "ocpvirt":
        _validate_ocpvirt_namespace(custom_config)

    ssh_private_key = None
    if args.ssh_private_key:
        ssh_private_key = _require_file(args.ssh_private_key, "--ssh-private-key")
    ssh_pub_key = None
    if args.ssh_private_key or args.ssh_pub_key:
        ssh_pub_key = resolve_ssh_pub_key_path(args.ssh_private_key, args.ssh_pub_key)

    return RunInputs(
        provider=provider,
        topology=topology,
        os_conf=os_conf,
        env=env,
        credentials=credentials,
        ssh_private_key=ssh_private_key,
        ssh_pub_key=ssh_pub_key,
        custom_config=custom_config,
        strict_host_key_checking=bool(args.strict_host_key_checking),
    )


@dataclass
class PreparedRun:
    """Loaded and validated run data handed to the provisioner."""

    topology: Dict[str, Any]
    os_conf: Dict[str, Any]
    credentials: Dict[str, Any]
    ssh_pub_key: Optional[str]

    @property
    def conf(self) -> Dict[str, Any]:
        return self.topology

    @property
    def vm_conf(self) -> Dict[str, Any]:
        return self.os_conf

    @property
    def cloud_cred(self) -> Dict[str, Any]:
        return self.credentials


def prepare_run(inputs: RunInputs, run_dir: Path) -> PreparedRun:
    """Load the YAML inputs, validate them and prepare the OS configurations.

    The credentials are only checked to be a YAML mapping here; their
    content is interpreted by the provider. The SSH public key is authorized
    in the OS configurations (copies are written to ``run_dir``).
    """
    logger = get_logger("cli")
    ssh_pub_key = None
    if inputs.ssh_pub_key:
        ssh_pub_key = read_ssh_pub_key(inputs.ssh_private_key, inputs.ssh_pub_key)

    topology = load_yaml_mapping(inputs.topology, "--topology")
    os_conf = load_yaml_mapping(inputs.os_conf, "--os-conf")
    credentials = load_yaml_mapping(inputs.credentials, "--credentials")

    logger.info(
        "Provider: %s, topology: %s, OS configuration: %s, env: %s",
        inputs.provider,
        inputs.topology,
        inputs.os_conf,
        inputs.env,
    )
    if inputs.custom_config:
        logger.info("Custom config keys: %s", ", ".join(sorted(inputs.custom_config)))

    validate_conf(topology)
    validate_vm_conf(os_conf, inputs.provider)

    prepare_vm_confs(topology, os_conf, ssh_pub_key, run_dir)
    return PreparedRun(topology, os_conf, credentials, ssh_pub_key)


def main(argv: Optional[List[str]] = None) -> int:
    """Run the tool; returns the exit code (see the module docstring)."""
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE

    try:
        inputs = validate_inputs(args)
    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    try:
        run_id = generate_run_id()
        run_dir = create_run_dir(run_id, args.log_dir)
        logger = setup_logger(run_dir, args.log_level, args.disable_console_log)
    except CephDeployError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE if isinstance(exc, ValidationError) else EXIT_FAILURE

    logger.info("Run id: %s, run directory: %s", run_id, run_dir)
    try:
        prepared = prepare_run(inputs, run_dir)
        return Provisioner(inputs, prepared, run_dir, logger, run_id).run()
    except CephDeployError as exc:
        logger.error("Run failed: %s", exc)
        logger.debug("Details", exc_info=True)
        if args.disable_console_log:
            print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE if isinstance(exc, ValidationError) else EXIT_FAILURE
    except KeyboardInterrupt:
        logger.error("Run interrupted")
        print(
            "Interrupted. Systems that were already created were NOT deleted; "
            f"see {run_dir / LOG_FILE_NAME} and remove them manually.",
            file=sys.stderr,
        )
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
