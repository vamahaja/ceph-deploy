"""Tests for ceph_deploy.config."""

import pytest

from ceph_deploy import config
from ceph_deploy.exceptions import ValidationError


def _conf(**cluster):
    return {"globals": [{"ceph-cluster": {"name": "ceph", **cluster}}]}


class TestLoadYaml:
    def test_loads_mapping(self, tmp_path):
        path = tmp_path / "a.yaml"
        path.write_text("a: 1\n")
        assert config.load_yaml_mapping(path, "--x") == {"a": 1}

    def test_empty_file_is_empty_mapping(self, tmp_path):
        path = tmp_path / "a.yaml"
        path.write_text("")
        assert config.load_yaml_mapping(path, "--x") == {}

    def test_non_mapping_rejected(self, tmp_path):
        path = tmp_path / "a.yaml"
        path.write_text("- a\n- b\n")
        with pytest.raises(ValidationError, match="--x"):
            config.load_yaml_mapping(path, "--x")

    def test_unsafe_tags_rejected_without_content(self, tmp_path):
        path = tmp_path / "a.yaml"
        path.write_text("a: !!python/object/apply:os.system ['echo secret-value']\n")
        with pytest.raises(ValidationError) as err:
            config.load_yaml_file(path, "--x")
        assert "secret-value" not in str(err.value)

    def test_invalid_yaml_message_has_no_content(self, tmp_path):
        path = tmp_path / "a.yaml"
        path.write_text("password: [secret-value\n")
        with pytest.raises(ValidationError) as err:
            config.load_yaml_file(path, "--x")
        assert "secret-value" not in str(err.value)

    def test_invalid_utf8_is_a_validation_error(self, tmp_path):
        path = tmp_path / "a.yaml"
        path.write_bytes(b"password: \xff\xfe\n")
        with pytest.raises(ValidationError, match="--x"):
            config.load_yaml_file(path, "--x")

    def test_missing_file(self, tmp_path):
        with pytest.raises(ValidationError, match="--x"):
            config.load_yaml_file(tmp_path / "none.yaml", "--x")


class TestValidateConf:
    def test_valid_nodeN_keys(self):
        config.validate_conf(
            _conf(node1={"role": ["mon"]}, node2={"role": "osd", "id": "osd1"})
        )

    def test_valid_nodes_list(self):
        config.validate_conf(_conf(nodes=[{"role": ["mon"]}, {"id": "x"}]))

    def test_duplicate_ids_in_node_keys(self):
        with pytest.raises(ValidationError, match="unique"):
            config.validate_conf(_conf(node1={}, node2={"id": "node1"}))

    def test_duplicate_ids_in_nodes_list(self):
        with pytest.raises(ValidationError, match="unique"):
            config.validate_conf(_conf(nodes=[{"id": "a"}, {"id": "a"}]))

    def test_generated_id_collides_with_explicit_id(self):
        with pytest.raises(ValidationError, match="unique"):
            config.validate_conf(_conf(nodes=[{"id": "node2"}, {}]))

    @pytest.mark.parametrize("nodes", [{}, "", 0, None, {"a": 1}])
    def test_nodes_must_be_a_list_even_if_falsy(self, nodes):
        with pytest.raises(ValidationError, match="must be a list"):
            config.validate_conf(_conf(node1={}, nodes=nodes))

    def test_empty_nodes_list_falls_back_to_node_keys(self):
        config.validate_conf(_conf(node1={}, nodes=[]))

    def test_non_string_keys_are_ignored(self):
        cluster = {"name": "ceph", "node1": {}, "node2": {}, 1: "x", None: "y"}
        config.validate_conf({"globals": [{"ceph-cluster": cluster}]})

    @pytest.mark.parametrize(
        "bad", [None, [], "x", {}, {"globals": []}, {"globals": {}}]
    )
    def test_bad_top_level(self, bad):
        with pytest.raises(ValidationError):
            config.validate_conf(bad)

    @pytest.mark.parametrize("cluster", ["x", {}, {"ceph-cluster": "x"}])
    def test_bad_cluster_entry(self, cluster):
        with pytest.raises(ValidationError, match="ceph-cluster"):
            config.validate_conf({"globals": [cluster]})

    def test_no_nodes(self):
        with pytest.raises(ValidationError, match="no nodes"):
            config.validate_conf(_conf())

    def test_node_must_be_mapping(self):
        with pytest.raises(ValidationError, match="mapping"):
            config.validate_conf(_conf(node1="x"))

    def test_bad_role_type(self):
        with pytest.raises(ValidationError, match="role"):
            config.validate_conf(_conf(node1={"role": [1]}))

    def test_valid_multisite(self):
        site = {"node1": {"role": ["mon"]}}
        conf = {
            "globals": [
                {"ceph-cluster": {"name": "pri", **site}},
                {"ceph-cluster": {"name": "sec", **site}},
            ]
        }
        config.validate_conf(conf)

    def test_multisite_needs_cluster_names(self):
        site = {"ceph-cluster": {"node1": {}}}
        with pytest.raises(ValidationError, match="name"):
            config.validate_conf({"globals": [site, site]})

    @pytest.mark.parametrize("name", [None, "", 1])
    def test_multisite_name_must_be_a_string(self, name):
        good = {"ceph-cluster": {"name": "pri", "node1": {}}}
        bad = {"ceph-cluster": {"name": name, "node1": {}}}
        with pytest.raises(ValidationError, match="name"):
            config.validate_conf({"globals": [good, bad]})

    def test_multisite_duplicate_cluster_names(self):
        site = {"ceph-cluster": {"name": "pri", "node1": {}}}
        with pytest.raises(ValidationError, match="more than once"):
            config.validate_conf({"globals": [site, site]})

    def test_single_cluster_name_is_optional(self):
        config.validate_conf({"globals": [{"ceph-cluster": {"node1": {}}}]})


def _vm_conf(**create):
    return {"instance": {"create": create or {"image-name": "img"}}}


class TestValidateVmConf:
    @pytest.mark.parametrize("cloud", ["ibmc", "ocpvirt"])
    def test_valid(self, cloud):
        inv = _vm_conf(**{"image-name": "img"})
        inv["instance"]["setup"] = "#cloud-config\nusers: []\n"
        config.validate_vm_conf(inv, cloud)

    def test_valid_image_name_mapping(self):
        inv = _vm_conf(**{"image-name": {"ibmc": "a", "ocpvirt": "b"}})
        config.validate_vm_conf(inv, "ibmc")

    def test_image_name_mapping_without_cloud(self):
        inv = _vm_conf(**{"image-name": {"ibmc": "a"}})
        with pytest.raises(ValidationError, match="no image for ocpvirt"):
            config.validate_vm_conf(inv, "ocpvirt")

    @pytest.mark.parametrize("bad", [None, [], "x", {}])
    def test_bad_top_level(self, bad):
        with pytest.raises(ValidationError, match="non-empty mapping"):
            config.validate_vm_conf(bad, "ibmc")

    @pytest.mark.parametrize("instance", [None, "x", []])
    def test_bad_instance(self, instance):
        with pytest.raises(ValidationError, match="instance section"):
            config.validate_vm_conf({"instance": instance}, "ibmc")

    @pytest.mark.parametrize("create", [None, {}, "x", []])
    def test_bad_create(self, create):
        with pytest.raises(ValidationError, match="create section"):
            config.validate_vm_conf({"instance": {"create": create}}, "ibmc")

    def test_setup_must_be_string(self):
        inv = _vm_conf()
        inv["instance"]["setup"] = {"users": []}
        with pytest.raises(ValidationError, match="must be a string"):
            config.validate_vm_conf(inv, "ibmc")

    def test_setup_invalid_yaml_has_no_content(self):
        inv = _vm_conf()
        inv["instance"]["setup"] = "password: [secret-value\n"
        with pytest.raises(ValidationError) as err:
            config.validate_vm_conf(inv, "ibmc")
        assert "secret-value" not in str(err.value)

    def test_setup_must_be_mapping(self):
        inv = _vm_conf()
        inv["instance"]["setup"] = "- a\n- b\n"
        with pytest.raises(ValidationError, match="cloud-config"):
            config.validate_vm_conf(inv, "ibmc")

    def test_image_name_wrong_type(self):
        with pytest.raises(ValidationError, match="image-name"):
            config.validate_vm_conf(_vm_conf(**{"image-name": 5}), "ibmc")

    @pytest.mark.parametrize("value", [1, "42"])
    def test_onecloud_numeric_ids(self, value):
        config.validate_vm_conf(_vm_conf(image_id=value, imageID=value), "onecloud")

    @pytest.mark.parametrize("value", ["abc", 1.5, True, [1]])
    def test_onecloud_non_numeric_id(self, value):
        with pytest.raises(ValidationError, match="numeric id"):
            config.validate_vm_conf(_vm_conf(image_id=value), "onecloud")

    def test_onecloud_ignores_image_name(self):
        config.validate_vm_conf(_vm_conf(**{"image-name": 5}), "onecloud")
