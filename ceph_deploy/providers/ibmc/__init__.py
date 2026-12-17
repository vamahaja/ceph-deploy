"""IBM Cloud VPC (ibmc) provider package.

``IbmcProvider`` and ``IbmcNode`` are re-exported here; importing the package
registers the provider with :mod:`ceph_deploy.providers.factory`.

Modules:
    config    credentials, platform file (``conf/providers/ibmc``) and custom-config
    api       SDK client wrapper: shared clients, rate-limit retry, wait helper
    lookup    cached name -> id resolution (VPC, subnet, image, key, ...)
    dns       A/PTR records of the nodes
    plan      VM configuration and cluster-conf parsing, per-node placement
    node      ``IbmcNode`` (one instance)
    provider  ``IbmcProvider``
"""

from ceph_deploy.providers.ibmc.node import IbmcNode
from ceph_deploy.providers.ibmc.provider import IbmcProvider

__all__ = ["IbmcNode", "IbmcProvider"]
