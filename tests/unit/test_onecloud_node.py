"""Tests for ceph_deploy.providers.onecloud.node."""

import pytest

from ceph_deploy.core.exceptions import NodeError
from ceph_deploy.core.models import RolesContainer
from ceph_deploy.providers.onecloud.api import OnecloudApiError
from ceph_deploy.providers.onecloud.node import OnecloudNode, extra_disk_sizes
from tests.unit.onecloud_fakes import FakeOnecloudApi


def vm(**overrides):
    data = {
        "vmid": 101,
        "vmname": "ci-x-R1-node1",
        "state": "on",
        "network": {
            "ipaddr": "9.114.200.5",
            "hostname": "host1",
            "netmask": "255.255.255.0",
        },
        "resources": {"disk": [100, 50, 50, 0]},
    }
    data.update(overrides)
    return data


@pytest.fixture
def api():
    return FakeOnecloudApi()


class TestExtraDiskSizes:
    def test_skips_os_disk_and_empty_slots(self):
        assert extra_disk_sizes({"resources": {"disk": [100, 0, 0]}}) == []
        assert extra_disk_sizes({"resources": {"disk": [100, 50, 20, 0]}}) == [50, 20]

    @pytest.mark.parametrize("data", [{}, {"resources": []}, {"resources": {}}])
    def test_unknown(self, data):
        assert extra_disk_sizes(data) is None

    def test_disk_not_a_list(self):
        assert extra_disk_sizes({"resources": {"disk": 100}}) == []

    def test_invalid_entries_are_skipped(self):
        assert extra_disk_sizes({"resources": {"disk": [100, "x", "30"]}}) == [30]


class TestProperties:
    def test_basic(self, api):
        node = OnecloudNode(vm(), api, node_id="node1", roles=["osd"])
        assert node.node_type == "onecloud"
        assert node.id == "node1"
        assert node.vmid == 101
        assert node.vmname == "ci-x-R1-node1"
        assert node.ip_address == "9.114.200.5"
        assert node.hostname == "host1"
        assert node.shortname == "host1"
        assert node.subnet == "9.114.200.0/24"
        assert node.no_of_volumes == 2
        assert node.volumes == [50, 50]
        assert node.role == "osd"
        assert node.ipv6_address is None and node.ipv6_subnet is None

    def test_roles_container_is_kept(self, api):
        roles = RolesContainer(["mon"])
        assert OnecloudNode(vm(), api, roles=roles).role is roles

    def test_hostname_from_fqdn_then_name(self, api):
        node = OnecloudNode(vm(network={"ipaddr": "1.2.3.4", "fqdn": "a.b.c"}), api)
        assert node.hostname == "a"
        node = OnecloudNode(vm(network={"ipaddr": "1.2.3.4"}), api)
        assert node.hostname == "ci-x-R1-node1"

    def test_shortname_strips_domain(self, api):
        node = OnecloudNode(vm(network={"ipaddr": "1.2.3.4", "hostname": "a.b"}), api)
        assert node.shortname == "a"

    def test_subnet_defaults_to_24(self, api):
        node = OnecloudNode(vm(network={"ipaddr": "10.1.2.3"}), api)
        assert node.subnet == "10.1.2.0/24"

    def test_subnet_with_other_mask(self, api):
        node = OnecloudNode(
            vm(network={"ipaddr": "10.1.2.3", "netmask": "255.255.0.0"}), api
        )
        assert node.subnet == "10.1.0.0/16"

    def test_subnet_without_address_or_with_bad_mask(self, api):
        assert OnecloudNode(vm(network={}), api).subnet == ""
        bad = vm(network={"ipaddr": "10.1.2.3", "netmask": "nonsense"})
        assert OnecloudNode(bad, api).subnet == ""

    def test_no_volumes_when_unknown(self, api):
        node = OnecloudNode(vm(resources={}), api)
        assert node.volumes == [] and node.no_of_volumes == 0

    def test_repr_has_no_network_details(self, api):
        text = repr(OnecloudNode(vm(), api, node_id="node1"))
        assert "9.114.200.5" not in text and "node1" in text


class TestDelete:
    def test_deletes_through_the_api(self, api):
        api._vms[101] = vm()
        OnecloudNode(vm(), api).delete()
        assert api.deleted == [101]

    def test_already_gone_is_not_an_error(self, api):
        OnecloudNode(vm(), api).delete()
        assert api.deleted == [101]

    def test_without_id(self, api):
        with pytest.raises(NodeError, match="no id"):
            OnecloudNode(vm(vmid=None), api).delete()
        assert api.deleted == []

    def test_api_error_propagates(self, api):
        def fail(_vmid):
            raise OnecloudApiError("down")

        api.delete_vm = fail
        with pytest.raises(OnecloudApiError):
            OnecloudNode(vm(), api).delete()
