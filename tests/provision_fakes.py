"""Fakes shared by the provisioner and CLI tests (no network)."""

from typing import Any, Dict, List, Optional

from ceph_deploy.exceptions import NodeError
from ceph_deploy.models import RolesContainer
from ceph_deploy.providers.base import CloudProvider


class FakeVM:
    """Provider VM object with the attributes of the VMNode contract."""

    def __init__(
        self,
        node_id,
        ip_address,
        roles=None,
        volumes=0,
        subnet="10.1.0.0/24",
        hostname=None,
    ):
        self.id = node_id
        self.ip_address = ip_address
        self.hostname = hostname or f"{node_id}-vm"
        self.vmname = self.hostname
        self.subnet = subnet
        self.role = RolesContainer(roles)
        self.no_of_volumes = volumes
        self.ipv6_address = None
        self.ipv6_subnet = None
        self.deleted = False

    def delete(self):
        self.deleted = True


class FakeProvider(CloudProvider):
    """Provider whose behaviour is set through class attributes by the tests."""

    name = "fake"
    # cluster name -> list of FakeVM kwargs
    layout: Dict[str, List[Dict[str, Any]]] = {}
    fail_on_cluster: Optional[str] = None
    validate_error: Optional[Exception] = None
    instances: List["FakeProvider"] = []

    def __init__(self, cloud_cred=None, custom_config=None, **_kwargs):
        self.cloud_cred = cloud_cred
        self.custom_config = custom_config
        self.calls: List[Dict[str, Any]] = []
        self.vms: List[FakeVM] = []
        FakeProvider.instances.append(self)

    def validate_credentials(self):
        if self.validate_error:
            raise self.validate_error

    def create_nodes(
        self, cluster_conf, vm_conf, run_id, instances_name, custom_config
    ):
        name = cluster_conf.get("name", "ceph")
        self.calls.append(
            {
                "cluster": name,
                "cluster_conf": cluster_conf,
                "vm_conf": vm_conf,
                "run_id": run_id,
                "instances_name": instances_name,
                "custom_config": custom_config,
            }
        )
        if name == self.fail_on_cluster:
            raise NodeError("Required number of nodes not created")
        vms = {}
        for spec in self.layout.get(name, []):
            vm = FakeVM(**spec)
            self.vms.append(vm)
            vms[vm.id] = vm
        return vms


def reset_provider(**attrs):
    """Reset the class-level settings of :class:`FakeProvider`."""
    defaults = {
        "layout": {},
        "fail_on_cluster": None,
        "validate_error": None,
        "instances": [],
    }
    defaults.update(attrs)
    for key, value in defaults.items():
        setattr(FakeProvider, key, value)
