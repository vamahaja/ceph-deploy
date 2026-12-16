"""OCP Virtualization (KubeVirt) provider package.

``OcpVirtProvider`` and ``OcpVirtNode`` are re-exported here; importing the
package registers the provider with :mod:`ceph_deploy.providers.factory`.

Modules:
    config     credentials, namespace config and custom-config handling
    api        timeout-bounded Kubernetes client wrapper and wait helper
    resources  names, sizes and DataVolume/VM/Secret builders
    quota      LimitRange / ResourceQuota pre-checks
    sizing     VM configuration validation and instance type / cpu+memory handling
    volumes    pre-created blank DataVolumes
    node       ``OcpVirtNode`` (one VirtualMachine)
    provider   ``OcpVirtProvider``
"""

from ceph_deploy.providers.ocpvirt.node import OcpVirtNode
from ceph_deploy.providers.ocpvirt.provider import OcpVirtProvider

__all__ = ["OcpVirtNode", "OcpVirtProvider"]
