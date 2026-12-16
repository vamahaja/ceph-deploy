"""CloudProvider abstract base class and the VMNode contract.

:class:`VMNode` is the minimum contract any provider VM object must satisfy so
the provisioner can report the systems without caring which cloud it is on.

:class:`CloudProvider` is the ABC every cloud provider subclasses.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

from ceph_deploy.models import RolesContainer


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


class CloudProvider(ABC):
    """Abstract base class for all cloud providers.

    Class attributes
    ----------------
    name : str
        Cloud name as used by ``--cloud`` (e.g. ``"ocpvirt"``).
    """

    name: str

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
