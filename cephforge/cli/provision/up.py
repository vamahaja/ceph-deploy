"""The ``provision up`` command: arguments, validation and the run.

``run()`` exit codes: 0 success, 1 run failure, 2 usage or validation error,
130 interrupted (systems that were created are kept). Messages printed to the
user never contain secrets; details go to the log file.
"""

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict

from cephforge.cli.exit_codes import (
    EXIT_FAILURE,
    EXIT_INTERRUPTED,
    EXIT_USAGE,
)
from cephforge.core.config import (
    REPO_MODES,
    PrereqInputs,
    RunInputs,
    expand_path,
    parse_bool_flag,
    parse_custom_config,
    prepare_run,
    provider_conf_dir,
    resolve_ssh_pub_key_path,
    resolve_use_ipv6,
)
from cephforge.core.exceptions import CephForgeError, ValidationError
from cephforge.core.logger import (
    LOG_FILE_NAME,
    LOG_LEVELS,
    create_run_dir,
    generate_run_id,
    setup_logger,
)
from cephforge.manifest.client import fetch_manifest, parse_records
from cephforge.manifest.config import load_config as load_manifest_config
from cephforge.manifest.filters import filter_records
from cephforge.manifest.models import FLAVORS, NAME_RE
from cephforge.providers.factory import registered_providers
from cephforge.providers.prereq import (
    PrereqPlan,
    get_local_repos,
    resolve_os_key,
    validate_podman_auth_file,
    validate_repo_url,
)
from cephforge.providers.provisioner import Provisioner

OCPVIRT_CONF_DIR = provider_conf_dir("ocpvirt")

_NAMESPACE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")
_ENV_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")
_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,254}$")
_CUSTOM_CONFIG_ARG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*=")


def _custom_config_arg(value: str) -> str:
    """argparse type for ``--custom-config``; never echoes the value."""
    if not _CUSTOM_CONFIG_ARG_RE.match(value):
        raise argparse.ArgumentTypeError(
            "expected KEY=VALUE where KEY contains only letters, digits, "
            "'_', '.' or '-'"
        )
    return value


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the arguments of ``provision up`` to ``parser``."""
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
        "--output-cluster-conf",
        required=True,
        metavar="PATH",
        help="File to which the generated cluster-conf YAML, listing the "
        "provisioned systems, is written.",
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
        "--image",
        help="Image for the instances; overrides the image of the OS "
        "configuration. Image name for ibmc and ocpvirt, positive numeric image "
        "id for onecloud.",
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
        help="Provisioning option of the provider, e.g. ibmc_vpc, onecloud_site, "
        "ocpvirt_namespace (mandatory for ocpvirt) or use_ipv6. Repeatable.",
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
        help="Directory for the log file (default: <tmp>/cephforge-run-<run id>).",
    )
    parser.add_argument(
        "--disable-console-log",
        action="store_true",
        help="Write logs to the log file only.",
    )

    prereq = parser.add_argument_group("prerequisites")
    prereq.add_argument(
        "--install-prereq",
        default="true",
        metavar="BOOL",
        help="Run Ceph prerequisite installation after SSH connect "
        "(yes|no|0|1|true|false, default: %(default)s).",
    )
    prereq.add_argument(
        "--flavor",
        choices=FLAVORS,
        help="Ceph build flavor for manifest lookup (community, redhat or ibm).",
    )
    prereq.add_argument(
        "--release",
        metavar="NAME",
        help="Manifest release name (e.g. squid, tentacle, 8.1, 9.0, 10.0).",
    )
    prereq.add_argument(
        "--build",
        default="latest",
        metavar="NAME",
        help="Manifest build section (default: %(default)s).",
    )
    prereq.add_argument(
        "--datacenter",
        default="default",
        metavar="NAME",
        help="Datacenter key in the manifest (default: %(default)s).",
    )
    prereq.add_argument(
        "--repo-url",
        metavar="URL",
        help="Explicit Ceph .repo file URL or baseurl directory. "
        "Mutually exclusive with --flavor/--release.",
    )
    prereq.add_argument(
        "--ceph-base-image",
        metavar="IMAGE",
        help="Ceph container image reference; overrides images.ceph-base from "
        "the manifest and is used for registry auth lookup.",
    )
    prereq.add_argument(
        "--repo-mode",
        choices=REPO_MODES,
        default="auto",
        help="OS repository/subscription mode (default: %(default)s).",
    )
    prereq.add_argument(
        "--os-upgrade",
        default="true",
        metavar="BOOL",
        help="Run dnf -y upgrade (yes|no|0|1|true|false, default: %(default)s).",
    )
    prereq.add_argument(
        "--enable-fips",
        default="false",
        metavar="BOOL",
        help="Enable FIPS mode, reboot and verify "
        "(yes|no|0|1|true|false, default: %(default)s).",
    )
    prereq.add_argument(
        "--enable-firewall",
        default="false",
        metavar="BOOL",
        help="Start firewalld and verify it is active "
        "(yes|no|0|1|true|false, default: %(default)s).",
    )
    prereq.add_argument(
        "--podman-auth-file",
        metavar="FILE",
        help="Local podman-auth.json copied to /etc/ceph/podman-auth.json (mode 0600).",
    )


def _require_file(path: Any, option: str) -> Path:
    """Return the expanded path of an existing regular file."""
    resolved = expand_path(path)
    if not resolved.is_file():
        raise ValidationError(f"The file provided to {option} does not exist.")
    return resolved


def _check_output_cluster_conf(
    output_cluster_conf: Path, inputs: Dict[str, Path]
) -> None:
    """Fail unless the output file can be written without clobbering an input."""
    resolved = output_cluster_conf.resolve()
    for option, path in inputs.items():
        if resolved == path.resolve():
            raise ValidationError(
                f"--output-cluster-conf must not resolve to the same file as {option}."
            )

    if resolved.is_dir():
        raise ValidationError(
            "--output-cluster-conf must be a file path, not a directory."
        )

    ancestor = resolved.parent
    while not ancestor.exists() and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    if not ancestor.is_dir() or not os.access(ancestor, os.W_OK | os.X_OK):
        raise ValidationError("The directory of --output-cluster-conf is not writable.")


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


def _validate_prereq_inputs(args: argparse.Namespace) -> PrereqInputs:
    """Validate prerequisite arguments and return :class:`PrereqInputs`."""
    enabled = parse_bool_flag(
        getattr(args, "install_prereq", "true"), "--install-prereq"
    )
    os_upgrade = parse_bool_flag(getattr(args, "os_upgrade", "true"), "--os-upgrade")
    enable_fips = parse_bool_flag(
        getattr(args, "enable_fips", "false"), "--enable-fips"
    )
    enable_firewall = parse_bool_flag(
        getattr(args, "enable_firewall", "false"), "--enable-firewall"
    )
    repo_mode = getattr(args, "repo_mode", "auto") or "auto"
    if repo_mode not in REPO_MODES:
        raise ValidationError(
            f"Unsupported --repo-mode. Supported modes: {', '.join(REPO_MODES)}."
        )

    flavor = getattr(args, "flavor", None)
    release = getattr(args, "release", None)
    build = getattr(args, "build", "latest") or "latest"
    datacenter = getattr(args, "datacenter", "default") or "default"
    repo_url = getattr(args, "repo_url", None)
    ceph_base_image = getattr(args, "ceph_base_image", None)

    if repo_url and (flavor or release):
        raise ValidationError(
            "--repo-url is mutually exclusive with --flavor and --release."
        )
    if bool(flavor) != bool(release):
        raise ValidationError("--flavor and --release must be provided together.")
    if flavor and flavor not in FLAVORS:
        raise ValidationError(
            f"Unsupported --flavor. Supported flavors: {', '.join(FLAVORS)}."
        )
    if release and not NAME_RE.match(release):
        raise ValidationError("--release contains unsupported characters.")
    if not NAME_RE.match(build):
        raise ValidationError("--build contains unsupported characters.")
    if not NAME_RE.match(datacenter):
        raise ValidationError("--datacenter contains unsupported characters.")
    if repo_url:
        repo_url = validate_repo_url(repo_url, "--repo-url")

    podman_auth_file = None
    raw_auth_file = getattr(args, "podman_auth_file", None)
    if raw_auth_file:
        podman_auth_file = _require_file(raw_auth_file, "--podman-auth-file")
        validate_podman_auth_file(podman_auth_file)

    return PrereqInputs(
        enabled=enabled,
        flavor=flavor,
        release=release,
        build=build,
        datacenter=datacenter,
        repo_url=repo_url,
        ceph_base_image=ceph_base_image,
        repo_mode=repo_mode,
        os_upgrade=os_upgrade,
        enable_fips=enable_fips,
        enable_firewall=enable_firewall,
        podman_auth_file=podman_auth_file,
    )


def _resolve_prereq_plan(
    prereq: PrereqInputs,
    prepared: Any,
    logger: Any,
) -> PrereqPlan:
    """Resolve OS key, manifest repo/image and local repos into a PrereqPlan."""
    os_id, version_id, os_key = resolve_os_key(prepared.os_conf)
    repo_url = prereq.repo_url
    repo_id = None
    ceph_base_image = prereq.ceph_base_image

    if prereq.flavor and prereq.release:
        manifest_cfg = load_manifest_config()
        data = fetch_manifest(manifest_cfg, prereq.flavor, prereq.release)
        if data is None:
            raise ValidationError(
                f"No {prereq.flavor} manifest found for release {prereq.release!r}."
            )
        records = parse_records(prereq.flavor, prereq.release, data)
        matched = filter_records(
            records,
            build=prereq.build,
            os_name=os_key,
            datacenter=prereq.datacenter,
        )
        if not matched:
            matched = filter_records(records, build=prereq.build, os_name=os_key)
        if not matched:
            raise ValidationError(
                f"No {prereq.flavor} {prereq.release} build {prereq.build!r} "
                f"matches OS {os_key!r}."
            )
        record = matched[0]
        dc_repos = record.repositories.get(prereq.datacenter) or {}
        repo_url = dc_repos.get(os_key)
        if not repo_url and record.repositories:
            first_dc = next(iter(record.repositories.values()))
            repo_url = first_dc.get(os_key)
        repo_id = record.repo_ids.get(os_key)
        if not ceph_base_image:
            ceph_base_image = record.images.get("ceph-base")
        logger.info(
            "Resolved manifest %s/%s (%s) for %s: repo_url=%s, repo_id=%s",
            record.flavor,
            record.release,
            record.build,
            os_key,
            bool(repo_url),
            bool(repo_id),
        )

    podman_auth_content = None
    if prereq.podman_auth_file:
        podman_auth_content = validate_podman_auth_file(prereq.podman_auth_file)

    return PrereqPlan(
        os_id=os_id,
        version_id=version_id,
        os_key=os_key,
        repo_mode=prereq.repo_mode,
        repo_url=repo_url,
        repo_id=repo_id,
        ceph_base_image=ceph_base_image,
        os_upgrade=prereq.os_upgrade,
        enable_fips=prereq.enable_fips,
        enable_firewall=prereq.enable_firewall,
        podman_auth_content=podman_auth_content,
        local_repos=get_local_repos(prepared.credentials, os_key),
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

    output_cluster_conf = expand_path(args.output_cluster_conf).absolute()
    _check_output_cluster_conf(
        output_cluster_conf,
        {
            "--topology": topology,
            "--os-conf": os_conf,
            "--credentials": credentials,
        },
    )

    env = (args.env or "").replace(".", "-")
    if not _ENV_RE.match(env):
        raise ValidationError(
            "--env must be 1-63 characters of letters, digits, '_', '-' "
            "or '.', starting with a letter or digit."
        )

    custom_config = parse_custom_config(args.custom_config)
    if provider == "ocpvirt":
        _validate_ocpvirt_namespace(custom_config)

    image = args.image
    if image is not None:
        if not _IMAGE_RE.match(image):
            raise ValidationError("--image contains unsupported characters.")
        if provider == "onecloud" and not (image.isdigit() and int(image) >= 1):
            raise ValidationError(
                "onecloud requires --image to be a positive numeric image id."
            )

    ssh_private_key = None
    if args.ssh_private_key:
        ssh_private_key = _require_file(args.ssh_private_key, "--ssh-private-key")
    ssh_pub_key = None
    if args.ssh_private_key or args.ssh_pub_key:
        ssh_pub_key = resolve_ssh_pub_key_path(args.ssh_private_key, args.ssh_pub_key)

    prereq = _validate_prereq_inputs(args)

    return RunInputs(
        provider=provider,
        topology=topology,
        os_conf=os_conf,
        output_cluster_conf=output_cluster_conf,
        env=env,
        credentials=credentials,
        image=image,
        ssh_private_key=ssh_private_key,
        ssh_pub_key=ssh_pub_key,
        custom_config=custom_config,
        use_ipv6=resolve_use_ipv6(custom_config),
        strict_host_key_checking=bool(args.strict_host_key_checking),
        prereq=prereq,
    )


def run(args: argparse.Namespace) -> int:
    """Run ``provision up``; returns the exit code (see the module docstring)."""
    try:
        inputs = validate_inputs(args)
    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    try:
        run_id = generate_run_id()
        run_dir = create_run_dir(run_id, args.log_dir)
        logger = setup_logger(run_dir, args.log_level, args.disable_console_log)
    except CephForgeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE if isinstance(exc, ValidationError) else EXIT_FAILURE

    logger.info("Run id: %s, run directory: %s", run_id, run_dir)
    try:
        prepared = prepare_run(inputs, run_dir)
        prereq_plan = None
        if inputs.prereq and inputs.prereq.enabled:
            prereq_plan = _resolve_prereq_plan(inputs.prereq, prepared, logger)
        return Provisioner(
            inputs,
            prepared,
            run_dir,
            logger,
            run_id,
            prereq_plan=prereq_plan,
        ).run()
    except CephForgeError as exc:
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
