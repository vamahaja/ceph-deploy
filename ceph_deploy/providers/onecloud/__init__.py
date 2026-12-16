"""OneCloud provider package.

``OnecloudProvider`` and ``OnecloudNode`` are re-exported here; importing the
package registers the provider with :mod:`ceph_deploy.providers.factory`.

Modules:
    config    credentials and ``--custom-config``
    api       REST client: TLS verification, timeouts, retry, response helpers
    lookup    image, project and VLAN resolution for a site
    plan      VM configuration and topology parsing, per-node specs
    node      ``OnecloudNode`` (one VM)
    provider  ``OnecloudProvider``
"""

from ceph_deploy.providers.onecloud.node import OnecloudNode
from ceph_deploy.providers.onecloud.provider import OnecloudProvider

__all__ = ["OnecloudNode", "OnecloudProvider"]
