"""CloudProvider abstract base class, VMNode contract and SSHSettings.

:class:`VMNode` is the minimum contract any provider VM object must satisfy so
the provisioner can report the systems without caring which cloud it is on.

:class:`CloudProvider` is the ABC every cloud provider subclasses.

:class:`SSHSettings` is a dataclass that providers return from
:meth:`CloudProvider.ssh_settings`.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ceph_deploy.models import RolesContainer

# Default wait (seconds) between VM creation and first SSH attempt.
DEFAULT_POST_CREATE_WAIT = 15


class VMNode:
    """Structural contract for provider VM objects.

    Provider-specific VM classes (``OcpVirtNode``, …) must expose at least
    these attributes. No formal interface enforcement is done here so provider
    classes can remain plain or @dataclass, as preferred.

    Required attributes
    -------------------
    ip_address : str
        Primary IPv4 address of the VM.
    hostname : str
        Hostname (or VM name) as reported by the cloud.
    subnet : str
        IPv4 network CIDR of the node.
    role : RolesContainer
        Roles assigned to the node (from cluster conf).
    no_of_volumes : int
        Number of data volumes attached (beyond the boot disk).
    id : str
        Node id from the cluster conf (e.g. ``node1``).

    Optional attributes
    -------------------
    ipv6_address : str | None
    ipv6_subnet : str | None
    vmname : str | None
        VM name as displayed in the cloud console.  When absent, ``hostname``
        is used.

    Methods
    -------
    delete()
        Best-effort teardown.  Providers call this in their retry/cleanup
        handlers; it should not raise on a double-delete.
    """

    # These class-level annotations serve as documentation only.
    ip_address: str
    hostname: str
    subnet: str
    role: RolesContainer
    no_of_volumes: int
    id: str
    ipv6_address: Optional[str]
    ipv6_subnet: Optional[str]
    vmname: Optional[str]

    def delete(self) -> None:  # pragma: no cover
        """Tear down the VM (best-effort)."""
        raise NotImplementedError


@dataclass
class SSHSettings:
    """SSH credentials a provider returns for each VM.

    Fields
    ------
    username : str
        Non-root SSH user (e.g. ``cephuser``).
    root_username : str
        User with root rights (default ``root``).
    private_key_path : str
        Path to the private key used to log in.
    private_key_password : str
        Passphrase for the private key (empty string when unprotected).
    bootstrap_key_path : str
        Path to a one-time bootstrap key (OneCloud only; empty otherwise).
    bootstrap_key_password : str
        Passphrase for the bootstrap key (empty string when unused).
    """

    username: str
    root_username: str = "root"
    private_key_path: str = ""
    private_key_password: str = field(default="", repr=False)
    bootstrap_key_path: str = ""
    bootstrap_key_password: str = field(default="", repr=False)


class CloudProvider(ABC):
    """Abstract base class for all cloud providers.

    Class attributes
    ----------------
    name : str
        Cloud name as used by ``--cloud`` (e.g. ``"ibmc"``, ``"ocpvirt"``).
    post_create_wait_seconds : int
        Seconds to wait after VM creation before attempting SSH.
        Defaults to :data:`DEFAULT_POST_CREATE_WAIT` (15 s).
    """

    name: str
    post_create_wait_seconds: int = DEFAULT_POST_CREATE_WAIT

    @abstractmethod
    def validate_credentials(self) -> None:
        """Raise :class:`~ceph_deploy.exceptions.ValidationError` on bad creds.

        Called before any VMs are created so the user gets an early failure
        with a clear message rather than a mid-run crash.
        """

    @abstractmethod
    def create_nodes(
        self,
        cluster_conf: Dict[str, Any],
        vm_conf: Dict[str, Any],
        run_id: str,
        instances_name: Optional[str],
        custom_config: Optional[Dict[str, str]],
    ) -> Dict[str, Any]:
        """Create all VMs for one cluster and return a node-key → VMNode dict.

        Args:
            cluster_conf: The ``ceph-cluster`` mapping from the cluster conf.
            vm_conf: The loaded VM configuration mapping.
            run_id: Unique run id (e.g. ``"20DBDH"``).
            instances_name: Optional ``--instances-name`` prefix.
            custom_config: Parsed ``--custom-config`` values.

        Returns:
            Mapping of node-key (e.g. ``"node1"``) to a :class:`VMNode`.
        """
