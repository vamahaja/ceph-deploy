"""Unit tests for Ceph prerequisite installation and provision up wiring."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from cephforge import cli
from cephforge.cli.provision import up
from cephforge.core.config import PrereqInputs, parse_bool_flag
from cephforge.core.exceptions import NodeError, SSHError, ValidationError
from cephforge.core.models import ClusterNode
from cephforge.providers import prereq


def _make_node(roles=None):
    node = ClusterNode(
        id="node1",
        hostname="node1.example.invalid",
        ipv4_address="192.0.2.10",
        username="cephuser",
        roles=roles or ["mon"],
    )
    node.exec_command = MagicMock(return_value=("", "", 0))
    node.connect = MagicMock()
    node.close = MagicMock()
    node._connection = MagicMock()
    node._root_connection = MagicMock()
    return node


def _base_argv(tmp_path, *extra):
    topo = tmp_path / "topo.yaml"
    os_conf = tmp_path / "os.yaml"
    creds = tmp_path / "creds.yaml"
    if not topo.exists():
        topo.write_text(
            "globals:\n  - ceph-cluster:\n      name: ceph\n      nodes:\n"
            "        - id: node1\n          role: [mon]\n",
            encoding="utf-8",
        )
    if not os_conf.exists():
        os_conf.write_text(
            "version_id: 9.9\nid: rhel\ninstance:\n  create:\n    image-name: rhel-9\n",
            encoding="utf-8",
        )
    if not creds.exists():
        creds.write_text("globals: {}\n", encoding="utf-8")
    return [
        "provision",
        "up",
        "--topology",
        str(topo),
        "--os-conf",
        str(os_conf),
        "--output-cluster-conf",
        str(tmp_path / "out.yaml"),
        "--provider",
        "ibmc",
        "--env",
        "test",
        "--credentials",
        str(creds),
        *extra,
    ]


class TestBoolFlag:
    @pytest.mark.parametrize("raw", ["yes", "YES", "1", "true", "True", True])
    def test_truthy_values(self, raw):
        assert parse_bool_flag(raw) is True

    @pytest.mark.parametrize("raw", ["no", "NO", "0", "false", "False", False])
    def test_falsy_values(self, raw):
        assert parse_bool_flag(raw) is False

    @pytest.mark.parametrize("raw", ["maybe", "2", "", "on"])
    def test_invalid_values(self, raw):
        with pytest.raises(ValidationError):
            parse_bool_flag(raw, "--os-upgrade")


class TestOsKeyAndHelpers:
    def test_resolve_os_key_rhel_9_and_10(self):
        assert prereq.resolve_os_key({"id": "rhel", "version_id": 9.9}) == (
            "rhel",
            "9.9",
            "rhel-9",
        )
        assert prereq.resolve_os_key({"id": "RHEL", "version_id": "10.2"}) == (
            "rhel",
            "10.2",
            "rhel-10",
        )

    def test_resolve_os_key_missing_fields(self):
        with pytest.raises(ValidationError):
            prereq.resolve_os_key({"version_id": 9.9})
        with pytest.raises(ValidationError):
            prereq.resolve_os_key({"id": "rhel"})
        with pytest.raises(ValidationError):
            prereq.resolve_os_key({"id": "rhel", "version_id": "latest"})

    def test_registry_host_from_image(self):
        assert (
            prereq.registry_host_from_image("quay.ceph.io/ceph-ci/ceph:tag")
            == "quay.ceph.io"
        )
        assert (
            prereq.registry_host_from_image("localhost:5000/ceph:dev")
            == "localhost:5000"
        )
        assert prereq.registry_host_from_image("ceph:latest") is None
        assert prereq.registry_host_from_image(None) is None

    def test_validate_podman_auth_file(self, tmp_path):
        good = tmp_path / "auth.json"
        good.write_text(
            json.dumps({"auths": {"registry.example.invalid": {}}}), "utf-8"
        )
        assert '"auths"' in prereq.validate_podman_auth_file(good)

        bad_json = tmp_path / "bad.json"
        bad_json.write_text("{not-json", "utf-8")
        with pytest.raises(ValidationError):
            prereq.validate_podman_auth_file(bad_json)

        missing_auths = tmp_path / "no-auths.json"
        missing_auths.write_text("{}", "utf-8")
        with pytest.raises(ValidationError):
            prereq.validate_podman_auth_file(missing_auths)


class TestCliValidation:
    def test_defaults(self, tmp_path):
        args = cli.build_parser().parse_args(_base_argv(tmp_path))
        inputs = up.validate_inputs(args)
        assert inputs.prereq is not None
        assert inputs.prereq.enabled is True
        assert inputs.prereq.build == "latest"
        assert inputs.prereq.datacenter == "default"
        assert inputs.prereq.repo_mode == "auto"
        assert inputs.prereq.os_upgrade is True
        assert inputs.prereq.enable_fips is False
        assert inputs.prereq.enable_firewall is False

    def test_repo_url_mutually_exclusive_with_flavor(self, tmp_path):
        argv = _base_argv(
            tmp_path,
            "--repo-url",
            "https://example.invalid/ceph.repo",
            "--flavor",
            "community",
            "--release",
            "squid",
        )
        with pytest.raises(ValidationError):
            up.validate_inputs(cli.build_parser().parse_args(argv))

    def test_flavor_requires_release(self, tmp_path):
        argv = _base_argv(tmp_path, "--flavor", "community")
        with pytest.raises(ValidationError):
            up.validate_inputs(cli.build_parser().parse_args(argv))

    def test_ceph_base_image_and_bool_overrides(self, tmp_path):
        argv = _base_argv(
            tmp_path,
            "--install-prereq",
            "yes",
            "--os-upgrade",
            "0",
            "--enable-fips",
            "1",
            "--enable-firewall",
            "true",
            "--repo-mode",
            "stage",
            "--ceph-base-image",
            "registry.example.invalid/ceph/ceph:19",
        )
        inputs = up.validate_inputs(cli.build_parser().parse_args(argv))
        assert inputs.prereq.enabled is True
        assert inputs.prereq.os_upgrade is False
        assert inputs.prereq.enable_fips is True
        assert inputs.prereq.enable_firewall is True
        assert inputs.prereq.repo_mode == "stage"
        assert inputs.prereq.ceph_base_image == "registry.example.invalid/ceph/ceph:19"

    def test_resolve_prereq_plan_from_manifest(self, monkeypatch):
        manifest_data = {
            "nightly": {
                "version": "19.2.3-1",
                "repositories": {
                    "default": {"rhel-9": "https://example.invalid/ceph.repo"},
                },
                "images": {
                    "ceph-base": "registry.example.invalid/ceph/ceph:latest",
                },
                "repo_ids": {"rhel-9": "rhceph-8-tools-for-rhel-9-x86_64-rpms"},
            }
        }
        monkeypatch.setattr(up, "load_manifest_config", lambda: SimpleNamespace())
        monkeypatch.setattr(
            up, "fetch_manifest", lambda cfg, flavor, release: manifest_data
        )
        prepared = SimpleNamespace(
            os_conf={"id": "rhel", "version_id": 9.9},
            credentials={"globals": {}},
        )
        plan = up._resolve_prereq_plan(
            PrereqInputs(flavor="redhat", release="8.1", build="latest"),
            prepared,
            MagicMock(),
        )
        assert plan.os_key == "rhel-9"
        assert plan.repo_url == "https://example.invalid/ceph.repo"
        assert plan.repo_id == "rhceph-8-tools-for-rhel-9-x86_64-rpms"
        assert plan.ceph_base_image == "registry.example.invalid/ceph/ceph:latest"


class TestPrereqExecution:
    def test_configure_ceph_repo_formats(self):
        node = _make_node()
        prereq.configure_ceph_repo(
            node,
            prereq.PrereqPlan(
                os_id="rhel",
                version_id="9.9",
                os_key="rhel-9",
                repo_url="https://example.invalid/ceph.repo",
            ),
        )
        cmds = [call.args[0] for call in node.exec_command.call_args_list]
        assert any("curl -fsSL -o /etc/yum.repos.d/ceph.repo" in c for c in cmds)

        node = _make_node()
        prereq.configure_ceph_repo(
            node,
            prereq.PrereqPlan(
                os_id="rhel",
                version_id="9.9",
                os_key="rhel-9",
                repo_url="https://example.invalid/repos/ceph/",
            ),
        )
        cmds = [call.args[0] for call in node.exec_command.call_args_list]
        assert any("dnf config-manager --add-repo" in c for c in cmds)

        node = _make_node()
        prereq.configure_ceph_repo(
            node,
            prereq.PrereqPlan(
                os_id="rhel",
                version_id="9.9",
                os_key="rhel-9",
                repo_id="rhceph-8-tools-for-rhel-9-x86_64-rpms",
            ),
        )
        cmds = [call.args[0] for call in node.exec_command.call_args_list]
        assert any("subscription-manager repos --enable=" in c for c in cmds)

    def test_configure_os_repos_modes(self):
        node = _make_node()
        plan = prereq.PrereqPlan(
            os_id="rhel", version_id="9.9", os_key="rhel-9", repo_mode="skip"
        )
        prereq.configure_os_repos(node, plan, {})
        node.exec_command.assert_not_called()

        plan_cdn = prereq.PrereqPlan(
            os_id="rhel", version_id="9.6", os_key="rhel-9", repo_mode="cdn"
        )
        with pytest.raises(ValidationError):
            prereq.configure_os_repos(node, plan_cdn, {})

        creds = {
            "globals": {
                "cdn_credentials": {"username": "u", "password": "secret-password"}
            }
        }
        prereq.configure_os_repos(node, plan_cdn, creds)
        cmds = [call.args[0] for call in node.exec_command.call_args_list]
        assert any("subscription-manager register" in c for c in cmds)
        assert any("rhel-9-for-x86_64-appstream-eus-rpms" in c for c in cmds)

        node = _make_node()
        plan_local = prereq.PrereqPlan(
            os_id="rhel",
            version_id="9.9",
            os_key="rhel-9",
            repo_mode="local",
            local_repos=("https://example.invalid/baseos.repo",),
        )
        prereq.configure_os_repos(node, plan_local, {})
        cmds = [call.args[0] for call in node.exec_command.call_args_list]
        assert any("dnf config-manager --add-repo" in c for c in cmds)

    def test_install_packages_client_and_skip_upgrade(self):
        node = _make_node(roles=["client"])
        plan = prereq.PrereqPlan(
            os_id="rhel", version_id="9.9", os_key="rhel-9", os_upgrade=False
        )
        prereq.install_packages(node, plan)
        cmds = [call.args[0] for call in node.exec_command.call_args_list]
        assert not any("dnf -y upgrade" in c for c in cmds)
        assert any("dnf install --setopt install_weak_deps=False" in c for c in cmds)
        assert any("attr gcc" in c for c in cmds)
        assert any("pip3 install crefi" in c for c in cmds)

    def test_ensure_netem_qdisc_reboot_only_when_absent(self):
        node = _make_node()
        node.exec_command.return_value = ("qdisc netem 8001: root", "", 0)
        prereq.ensure_netem_qdisc(node, sleep_fn=lambda _: None)
        node.connect.assert_not_called()

        node = _make_node()
        node.exec_command.return_value = ("qdisc fq_codel 0: root", "", 0)
        node.connect.side_effect = [SSHError("down"), None]
        prereq.ensure_netem_qdisc(node, sleep_fn=lambda _: None)
        assert node.connect.call_count == 2

    def test_configure_system_fips_and_firewall(self):
        node = _make_node()

        def fake_exec(cmd, **kwargs):
            if "fips-mode-setup --check" in cmd:
                return ("FIPS mode is enabled.", "", 0)
            if "systemctl is-active firewalld" in cmd:
                return ("active\n", "", 0)
            return ("", "", 0)

        node.exec_command.side_effect = fake_exec
        plan = prereq.PrereqPlan(
            os_id="rhel",
            version_id="9.9",
            os_key="rhel-9",
            enable_fips=True,
            enable_firewall=True,
        )
        prereq.configure_system(node, plan, sleep_fn=lambda _: None)
        cmds = [call.args[0] for call in node.exec_command.call_args_list]
        assert any("fips-mode-setup --enable" in c for c in cmds)
        assert any("systemctl start firewalld" in c for c in cmds)

    def test_configure_system_fips_failure_raises(self):
        node = _make_node()
        node.exec_command.return_value = ("FIPS mode is disabled.", "", 0)
        plan = prereq.PrereqPlan(
            os_id="rhel", version_id="9.9", os_key="rhel-9", enable_fips=True
        )
        with pytest.raises(NodeError):
            prereq.configure_system(node, plan, sleep_fn=lambda _: None)

    def test_configure_registry_auth_from_credentials(self):
        node = _make_node()
        plan = prereq.PrereqPlan(
            os_id="rhel",
            version_id="9.9",
            os_key="rhel-9",
            ceph_base_image="registry.example.invalid/ceph/ceph:19",
        )
        creds = {
            "globals": {
                "registries": {
                    "registry.example.invalid": {
                        "username": "user1",
                        "password": "super-secret-password",
                    }
                }
            }
        }
        prereq.configure_registry_auth(node, plan, creds)
        node.root_connection.write_file.assert_any_call(
            prereq.PODMAN_AUTH_PATH,
            pytest.approx(node.root_connection.write_file.call_args_list[0].args[1]),
            mode=0o600,
        )
        written = node.root_connection.write_file.call_args_list[0].args[1]
        data = json.loads(written)
        assert "registry.example.invalid" in data["auths"]
        assert "super-secret-password" not in written
        node.connection.write_file.assert_called_once()

    def test_configure_registry_auth_from_podman_auth_file(self):
        node = _make_node()
        content = '{"auths": {"registry.example.invalid": {"auth": "dTpw"}}}'
        plan = prereq.PrereqPlan(
            os_id="rhel",
            version_id="9.9",
            os_key="rhel-9",
            podman_auth_content=content,
        )
        prereq.configure_registry_auth(node, plan, {})
        node.root_connection.write_file.assert_called_once_with(
            prereq.PODMAN_AUTH_PATH, content, mode=0o600
        )
