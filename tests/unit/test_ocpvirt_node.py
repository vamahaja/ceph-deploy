"""Tests for ceph_deploy.providers.ocpvirt.node."""

import logging

import pytest

from ceph_deploy.core.exceptions import NodeError, ValidationError
from ceph_deploy.providers.ocpvirt.node import OcpVirtNode
from ceph_deploy.providers.ocpvirt.resources import APP_LABEL
from ceph_deploy.providers.ocpvirt.sizing import VmSizing
from ceph_deploy.providers.ocpvirt.volumes import PRECREATED_LABEL
from tests.unit.ocpvirt_fakes import (
    FAKE_CLOUD_DATA,
    PLACEHOLDER_BEARER,
    FakeKubeApi,
    api_error,
    make_config,
    make_poller,
)

NS = "test-ns"
SIZING = VmSizing(instancetype="o1.large")


def make_node(api=None, **config):
    api = api or FakeKubeApi()
    node = OcpVirtNode(
        make_config(**config),
        api,
        node_id="node1",
        roles=["osd", "mon"],
        poller=make_poller(),
        vm_timeout=60,
        ip_timeout=60,
    )
    return api, node


def create(node, name="ceph-run-node1", volumes=None, image="https://h/img.qcow2"):
    node.create(name, image, FAKE_CLOUD_DATA, volumes or [], SIZING)


def put_volume(api, name):
    api.objects[("datavolumes", NS, name)] = {
        "metadata": {"name": name, "labels": {PRECREATED_LABEL: "true"}},
        "status": {"phase": "Succeeded"},
    }


class TestCreate:
    def test_happy_path(self):
        api, node = make_node()
        create(node)
        assert node.vmname == "ceph-run-node1"
        assert node.hostname == "ceph-run-node1"
        assert node.shortname == "ceph-run-node1"
        assert node.ip_address == "192.0.2.10"
        assert node.get_private_ip() == "192.0.2.10"
        assert node.subnet == "192.0.2.0/24"
        assert node.node_type == "ocpvirt"
        assert node.volumes == []
        assert node.no_of_volumes == 0
        assert "ceph-run-node1-cloudinit" in api.secrets
        assert "ceph-run-node1" in api.names("virtualmachines")
        assert node.role.to_list() == ["osd", "mon"]

    def test_explicit_subnet_wins(self):
        _, node = make_node(subnet="198.51.100.0/22")
        create(node)
        assert node.subnet == "198.51.100.0/22"

    def test_precreated_volumes_attached(self):
        api, node = make_node()
        put_volume(api, "ceph-run-node1-vol-0")
        put_volume(api, "ceph-run-node1-vol-1")
        create(node, volumes=["ceph-run-node1-vol-0", "ceph-run-node1-vol-1"])
        assert node.volumes == ["ceph-run-node1-vol-0", "ceph-run-node1-vol-1"]
        assert node.no_of_volumes == 2

    def test_volumes_from_vm_templates(self):
        api, node = make_node()
        create(node)
        node.node = {
            "metadata": {"name": "vm"},
            "spec": {
                "dataVolumeTemplates": [
                    {"metadata": {"name": "vm-root"}},
                    {"metadata": {"name": "vm-extra"}},
                ]
            },
        }
        node._volumes = []
        assert node.volumes == ["vm-extra"]

    def test_name_is_sanitised(self):
        api, node = make_node()
        create(node, name="Ceph_Run.Node1")
        assert node.vmname == "ceph-run-node1"

    def test_requires_precreated_list(self):
        _, node = make_node()
        with pytest.raises(NodeError):
            node.create("n", "https://h/i", "", None, SIZING)

    def test_invalid_image_creates_nothing(self):
        api, node = make_node()
        with pytest.raises(ValidationError):
            create(node, image="http://insecure/img")
        assert api.secrets == {}
        assert api.names("virtualmachines") == []

    def test_vm_create_error_removes_secret(self):
        api, node = make_node()
        api.vm_create_failures["ceph-run-node1"] = [api_error(500, "boom")]
        with pytest.raises(NodeError) as info:
            create(node)
        assert "boom" not in str(info.value)
        assert api.secrets == {}

    def test_adopts_own_vm_on_conflict(self):
        api, node = make_node()
        api.objects[("virtualmachines", NS, "ceph-run-node1")] = {
            "metadata": {
                "name": "ceph-run-node1",
                "labels": {f"{APP_LABEL}/node-name": "ceph-run-node1"},
            },
            "status": {"printableStatus": "Running"},
        }
        api.objects[("virtualmachineinstances", NS, "ceph-run-node1")] = {
            "status": {"interfaces": [{"ipAddress": "192.0.2.77"}]}
        }
        create(node)
        assert node.ip_address == "192.0.2.77"

    def test_refuses_foreign_vm(self):
        api, node = make_node()
        api.objects[("virtualmachines", NS, "ceph-run-node1")] = {
            "metadata": {"name": "ceph-run-node1", "labels": {"app": "other"}},
        }
        with pytest.raises(NodeError, match="not created by this tool"):
            create(node)
        # The foreign VM must stay, node must not be bound to it.
        assert ("virtualmachines", NS, "ceph-run-node1") in api.objects
        node.delete()
        assert ("virtualmachines", NS, "ceph-run-node1") in api.objects

    def test_foreign_secret_refused(self):
        api, node = make_node()
        foreign = make_node()[1].builder.cloudinit_secret(
            "ceph-run-node1-cloudinit", ""
        )
        foreign.metadata.labels = {"app": "other"}
        api.secrets["ceph-run-node1-cloudinit"] = foreign
        with pytest.raises(NodeError, match="not created by this tool"):
            create(node)
        assert api.secrets["ceph-run-node1-cloudinit"] is foreign
        assert api.names("virtualmachines") == []

    def test_own_secret_replaced(self):
        api, node = make_node()
        old = node.builder.cloudinit_secret("ceph-run-node1-cloudinit", "old")
        api.secrets["ceph-run-node1-cloudinit"] = old
        create(node)
        assert api.secrets["ceph-run-node1-cloudinit"] is not old
        assert api.count("replace", "secret") == 1

    def test_secret_api_error(self):
        api, node = make_node()
        api.secret_create_error = api_error(500)
        with pytest.raises(NodeError, match="cloud-init Secret"):
            create(node)
        assert api.names("virtualmachines") == []

    def test_image_pull_failure_keeps_vm(self):
        api, node = make_node()
        api.vm_status["ceph-run-node1"] = "ErrImagePull"
        with pytest.raises(NodeError, match="ErrImagePull"):
            create(node)
        assert ("virtualmachines", NS, "ceph-run-node1") in api.objects
        assert "ceph-run-node1-cloudinit" in api.secrets
        # The node is bound to the VM it created so the caller can delete it.
        node.delete()
        assert api.names("virtualmachines") == []
        assert api.secrets == {}

    def test_ready_timeout(self):
        api, node = make_node()
        api.vm_status["ceph-run-node1"] = "Provisioning"
        with pytest.raises(NodeError, match="not ready within 60s"):
            create(node)

    def test_ready_by_condition(self):
        api, node = make_node()
        api.vm_status["ceph-run-node1"] = "Starting"
        original = api.create_object

        def with_condition(group, version, plural, namespace, body):
            original(group, version, plural, namespace, body)
            if plural == "virtualmachines":
                name = body["metadata"]["name"]
                api.objects[(plural, namespace, name)]["status"]["conditions"] = [
                    {"type": "Ready", "status": "True"}
                ]

        api.create_object = with_condition
        create(node)
        assert node.ip_address

    def test_no_ip_fails(self):
        api, node = make_node()
        api.no_ip = True
        with pytest.raises(NodeError, match="no IP"):
            create(node)
        assert node.ip_address == ""
        assert node.subnet == ""

    def test_ipv6_only_fallback(self):
        api, node = make_node()
        api.no_ip = True
        original = api.create_object

        def with_v6(group, version, plural, namespace, body):
            original(group, version, plural, namespace, body)
            if plural == "virtualmachines":
                name = body["metadata"]["name"]
                api.objects[("virtualmachineinstances", namespace, name)] = {
                    "status": {"interfaces": [{"ipAddresses": ["2001:db8::5"]}]}
                }

        api.create_object = with_v6
        create(node)
        assert node.ip_address == "2001:db8::5"
        assert node.subnet == ""

    def test_ipv4_preferred_over_ipv6(self):
        api, node = make_node()
        create(node)
        api.objects[("virtualmachineinstances", NS, "ceph-run-node1")] = {
            "status": {"interfaces": [{"ipAddresses": ["2001:db8::5", "192.0.2.99"]}]}
        }
        node._cached_ip = ""
        assert node.ip_address == "192.0.2.99"


class TestDelete:
    def test_delete_removes_everything(self):
        api, node = make_node()
        put_volume(api, "ceph-run-node1-vol-0")
        create(node, volumes=["ceph-run-node1-vol-0"])
        node.delete()
        assert api.names("virtualmachines") == []
        assert api.names("datavolumes") == []
        assert api.secrets == {}
        assert node.node is None
        assert node.vmname == ""

    def test_delete_keeps_foreign_volume_of_same_name(self):
        api, node = make_node()
        put_volume(api, "ceph-run-node1-vol-0")
        create(node, volumes=["ceph-run-node1-vol-0"])
        api.objects[("datavolumes", NS, "ceph-run-node1-vol-0")]["metadata"][
            "labels"
        ] = {}
        node.delete()
        assert api.names("datavolumes") == ["ceph-run-node1-vol-0"]

    def test_delete_without_vm_is_noop(self):
        api, node = make_node()
        node.delete()
        assert api.calls == []

    def test_delete_already_gone(self):
        api, node = make_node()
        create(node)
        del api.objects[("virtualmachines", NS, "ceph-run-node1")]
        node.delete()
        assert node.node is None

    def test_delete_api_error(self):
        api, node = make_node()
        create(node)

        def boom(*_args, **_kwargs):
            raise api_error(500, "internal detail")

        api.delete_object = boom
        with pytest.raises(NodeError) as info:
            node.delete()
        assert "internal detail" not in str(info.value)

    def test_delete_vm_stays_present(self):
        api, node = make_node()
        create(node)
        api.delete_object = lambda *a, **k: None
        with pytest.raises(NodeError, match="still present"):
            node.delete()

    def test_foreign_secret_not_deleted(self):
        api, node = make_node()
        create(node)
        api.secrets["ceph-run-node1-cloudinit"].metadata.labels = {}
        node.delete()
        assert "ceph-run-node1-cloudinit" in api.secrets


class TestPower:
    def test_shutdown_and_power_on(self):
        api, node = make_node()
        create(node)
        node.shutdown(wait=True)
        vm = api.objects[("virtualmachines", NS, "ceph-run-node1")]
        assert vm["spec"]["running"] is False
        node.power_on()
        vm = api.objects[("virtualmachines", NS, "ceph-run-node1")]
        assert vm["spec"]["running"] is True

    def test_shutdown_wait_timeout(self):
        api, node = make_node()
        create(node)
        api.patch_object = lambda *a, **k: None
        with pytest.raises(NodeError, match="did not reach phase"):
            node.shutdown(wait=True)

    def test_noop_without_vm(self):
        api, node = make_node()
        node.shutdown()
        node.power_on()
        assert api.calls == []

    def test_patch_error_is_generic(self):
        api, node = make_node()
        create(node)

        def boom(*_args, **_kwargs):
            raise api_error(500, "internal detail")

        api.patch_object = boom
        with pytest.raises(NodeError) as info:
            node.shutdown()
        assert "internal detail" not in str(info.value)


class TestNoLeaks:
    def test_logs_and_errors_hide_token_and_cloud_data(self, caplog):
        api, node = make_node()
        api.vm_status["ceph-run-node1"] = "ErrImagePull"
        with caplog.at_level(logging.DEBUG):
            with pytest.raises(NodeError) as info:
                create(node)
            node.delete()
        text = caplog.text + str(info.value) + repr(node.config)
        assert PLACEHOLDER_BEARER not in text
        assert "FAKEKEYDATA" not in text
        assert "ssh-ed25519" not in text
