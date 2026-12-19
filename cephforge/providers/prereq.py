"""Ceph prerequisite installation for provisioned nodes.

Prepares RHEL 9 / 10, CentOS Stream 9 and Rocky 10 nodes using ``dnf``,
``podman``, ``chrony`` and ``firewalld``.

Credentials (subscription-manager ``cdn``/``stage`` and container registries)
are read from the ``--credentials`` mapping and are never logged or placed in
exception messages. TLS certificates are always verified.
"""

import base64
import json
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from cephforge.core.exceptions import NodeError, SSHError, ValidationError
from cephforge.core.logger import get_logger
from cephforge.core.models import ClusterNode
from cephforge.core.ssh import run_on_nodes

log = get_logger("prereq")

CLOUD_INIT_READY_FILE = "/ceph-qa-ready"
CLOUD_INIT_WAIT_TIMEOUT = 1800
PODMAN_AUTH_PATH = "/etc/ceph/podman-auth.json"
DEFAULT_MAX_SESSIONS = 150
REBOOT_POLL_INTERVAL = 10
REBOOT_TIMEOUT = 300

CDN_REGISTRY_HOSTS: Tuple[str, ...] = (
    "registry.redhat.io",
    "cp.icr.io",
)

RPM_PACKAGES: Tuple[str, ...] = (
    "wget",
    "git-core",
    "python3-devel",
    "python3-pip",
    "chrony",
    "yum-utils",
    "net-tools",
    "lvm2",
    "podman",
    "rpcbind",
    "net-snmp-utils",
    "net-snmp",
    "kernel-modules-extra",
    "iproute-tc",
    "firewalld",
)

CLIENT_RPM_PACKAGES: Tuple[str, ...] = ("attr", "gcc")

# RHEL repository mappings (exact minor version, else major version).
RHEL_REPOS: Dict[str, Tuple[str, ...]] = {
    "9": ("rhel-9-for-x86_64-appstream-rpms", "rhel-9-for-x86_64-baseos-rpms"),
    "9.2": (
        "rhel-9-for-x86_64-appstream-aus-rpms",
        "rhel-9-for-x86_64-baseos-aus-rpms",
    ),
    "9.4": (
        "rhel-9-for-x86_64-appstream-aus-rpms",
        "rhel-9-for-x86_64-baseos-aus-rpms",
    ),
    "9.6": (
        "rhel-9-for-x86_64-appstream-eus-rpms",
        "rhel-9-for-x86_64-baseos-eus-rpms",
    ),
    "9.8": ("rhel-9-for-x86_64-appstream-rpms", "rhel-9-for-x86_64-baseos-rpms"),
    "10": ("rhel-10-for-x86_64-appstream-rpms", "rhel-10-for-x86_64-baseos-rpms"),
    "10.0": (
        "rhel-10-for-x86_64-appstream-eus-rpms",
        "rhel-10-for-x86_64-baseos-eus-rpms",
    ),
    "10.2": ("rhel-10-for-x86_64-appstream-rpms", "rhel-10-for-x86_64-baseos-rpms"),
}

_IPTABLES_DROP_RULES: Tuple[str, ...] = (
    "INPUT -j REJECT --reject-with icmp-host-prohibited",
)


@dataclass(frozen=True)
class PrereqPlan:
    """Resolved prerequisite installation plan handed to ``Provisioner``."""

    os_id: str
    version_id: str
    os_key: str
    repo_mode: str = "auto"
    repo_url: Optional[str] = None
    repo_id: Optional[str] = None
    ceph_base_image: Optional[str] = None
    os_upgrade: bool = True
    enable_fips: bool = False
    enable_firewall: bool = False
    podman_auth_content: Optional[str] = field(default=None, repr=False)
    local_repos: Tuple[str, ...] = ()


def resolve_os_key(os_conf: Mapping[str, Any]) -> Tuple[str, str, str]:
    """Return ``(os_id, version_id, os_key)`` derived from ``--os-conf``.

    For example, ``id: rhel`` and ``version_id: 9.9`` yields
    ``("rhel", "9.9", "rhel-9")``.

    Raises:
        ValidationError: If ``id`` or ``version_id`` is missing or unusable.
    """
    raw_id = os_conf.get("id")
    raw_version = os_conf.get("version_id")
    if not raw_id or not str(raw_id).strip():
        raise ValidationError("The OS configuration is missing the 'id' field.")
    if raw_version is None or not str(raw_version).strip():
        raise ValidationError("The OS configuration is missing the 'version_id' field.")

    os_id = str(raw_id).strip().lower()
    version_id = str(raw_version).strip()
    major = version_id.split(".", 1)[0]
    if not major.isdigit():
        raise ValidationError(
            "The OS configuration 'version_id' must start with a numeric major version."
        )
    return os_id, version_id, f"{os_id}-{major}"


def validate_repo_url(url: str, option: str = "--repo-url") -> str:
    """Validate that ``url`` is an http/https URL without credentials."""
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise ValidationError(f"{option} must be a valid http(s) URL.")
    if parts.username or parts.password:
        raise ValidationError(f"{option} must not contain credentials.")
    return url


def validate_podman_auth_file(path: Path) -> str:
    """Read and validate a local ``podman-auth.json`` file.

    Raises:
        ValidationError: When the file is missing, unreadable, invalid JSON,
            or lacks an ``auths`` mapping.
    """
    try:
        content = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValidationError(
            "Unable to read the file provided to --podman-auth-file."
        ) from exc
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValidationError(
            "The file provided to --podman-auth-file is not valid JSON."
        ) from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("auths"), dict):
        raise ValidationError(
            "The file provided to --podman-auth-file must contain an 'auths' object."
        )
    return content


def registry_host_from_image(image: Optional[str]) -> Optional[str]:
    """Extract the registry hostname from a container image reference."""
    if not image:
        return None
    ref = str(image).strip()
    if "/" not in ref:
        return None
    first = ref.split("/", 1)[0]
    if "." in first or ":" in first or first == "localhost":
        return first
    return None


def _cred_root(credentials: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return ``credentials['globals']`` when present, else ``credentials``."""
    globals_section = credentials.get("globals")
    if isinstance(globals_section, Mapping):
        return globals_section
    return credentials


def get_subscription_creds(
    credentials: Mapping[str, Any], server: str
) -> Optional[Mapping[str, Any]]:
    """Return ``cdn`` or ``stage`` subscription-manager credentials if present."""
    root = _cred_root(credentials)
    entry = root.get(f"{server}_credentials")
    if isinstance(entry, Mapping) and entry.get("username") and entry.get("password"):
        return entry
    return None


def get_local_repos(credentials: Mapping[str, Any], os_key: str) -> Tuple[str, ...]:
    """Return local mirror repo URLs configured for ``os_key``."""
    root = _cred_root(credentials)
    repo_section = root.get("repo")
    if not isinstance(repo_section, Mapping):
        return ()
    local_section = repo_section.get("local")
    if not isinstance(local_section, Mapping):
        return ()
    items = local_section.get(os_key)
    if isinstance(items, (list, tuple)):
        return tuple(str(item).strip() for item in items if str(item).strip())
    return ()


def get_registry_auths(
    credentials: Mapping[str, Any], hosts: Sequence[str]
) -> Dict[str, Dict[str, str]]:
    """Build podman ``auths`` dict for ``hosts`` found in ``credentials``."""
    root = _cred_root(credentials)
    registries = root.get("registries")
    if not isinstance(registries, Mapping):
        registries = {}

    auths: Dict[str, Dict[str, str]] = {}
    for host in dict.fromkeys(h for h in hosts if h):
        entry = registries.get(host)
        if not isinstance(entry, Mapping):
            continue
        user = entry.get("username")
        passwd = entry.get("password")
        if not user or not passwd:
            continue
        token = base64.b64encode(f"{user}:{passwd}".encode("utf-8")).decode("ascii")
        auths[host] = {"auth": token}
    return auths


def is_client_only(node: ClusterNode) -> bool:
    """True when ``node`` carries only the ``client`` role."""
    roles = node.roles.to_list(exclude_pool=True)
    return len(roles) == 1 and roles[0] == "client"


def wait_for_cloud_init(node: ClusterNode) -> None:
    """Wait until ``/ceph-qa-ready`` exists on ``node``."""
    log.info("Waiting for cloud-init on %s (%s)", node.id, node.hostname)
    node.exec_command(
        f"while [ ! -f {CLOUD_INIT_READY_FILE} ]; do sleep 15; done",
        timeout=CLOUD_INIT_WAIT_TIMEOUT,
    )


def configure_sshd(node: ClusterNode) -> None:
    """Set ``MaxSessions 150`` in ``/etc/ssh/sshd_config`` and restart ``sshd``."""
    cmd = (
        "sed -i '/MaxSessions*/d' /etc/ssh/sshd_config && "
        f"echo 'MaxSessions {DEFAULT_MAX_SESSIONS}' >> /etc/ssh/sshd_config && "
        "systemctl restart sshd"
    )
    node.exec_command(cmd, as_root=True)


def _register_subscription(node: ClusterNode, creds: Mapping[str, Any]) -> bool:
    """Register ``node`` with subscription-manager using ``creds``."""
    parts = [
        "subscription-manager register",
        "--force",
        f"--username {shlex.quote(str(creds['username']))}",
        f"--password {shlex.quote(str(creds['password']))}",
    ]
    if creds.get("serverurl"):
        parts.append(f"--serverurl {shlex.quote(str(creds['serverurl']))}")
    if creds.get("baseurl"):
        parts.append(f"--baseurl {shlex.quote(str(creds['baseurl']))}")
    _, _, status = node.exec_command(" ".join(parts), check_ec=False, as_root=True)
    return status == 0


def _enable_rhel_repos(node: ClusterNode, version_id: str) -> None:
    """Set the RHEL release version and enable BaseOS/AppStream repos."""
    major = version_id.split(".", 1)[0]
    repos = RHEL_REPOS.get(version_id) or RHEL_REPOS.get(major)
    if not repos:
        log.warning(
            "No RHEL repo mapping for version %s on node %s", version_id, node.id
        )
        return
    flags = " ".join(f"--enable={shlex.quote(repo)}" for repo in repos)
    node.exec_command(
        f"subscription-manager release --set {shlex.quote(version_id)} && "
        f"subscription-manager repos {flags}",
        as_root=True,
    )


def _add_local_repos(node: ClusterNode, repos: Sequence[str]) -> None:
    """Add local mirror repositories via ``dnf config-manager``."""
    for repo in repos:
        node.exec_command(
            f"dnf config-manager --add-repo {shlex.quote(repo)}",
            as_root=True,
        )


def configure_os_repos(
    node: ClusterNode, plan: PrereqPlan, credentials: Mapping[str, Any]
) -> None:
    """Configure OS repositories on ``node`` according to ``plan.repo_mode``."""
    mode = plan.repo_mode
    if mode == "skip":
        log.info("Skipping OS repo setup on %s (repo-mode=skip)", node.id)
        return

    if mode == "local":
        if not plan.local_repos:
            raise ValidationError(
                f"--repo-mode local requires local repositories for {plan.os_key} "
                "in --credentials."
            )
        _add_local_repos(node, plan.local_repos)
        return

    if mode in ("cdn", "stage"):
        creds = get_subscription_creds(credentials, mode)
        if not creds:
            raise ValidationError(
                f"--repo-mode {mode} requires {mode}_credentials in --credentials."
            )
        if not _register_subscription(node, creds):
            raise NodeError(f"Failed to register {node.id} with {mode} subscription.")
        _enable_rhel_repos(node, plan.version_id)
        return

    # auto mode: RHEL uses cdn/stage if configured, else local if configured, else skip.
    if plan.os_id == "rhel":
        for server in ("cdn", "stage"):
            creds = get_subscription_creds(credentials, server)
            if creds and _register_subscription(node, creds):
                _enable_rhel_repos(node, plan.version_id)
                return
        if plan.local_repos:
            _add_local_repos(node, plan.local_repos)
            return
    log.info("No OS subscription/local repo action needed on %s", node.id)


def configure_ceph_repo(node: ClusterNode, plan: PrereqPlan) -> None:
    """Install the Ceph repository (``.repo`` URL, ``baseurl`` or RHSM repo ID)."""
    if plan.repo_id:
        log.info("Enabling Ceph repo id %s on %s", plan.repo_id, node.id)
        node.exec_command(
            f"subscription-manager repos --enable={shlex.quote(plan.repo_id)}",
            as_root=True,
        )
        return

    if not plan.repo_url:
        return

    url = plan.repo_url
    log.info("Adding Ceph repo %s on %s", url, node.id)
    if url.rstrip("/").endswith(".repo"):
        node.exec_command(
            f"curl -fsSL -o /etc/yum.repos.d/ceph.repo {shlex.quote(url)}",
            as_root=True,
        )
    else:
        node.exec_command(
            f"dnf config-manager --add-repo {shlex.quote(url)}",
            as_root=True,
        )
    node.exec_command("dnf makecache", check_ec=False, as_root=True)


def install_packages(node: ClusterNode, plan: PrereqPlan) -> None:
    """Upgrade OS packages (optional) and install Ceph prerequisite RPMs."""
    if plan.os_upgrade:
        node.exec_command("dnf -y upgrade", check_ec=False, as_root=True)
    else:
        log.info("Skipping OS upgrade on %s (os-upgrade=false)", node.id)

    packages = " ".join(RPM_PACKAGES)
    node.exec_command(
        f"dnf install --setopt install_weak_deps=False -y {packages}",
        as_root=True,
    )

    if is_client_only(node):
        client_pkgs = " ".join(CLIENT_RPM_PACKAGES)
        node.exec_command(f"dnf install -y {client_pkgs}", as_root=True)
        node.exec_command("pip3 install crefi", as_root=True)

    node.exec_command("dnf clean all", as_root=True)


def _reboot_and_reconnect(
    node: ClusterNode,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Reboot ``node`` and wait until SSH reconnects."""
    log.info("Rebooting %s (%s)", node.id, node.hostname)
    node.exec_command("reboot", check_ec=False, as_root=True)
    node.close()
    sleep_fn(REBOOT_POLL_INTERVAL)
    deadline = time.monotonic() + REBOOT_TIMEOUT
    while True:
        try:
            node.connect(root=True)
            return
        except SSHError:
            if time.monotonic() >= deadline:
                raise NodeError(
                    f"Node {node.id} ({node.hostname}) did not reconnect after reboot."
                ) from None
            sleep_fn(REBOOT_POLL_INTERVAL)


def ensure_netem_qdisc(
    node: ClusterNode,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Reboot ``node`` only when ``netem`` qdisc is not loaded on default route."""
    out, _, status = node.exec_command(
        "tc qdisc show dev $(ip route show | awk '/default/ { print $5 }' | uniq)",
        check_ec=False,
        as_root=True,
    )
    if status == 0 and "netem" in out:
        return
    log.info("netem qdisc not loaded on %s; rebooting", node.id)
    _reboot_and_reconnect(node, sleep_fn=sleep_fn)


def configure_system(
    node: ClusterNode,
    plan: PrereqPlan,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Configure chrony, iptables, optional FIPS, optional firewall and coredump."""
    node.exec_command("systemctl enable --now chronyd", check_ec=False, as_root=True)

    for rule in _IPTABLES_DROP_RULES:
        node.exec_command(
            f"$(which iptables) -D {rule} 2>/dev/null",
            check_ec=False,
            as_root=True,
        )

    if plan.enable_fips:
        node.exec_command("fips-mode-setup --enable", as_root=True)
        _reboot_and_reconnect(node, sleep_fn=sleep_fn)
        out, _, status = node.exec_command(
            "fips-mode-setup --check", check_ec=False, as_root=True
        )
        if status != 0 or "enabled" not in out.lower():
            raise NodeError(f"FIPS mode is not enabled on {node.id} after reboot.")
        log.info("FIPS mode enabled on %s", node.id)

    if plan.enable_firewall:
        node.exec_command("systemctl start firewalld", as_root=True)
        out, _, status = node.exec_command(
            "systemctl is-active firewalld", check_ec=False, as_root=True
        )
        if status != 0 or out.strip() != "active":
            raise NodeError(f"firewalld is not active on {node.id}.")
        log.info("firewalld is active on %s", node.id)

    node.exec_command(
        "mkdir -p /etc/systemd/coredump.conf.d && "
        "systemctl enable --now systemd-coredump.socket",
        check_ec=False,
        as_root=True,
    )


def configure_registry_auth(
    node: ClusterNode, plan: PrereqPlan, credentials: Mapping[str, Any]
) -> None:
    """Write container registry auth files (mode 0600) to ``node``."""
    if plan.podman_auth_content is not None:
        node.exec_command("mkdir -p /etc/ceph", as_root=True)
        node.root_connection.write_file(
            PODMAN_AUTH_PATH, plan.podman_auth_content, mode=0o600
        )
        log.info("Distributed podman auth file to %s", node.id)
        return

    hosts: List[str] = list(CDN_REGISTRY_HOSTS)
    image_host = registry_host_from_image(plan.ceph_base_image)
    if image_host:
        hosts.append(image_host)

    auths = get_registry_auths(credentials, hosts)
    if not auths:
        log.info("No registry credentials matched for %s; skipping auth setup", node.id)
        return

    payload = json.dumps({"auths": auths}, indent=4)
    node.exec_command(
        "mkdir -p /etc/ceph /root/.docker /home/cephuser/.docker", as_root=True
    )
    node.root_connection.write_file(PODMAN_AUTH_PATH, payload, mode=0o600)
    node.root_connection.write_file("/root/.docker/config.json", payload, mode=0o600)
    node.connection.write_file(
        "/home/cephuser/.docker/config.json", payload, mode=0o600
    )
    log.info("Wrote registry auth on %s for: %s", node.id, ", ".join(sorted(auths)))


def install_prereq_node(
    node: ClusterNode,
    plan: PrereqPlan,
    credentials: Mapping[str, Any],
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Run all prerequisite steps on one node."""
    wait_for_cloud_init(node)
    configure_sshd(node)
    configure_os_repos(node, plan, credentials)
    configure_ceph_repo(node, plan)
    install_packages(node, plan)
    ensure_netem_qdisc(node, sleep_fn=sleep_fn)
    configure_system(node, plan, sleep_fn=sleep_fn)
    configure_registry_auth(node, plan, credentials)


def run_prereq(
    nodes: Sequence[ClusterNode],
    plan: PrereqPlan,
    credentials: Mapping[str, Any],
    max_workers: Optional[int] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    """Install prerequisites concurrently on ``nodes``."""
    run_on_nodes(
        nodes,
        lambda node: install_prereq_node(node, plan, credentials, sleep_fn=sleep_fn),
        "Prerequisite installation",
        max_workers,
    )
