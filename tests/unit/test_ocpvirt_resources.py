"""Tests for ceph_deploy.providers.ocpvirt.resources."""

import pytest

from ceph_deploy.core.exceptions import ValidationError
from ceph_deploy.providers.ocpvirt.resources import (
    ResourceBuilder,
    build_datavolume_spec,
    cloudinit_secret_name,
    datavolume_names_from_vm,
    disk_size_str,
    domain_resources,
    image_source,
    memory_gib,
    non_root_datavolume_names,
    sanitize_k8s_name,
)
from tests.unit.ocpvirt_fakes import FAKE_CLOUD_DATA, make_config


class TestSanitize:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("Ceph_Node.1", "ceph-node-1"),
            ("a--b", "a-b"),
            ("-edge-", "edge"),
            ("UPPER", "upper"),
            ("we!rd$name", "we-rd-name"),
            ("", "ceph-vm"),
            ("___", "ceph-vm"),
        ],
    )
    def test_names(self, raw, expected):
        assert sanitize_k8s_name(raw) == expected

    def test_truncated_without_trailing_hyphen(self):
        name = sanitize_k8s_name("a" * 62 + "-bbbb")
        assert len(name) <= 63
        assert not name.endswith("-")

    def test_secret_name_limit(self):
        name = cloudinit_secret_name("a" * 63)
        assert len(name) <= 63 and not name.endswith("-")
        assert cloudinit_secret_name("vm-1") == "vm-1-cloudinit"

    def test_volume_names(self):
        assert non_root_datavolume_names("My_Node", 2) == [
            "my-node-vol-0",
            "my-node-vol-1",
        ]
        assert non_root_datavolume_names("n", 0) == []
        assert non_root_datavolume_names("n", None) == []


class TestSizes:
    @pytest.mark.parametrize(
        "value, expected",
        [
            (None, "40Gi"),
            ("", "40Gi"),
            (15, "15Gi"),
            ("20", "20Gi"),
            ("30Gi", "30Gi"),
            ("1Ti", "1Ti"),
            (0, "40Gi"),
            (-3, "40Gi"),
            ("bad", "40Gi"),
            (True, "40Gi"),
            ("10Gi; evil", "40Gi"),
        ],
    )
    def test_disk_size_str(self, value, expected):
        assert disk_size_str(value) == expected

    def test_disk_size_default(self):
        assert disk_size_str(None, "15Gi") == "15Gi"

    @pytest.mark.parametrize(
        "memory, expected",
        [("16Gi", 16), ("16G", 16), ("2Ti", 2048), ("8192Mi", 8), ("1T", 1024)],
    )
    def test_memory_gib(self, memory, expected):
        assert memory_gib(memory) == expected

    @pytest.mark.parametrize("memory", ["1000Mi", "abc", "1.5Gi"])
    def test_memory_gib_invalid(self, memory):
        with pytest.raises(ValidationError):
            memory_gib(memory)

    def test_domain_resources_bump(self):
        res = domain_resources(4, "16Gi")
        assert res["requests"] == {"cpu": 5, "memory": "18Gi"}
        assert res["limits"] == res["requests"]


class TestImageSource:
    def test_datasource(self):
        src = image_source("datasource://os-images/rhel9")
        assert src == {
            "_sourceRef": {
                "kind": "DataSource",
                "name": "rhel9",
                "namespace": "os-images",
            }
        }

    def test_https(self):
        assert image_source("https://h.example/i.qcow2") == {
            "http": {"url": "https://h.example/i.qcow2"}
        }

    @pytest.mark.parametrize(
        "image",
        [
            "http://h.example/i.qcow2",
            "https://user@h.example/i",
            "https://h.example/a b",
            "ftp://h/i",
            "file:///etc/passwd",
            "datasource://short",
            "",
            "   ",
            "docker://bad image",
            "bad image",
        ],
    )
    def test_rejected(self, image):
        with pytest.raises(ValidationError):
            image_source(image)

    def test_registry(self):
        assert image_source("docker://quay.io/x/y:1") == {
            "registry": {"url": "docker://quay.io/x/y:1"}
        }

    def test_bare_registry_reference(self):
        assert image_source("quay.io/x/y:1") == {
            "registry": {"url": "docker://quay.io/x/y:1"}
        }


class TestDataVolumeSpec:
    def test_blank(self):
        dv = build_datavolume_spec("v", "sc", "15Gi")
        assert dv["metadata"] == {"name": "v"}
        assert dv["spec"]["source"] == {"blank": {}}
        assert dv["spec"]["storage"]["storageClassName"] == "sc"
        assert dv["spec"]["storage"]["accessModes"] == ["ReadWriteOnce"]
        assert dv["spec"]["storage"]["resources"]["requests"]["storage"] == "15Gi"

    def test_source_ref(self):
        src = image_source("datasource://a/b")
        dv = build_datavolume_spec("v", "sc", "5Gi", src, ["ReadWriteMany"])
        assert dv["spec"]["sourceRef"]["name"] == "b"
        assert "source" not in dv["spec"]
        assert dv["spec"]["storage"]["accessModes"] == ["ReadWriteMany"]

    def test_http_source(self):
        dv = build_datavolume_spec("v", "sc", "5Gi", image_source("https://h/i"))
        assert dv["spec"]["source"] == {"http": {"url": "https://h/i"}}


class TestResourceBuilder:
    def setup_method(self):
        self.builder = ResourceBuilder(make_config())

    def _vm(self, **kwargs):
        defaults = dict(
            node_name="Ceph_Node1",
            image_name="datasource://os-images/rhel9",
            precreated_volume_names=[],
            cloudinit_secret="vm-cloudinit",
            instancetype="o1.large",
        )
        defaults.update(kwargs)
        name = defaults.pop("node_name")
        image = defaults.pop("image_name")
        volumes = defaults.pop("precreated_volume_names")
        return self.builder.virtual_machine(name, image, volumes, **defaults)

    def test_blank_datavolume(self):
        body = self.builder.blank_datavolume("vm-vol-0", 25)
        assert body["kind"] == "DataVolume"
        assert body["metadata"]["namespace"] == "test-ns"
        assert body["metadata"]["labels"]["ceph-deploy/precreated-volume"] == "true"
        assert body["spec"]["source"] == {"blank": {}}
        assert body["spec"]["storage"]["resources"]["requests"]["storage"] == "25Gi"

    def test_blank_datavolume_default_size(self):
        body = self.builder.blank_datavolume("v", 0)
        assert body["spec"]["storage"]["resources"]["requests"]["storage"] == "15Gi"

    def test_cloudinit_secret(self):
        secret = self.builder.cloudinit_secret("vm-cloudinit", FAKE_CLOUD_DATA)
        assert secret.metadata.name == "vm-cloudinit"
        assert secret.metadata.namespace == "test-ns"
        assert secret.metadata.labels["ceph-deploy/cloudinit"] == "true"
        assert secret.string_data == {"userdata": FAKE_CLOUD_DATA}

    def test_cloudinit_secret_default_content(self):
        secret = self.builder.cloudinit_secret("s", "")
        assert secret.string_data["userdata"] == "#cloud-config\n"

    def test_vm_with_instancetype(self):
        vm = self._vm()
        assert vm["metadata"]["name"] == "ceph-node1"
        assert vm["metadata"]["namespace"] == "test-ns"
        spec = vm["spec"]
        assert spec["instancetype"] == {
            "kind": "VirtualMachineClusterInstancetype",
            "name": "o1.large",
        }
        domain = spec["template"]["spec"]["domain"]
        assert "cpu" not in domain and "resources" not in domain
        assert domain["firmware"]["bootloader"]["efi"]["secureBoot"] is True
        assert spec["running"] is True

    def test_vm_root_datavolume_template(self):
        vm = self._vm()
        template = vm["spec"]["dataVolumeTemplates"][0]
        assert template["metadata"]["name"] == "ceph-node1-root"
        assert template["spec"]["sourceRef"] == {
            "kind": "DataSource",
            "name": "rhel9",
            "namespace": "os-images",
        }
        assert template["spec"]["storage"]["storageClassName"] == "test-sc"
        assert template["spec"]["storage"]["resources"]["requests"]["storage"] == "80Gi"

    def test_vm_precreated_volumes_attached(self):
        vm = self._vm(precreated_volume_names=["ceph-node1-vol-0", "ceph-node1-vol-1"])
        spec = vm["spec"]["template"]["spec"]
        disks = [d["name"] for d in spec["domain"]["devices"]["disks"]]
        assert disks == ["rootdisk", "cloudinitdisk", "disk-0", "disk-1"]
        assert spec["volumes"][2] == {
            "name": "disk-0",
            "dataVolume": {"name": "ceph-node1-vol-0"},
        }
        # precreated volumes are not part of the templates
        assert len(vm["spec"]["dataVolumeTemplates"]) == 1

    def test_vm_cloudinit_references_secret_only(self):
        vm = self._vm(cloudinit_secret="my-secret")
        volume = vm["spec"]["template"]["spec"]["volumes"][1]
        assert volume["cloudInitNoCloud"] == {"secretRef": {"name": "my-secret"}}
        assert "userData" not in volume["cloudInitNoCloud"]

    def test_vm_custom_sizing(self):
        vm = self._vm(instancetype="", cpu=4, memory="16Gi")
        domain = vm["spec"]["template"]["spec"]["domain"]
        assert "instancetype" not in vm["spec"]
        assert domain["cpu"] == {"cores": 4}
        assert domain["memory"] == {"guest": "16Gi"}
        assert domain["resources"]["requests"] == {"cpu": 5, "memory": "18Gi"}

    def test_vm_secure_boot_off(self):
        vm = self._vm(secure_boot=False)
        efi = vm["spec"]["template"]["spec"]["domain"]["firmware"]["bootloader"]["efi"]
        assert efi == {"secureBoot": False}

    def test_vm_pod_network_masquerade(self):
        vm = self._vm()
        spec = vm["spec"]["template"]["spec"]
        assert spec["networks"] == [{"name": "default", "pod": {}}]
        assert spec["domain"]["devices"]["interfaces"][0] == {
            "name": "default",
            "masquerade": {},
        }

    def test_vm_multus_network(self):
        builder = ResourceBuilder(make_config(network="bridge-1"))
        vm = builder.virtual_machine(
            "n", "datasource://a/b", [], cloudinit_secret="s", instancetype="o1.large"
        )
        spec = vm["spec"]["template"]["spec"]
        assert spec["networks"] == [
            {"name": "default", "multus": {"networkName": "bridge-1"}}
        ]
        assert spec["domain"]["devices"]["interfaces"][0] == {
            "name": "default",
            "bridge": {},
        }

    def test_vm_access_modes_and_root_size(self):
        builder = ResourceBuilder(
            make_config(access_modes=["ReadWriteMany"], root_disk_size="65Gi")
        )
        vm = builder.virtual_machine(
            "n", "datasource://a/b", [], cloudinit_secret="s", instancetype="x"
        )
        storage = vm["spec"]["dataVolumeTemplates"][0]["spec"]["storage"]
        assert storage["accessModes"] == ["ReadWriteMany"]
        assert storage["resources"]["requests"]["storage"] == "65Gi"

    def test_vm_labels(self):
        vm = self._vm()
        assert vm["metadata"]["labels"] == {
            "app": "ceph-deploy",
            "ceph-deploy/node-name": "ceph-node1",
        }

    def test_vm_exclusive_sizing(self):
        with pytest.raises(ValidationError, match="mutually exclusive"):
            self._vm(cpu=2, memory="4Gi")

    def test_vm_sizing_required(self):
        with pytest.raises(ValidationError, match="required"):
            self._vm(instancetype="")

    def test_vm_partial_custom_sizing(self):
        with pytest.raises(ValidationError, match="Both cpu and memory"):
            self._vm(instancetype="", cpu=2)

    def test_vm_precreated_must_be_list(self):
        with pytest.raises(ValidationError, match="list"):
            self._vm(precreated_volume_names=None)

    def test_vm_rejects_http_image(self):
        with pytest.raises(ValidationError, match="https"):
            self._vm(image_name="http://h/i")


class TestDataVolumeNamesFromVm:
    def test_collects_templates_and_volumes(self):
        vm = {
            "spec": {
                "dataVolumeTemplates": [{"metadata": {"name": "r"}}],
                "template": {
                    "spec": {
                        "volumes": [
                            {"dataVolume": {"name": "r"}},
                            {"dataVolume": {"name": "v0"}},
                            {"cloudInitNoCloud": {}},
                        ]
                    }
                },
            }
        }
        assert datavolume_names_from_vm(vm) == ["r", "v0"]

    @pytest.mark.parametrize("vm", [None, {}, {"spec": {}}])
    def test_empty(self, vm):
        assert datavolume_names_from_vm(vm) == []
