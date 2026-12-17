"""Tests for ceph_deploy.providers.ibmc.node (IbmcNode)."""

import logging

import pytest

from ceph_deploy.core.exceptions import NodeError, ValidationError
from ceph_deploy.providers.base import VMNode
from ceph_deploy.providers.ibmc.api import IbmcApiError, IbmcResourceNotFound
from ceph_deploy.providers.ibmc.dns import DnsRecords
from ceph_deploy.providers.ibmc.node import IbmcNode
from tests.unit.ibmc_fakes import (
    DNS_SVC_ID,
    FAKE_CLOUD_DATA,
    PLACEHOLDER_IAM,
    ZONE_NAME,
    FakeIbmcApi,
    make_config,
    make_waiter,
    sdk_error,
)

NAME = "ceph-run1-node1"


@pytest.fixture
def api():
    return FakeIbmcApi()


def make_node(api, config=None, hostname=None, **kwargs):
    config = config or make_config()
    return IbmcNode(
        config,
        api,
        dns=DnsRecords(api, ZONE_NAME, DNS_SVC_ID, sleep_fn=lambda _s: None),
        waiter=make_waiter(),
        node_id="node1",
        roles=["osd", "mon"],
        resolve_hostname=lambda _ip: hostname,
        **kwargs,
    )


def create(node, name=NAME, **overrides):
    values = dict(
        image_name="rhel-9",
        profile="bx2-2x8",
        subnet_name="sn-1",
        zone="test-1",
        key_name="test-key",
        security_group="test-sg",
        user_data=FAKE_CLOUD_DATA,
        no_of_volumes=2,
        disk_size=20,
    )
    values.update(overrides)
    node.create(
        name,
        values.pop("image_name"),
        values.pop("profile"),
        values.pop("subnet_name"),
        values.pop("zone"),
        values.pop("key_name"),
        values.pop("security_group"),
        **values,
    )


@pytest.fixture
def node(api):
    return make_node(api)


@pytest.fixture
def created(node):
    create(node)
    return node


class TestBasics:
    def test_is_a_vm_node(self, node):
        assert isinstance(node, VMNode)
        assert node.node_type == "ibmc"

    def test_roles_and_id(self, node):
        assert node.id == "node1"
        assert "osd" in node.role and "mon" in node.role

    def test_state_before_creation(self, node):
        assert node.vmname == ""
        assert node.hostname == ""
        assert node.volumes == []
        assert node.floating_ips == []
        assert node.subnet == ""
        with pytest.raises(NodeError):
            node.ip_address

    def test_ipv6_is_unsupported(self, node):
        assert node.ipv6_address is None
        assert node.ipv6_subnet is None


class TestCreatePayload:
    def test_request_body(self, api, node):
        create(node)

        (proto,) = api.prototypes
        assert proto["name"] == NAME
        assert proto["profile"] == {"name": "bx2-2x8"}
        assert proto["zone"] == {"name": "test-1"}
        assert proto["vpc"] == {"id": "vpc-1"}
        assert proto["image"] == {"id": "img-9"}
        assert proto["resource_group"] == {"id": "rg-000001"}
        assert proto["keys"] == [{"id": "key-1"}]
        nic = proto["primary_network_interface"]
        assert nic["subnet"] == {"id": "id-sn-1"}
        assert nic["security_groups"] == [{"id": "sg-1"}]
        assert nic["allow_ip_spoofing"] is False

    def test_boot_and_data_volumes(self, api, node):
        create(node, no_of_volumes=2, disk_size=40)

        (proto,) = api.prototypes
        boot = proto["boot_volume_attachment"]["volume"]
        assert boot["name"] == f"{NAME}-boot"
        assert boot["profile"] == {"name": "sdp"}
        data = proto["volume_attachments"]
        assert [v["volume"]["name"] for v in data] == [f"{NAME}-0", f"{NAME}-1"]
        for attachment in data:
            assert attachment["volume"]["capacity"] == 40
            assert attachment["volume"]["profile"] == {"name": "sdp"}
            assert attachment["delete_volume_on_instance_delete"] is True

    def test_no_data_volumes(self, api, node):
        create(node, no_of_volumes=0, disk_size=0)
        assert api.prototypes[0]["volume_attachments"] == []

    def test_volume_profile_comes_from_config(self, api):
        node = make_node(api, make_config(volume_profile="general-purpose"))
        create(node)
        proto = api.prototypes[0]
        assert proto["boot_volume_attachment"]["volume"]["profile"] == {
            "name": "general-purpose"
        }

    def test_key_fingerprints_are_added(self, api):
        node = make_node(api, make_config(ssh_key_fingerprints=["SHA256:abc"]))
        create(node)
        assert api.prototypes[0]["keys"] == [
            {"id": "key-1"},
            {"fingerprint": "SHA256:abc"},
        ]

    def test_user_data_is_passed(self, api, node):
        create(node)
        assert api.prototypes[0]["user_data"] == FAKE_CLOUD_DATA

    def test_name_is_lower_cased(self, api, node):
        create(node, name="Ceph-RUN1-Node1")
        assert api.prototypes[0]["name"] == "ceph-run1-node1"
        assert node.vmname == "ceph-run1-node1"

    def test_waits_until_running(self, api):
        api.instance_status = "pending"
        node = make_node(api)
        original = api.get_instance
        polls = []

        def get_instance(instance_id):
            polls.append(instance_id)
            if len(polls) >= 3:
                api.instances[instance_id]["status"] = "running"
            return original(instance_id)

        api.get_instance = get_instance
        create(node)
        assert len(polls) >= 3
        assert node.node["status"] == "running"


class TestCreateErrors:
    def test_duplicate_name_is_rejected(self, api, node):
        existing = make_node(api)
        create(existing)

        with pytest.raises(ValidationError):
            create(node)
        assert len(api.prototypes) == 1

    def test_duplicate_is_never_touched(self, api, node):
        existing = make_node(api)
        create(existing)
        before = dict(api.instances)

        with pytest.raises(ValidationError):
            create(node)
        node.cleanup()
        node.delete()

        assert api.instances == before
        assert api.deleted == []

    def test_subnet_in_wrong_zone(self, api, node):
        with pytest.raises(NodeError, match="zone"):
            create(node, subnet_name="sn-2", zone="test-1")
        assert api.prototypes == []

    @pytest.mark.parametrize(
        "field, value",
        [
            ("image_name", "nope"),
            ("key_name", "nope"),
            ("security_group", "nope"),
            ("subnet_name", "nope"),
        ],
    )
    def test_unknown_resource(self, api, node, field, value):
        with pytest.raises(IbmcResourceNotFound):
            create(node, **{field: value})
        assert api.prototypes == []

    def test_api_error_becomes_generic_node_error(self, api, node):
        api.create_errors = [sdk_error(500, "boom")]
        with pytest.raises(NodeError) as err:
            create(node)
        assert NAME in str(err.value)
        assert "boom" not in str(err.value)
        assert api.instances == {}

    def test_unexpected_error_becomes_node_error(self, api, node):
        api.create_errors = [RuntimeError("secret detail")]
        with pytest.raises(NodeError) as err:
            create(node)
        assert "secret detail" not in str(err.value)

    def test_failed_instance(self, api, node):
        api.instance_status = "failed"
        with pytest.raises(NodeError, match="failed"):
            create(node)

    def test_timeout_waiting_for_running(self, api):
        api.instance_status = "pending"
        node = make_node(api, vm_timeout=30)
        with pytest.raises(NodeError, match="pending"):
            create(node)

    def test_dns_failure_is_reported(self, api, node):
        api.dns_errors = [sdk_error(500) for _ in range(10)]
        with pytest.raises(NodeError):
            create(node)


class TestProperties:
    def test_ip_address(self, created):
        assert created.ip_address == "10.0.0.1"

    def test_vmname(self, created):
        assert created.vmname == NAME

    def test_hostname_uses_reverse_lookup(self, api):
        node = make_node(api, hostname="host-a.example.invalid")
        create(node)
        assert node.hostname == "host-a.example.invalid"
        assert node.shortname == "host-a"

    def test_hostname_falls_back_to_name(self, created):
        assert created.hostname == NAME
        assert created.shortname == NAME

    def test_volumes_exclude_boot_volume(self, created):
        assert created.no_of_volumes == 2
        names = [v["volume"]["name"] for v in created.volumes]
        assert names == [f"{NAME}-0", f"{NAME}-1"]

    def test_no_volumes(self, api):
        node = make_node(api)
        create(node, no_of_volumes=0)
        assert node.volumes == []
        assert node.no_of_volumes == 0

    def test_subnet_from_creation(self, created):
        assert created.subnet == "10.1.0.0/24"

    def test_subnet_of_attached_instance_is_looked_up(self, api, created):
        other = make_node(api)
        other.attach(api.find_instance(NAME))
        assert other.subnet == "10.1.0.0/24"
        assert api.calls.count("get_subnet") == 1
        assert other.subnet == "10.1.0.0/24"
        assert api.calls.count("get_subnet") == 1

    def test_subnet_falls_back_to_derived_network(self, api, created):
        api.subnets[0]["ipv4_cidr_block"] = None
        other = make_node(api)
        other.attach(api.find_instance(NAME))
        assert other.subnet == "10.0.0.0/24"


class TestFloatingIps:
    def test_only_available_addresses(self, api, created):
        api.floating = [
            {"address": "203.0.113.5", "status": "available"},
            {"address": "203.0.113.6", "status": "pending"},
        ]
        assert created.floating_ips == ["203.0.113.5"]
        assert created.public_ip_address == "203.0.113.5"

    def test_private_ip_is_independent_of_floating(self, api, created):
        api.floating = [{"address": "203.0.113.5", "status": "available"}]
        assert created.ip_address == "10.0.0.1"
        assert created.ip_address != created.public_ip_address

    def test_no_floating_ip(self, created):
        assert created.floating_ips == []
        with pytest.raises(NodeError, match="floating"):
            created.public_ip_address


class TestDnsHandling:
    def test_records_are_created(self, api, created):
        by_type = {r["type"]: r for r in api.records.values()}
        assert by_type["A"]["name"] == NAME
        assert by_type["A"]["rdata"] == {"ip": "10.0.0.1"}
        assert by_type["PTR"]["name"] == "10.0.0.1"

    def test_records_are_removed_on_delete(self, api, created):
        created.delete()
        assert api.records == {}


class TestDelete:
    def test_removes_instance_and_clears_state(self, api, created):
        created.delete()
        assert api.instances == {}
        assert api.deleted == ["vsi-1"]
        assert created.node is None
        created.delete()
        assert api.deleted == ["vsi-1"]

    def test_foreign_instance_is_not_deleted(self, api, node):
        api.instances["vsi-9"] = {"id": "vsi-9", "name": "other"}
        node.node = api.instances["vsi-9"]
        node.delete()
        assert api.deleted == []
        assert "vsi-9" in api.instances

    def test_attached_instance_is_deleted(self, api, created):
        other = make_node(api)
        other.attach(api.find_instance(NAME))
        other.delete()
        assert api.instances == {}

    def test_missing_instance_is_ok(self, api, node):
        node.attach({"id": "vsi-404", "name": "gone"})
        node.delete()
        assert node.node is None

    def test_api_error(self, api, created, monkeypatch):
        def fail(_instance_id):
            raise sdk_error(500, "boom")

        monkeypatch.setattr(api, "delete_instance", fail)
        with pytest.raises(NodeError) as err:
            created.delete()
        assert "boom" not in str(err.value)

    def test_stuck_delete_times_out(self, api):
        node = make_node(api, delete_timeout=30)
        create(node)
        api.stuck_deleting = True
        with pytest.raises(NodeError, match="Failed to remove"):
            node.delete()

    def test_dns_failure_does_not_block_deletion(self, api, created, monkeypatch):
        def fail(_name):
            raise IbmcApiError("dns", 500)

        monkeypatch.setattr(created.dns, "remove_node_records", fail)
        created.delete()
        assert api.instances == {}


class TestCleanup:
    def test_cleanup_after_failure_before_request(self, api, node):
        with pytest.raises(IbmcResourceNotFound):
            create(node, image_name="nope")
        node.cleanup()
        assert api.deleted == []

    def test_cleanup_removes_created_node_with_dns(self, api, node):
        api.dns_errors = [sdk_error(500) for _ in range(10)]
        with pytest.raises(NodeError):
            create(node)
        assert len(api.instances) == 1

        node.cleanup()

        assert api.instances == {}

    def test_cleanup_never_touches_same_name_of_another_run(self, api, node):
        other = make_node(api)
        create(other)
        with pytest.raises(ValidationError):
            create(node)

        node.cleanup()

        assert len(api.instances) == 1
        assert api.deleted == []

    def test_cleanup_does_not_delete_concurrent_runs_instance(
        self, api, node, monkeypatch
    ):
        other = make_node(api)
        create(other)
        assert len(api.instances) == 1

        # Simulate race: initial existence check returns None
        monkeypatch.setattr(api, "find_instance", lambda _name: None)
        api.create_errors = [sdk_error(409)]
        with pytest.raises(NodeError):
            create(node)

        node.cleanup()

        assert len(api.instances) == 1
        assert api.deleted == []


class TestPowerActions:
    def test_shutdown_without_wait(self, api, created):
        created.shutdown()
        assert api.actions == [("vsi-1", "stop")]

    def test_shutdown_waits_for_stopped(self, api, created):
        created.shutdown(wait=True)
        assert api.instances["vsi-1"]["status"] == "stopped"

    def test_power_on(self, api, created):
        created.shutdown(wait=True)
        created.power_on()
        assert api.actions[-1] == ("vsi-1", "start")
        assert created.node["status"] == "running"

    def test_actions_before_creation_are_no_ops(self, api, node):
        node.shutdown()
        node.power_on()
        assert api.actions == []

    def test_api_error(self, api, created, monkeypatch):
        def fail(_instance_id, _action):
            raise sdk_error(500, "boom")

        monkeypatch.setattr(api, "instance_action", fail)
        with pytest.raises(NodeError):
            created.shutdown()
        with pytest.raises(NodeError):
            created.power_on()


class TestNoSecretLeaks:
    def test_repr_and_errors(self, api, node, caplog):
        caplog.set_level(logging.DEBUG)
        api.create_errors = [sdk_error(500)]
        with pytest.raises(NodeError) as err:
            create(node)
        node.cleanup()

        text = "\n".join([repr(node), str(err.value), caplog.text])
        assert PLACEHOLDER_IAM not in text
        assert "FAKEKEYDATA" not in text

    def test_success_logs(self, node, caplog):
        caplog.set_level(logging.DEBUG)
        create(node)
        node.delete()
        text = repr(node) + caplog.text
        assert PLACEHOLDER_IAM not in text
        assert "FAKEKEYDATA" not in text
