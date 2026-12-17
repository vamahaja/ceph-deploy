"""Tests for ceph_deploy.provisioner (fake provider, no network)."""

import pytest

from ceph_deploy import logger as log
from ceph_deploy import provisioner as prov
from ceph_deploy.cli import PreparedRun
from ceph_deploy.config import RunInputs
from ceph_deploy.exceptions import ProviderError, ValidationError
from ceph_deploy.providers import factory
from tests.provision_fakes import FakeProvider, reset_provider

SECRET = "s3cr3t-pass-phrase"

LAYOUT = {
    "ceph": [
        {"node_id": "node1", "ip_address": "10.1.0.1", "roles": ["mon", "mgr"]},
        {
            "node_id": "node2",
            "ip_address": "10.1.0.2",
            "roles": ["osd"],
            "volumes": 2,
        },
    ]
}


@pytest.fixture(autouse=True)
def _provider(monkeypatch):
    reset_provider(layout=LAYOUT)
    monkeypatch.setitem(factory._REGISTRY, "ibmc", FakeProvider)
    monkeypatch.setitem(factory._REGISTRY, "ocpvirt", FakeProvider)
    yield
    log.close_handlers()
    reset_provider()


def make_inputs(tmp_path, **kw):
    for name in ("conf.yaml", "vm-conf.yaml", "cred.yaml"):
        (tmp_path / name).write_text("{}")
    values = dict(
        cloud="ocpvirt",
        cluster_conf=tmp_path / "conf.yaml",
        vm_conf=tmp_path / "vm-conf.yaml",
        instances_name="my-vms",
        cloud_cred=tmp_path / "cred.yaml",
    )
    values.update(kw)
    return RunInputs(**values)


def make_conf(*names):
    return {
        "globals": [
            {"ceph-cluster": {"name": n, "node1": {"role": ["mon"]}}} for n in names
        ]
    }


def make_provisioner(tmp_path, conf=None, **kw):
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    logger = log.setup_logger(run_dir, "debug", disable_console_log=True)
    inputs = make_inputs(tmp_path, **kw)
    prepared = PreparedRun(
        conf or make_conf("ceph"), {"instance": {}}, {"token": SECRET}
    )
    return prov.Provisioner(inputs, prepared, run_dir, logger, run_id="RUN123")


def log_text(tmp_path):
    return (tmp_path / "run" / log.LOG_FILE_NAME).read_text()


class TestHappyPath:
    def test_creates_the_systems_and_prints_a_summary(self, tmp_path, capsys):
        p = make_provisioner(tmp_path)
        assert p.run() == 0
        out = capsys.readouterr().out
        assert "Cluster: ceph" in out
        assert "node1" in out and "10.1.0.1" in out and "mon,mgr" in out
        assert "node2" in out and "10.1.0.2" in out and "osd" in out
        assert str(tmp_path / "run") in out

    def test_provider_receives_cred_custom_config_and_args(self, tmp_path):
        p = make_provisioner(tmp_path, custom_config={"a": "b"})
        assert p.run() == 0
        provider = FakeProvider.instances[0]
        assert provider.cloud_cred == {"token": SECRET}
        assert provider.custom_config == {"a": "b"}
        call = provider.calls[0]
        assert call["run_id"] == "RUN123"
        assert call["instances_name"] == "my-vms"
        assert call["custom_config"] == {"a": "b"}
        assert call["cluster_conf"]["name"] == "ceph"
        assert call["vm_conf"] == {"instance": {}}

    def test_cluster_vm_conf_override_is_passed_through_unchanged(self, tmp_path):
        conf = make_conf("ceph")
        conf["globals"][0]["ceph-cluster"]["vm-conf"] = str(tmp_path / "other")
        assert make_provisioner(tmp_path, conf=conf).run() == 0
        call = FakeProvider.instances[0].calls[0]
        assert call["cluster_conf"]["vm-conf"] == str(tmp_path / "other")

    def test_run_id_is_generated_when_omitted(self, tmp_path):
        p = make_provisioner(tmp_path)
        other = prov.Provisioner(p.inputs, p.prepared, p.run_dir, p.logger)
        assert len(other.run_id) == 6

    def test_credentials_are_validated_before_creation(self, tmp_path):
        calls = []
        original = FakeProvider.validate_credentials

        def validate(self):
            calls.append(("validate", len(self.calls)))
            original(self)

        FakeProvider.validate_credentials = validate
        try:
            assert make_provisioner(tmp_path).run() == 0
        finally:
            FakeProvider.validate_credentials = original
        assert calls == [("validate", 0)]


class TestMultiCluster:
    def test_two_clusters(self, tmp_path, capsys):
        layout = {
            "a": [{"node_id": "node1", "ip_address": "10.1.0.1", "roles": ["mon"]}],
            "b": [{"node_id": "node1", "ip_address": "10.2.0.1", "roles": ["mon"]}],
        }
        reset_provider(layout=layout)
        p = make_provisioner(tmp_path, conf=make_conf("a", "b"))
        assert p.run() == 0
        assert [c["cluster"] for c in FakeProvider.instances[0].calls] == ["a", "b"]
        out = capsys.readouterr().out
        assert "Cluster: a" in out and "Cluster: b" in out

    def test_duplicate_cluster_names_fail_before_creation(self, tmp_path, capsys):
        p = make_provisioner(tmp_path, conf=make_conf("a", "a"))
        assert p.run() == 1
        assert "used twice" in capsys.readouterr().err
        assert FakeProvider.instances == []

    def test_default_cluster_name(self, tmp_path):
        conf = {"globals": [{"ceph-cluster": {"node1": {"role": ["mon"]}}}]}
        reset_provider(layout={"ceph": LAYOUT["ceph"]})
        assert make_provisioner(tmp_path, conf=conf).run() == 0
        assert FakeProvider.instances[0].calls[0]["cluster"] == "ceph"


class TestFailures:
    def test_credential_error_creates_nothing(self, tmp_path, capsys):
        reset_provider(
            layout=LAYOUT, validate_error=ValidationError("Bad credentials.")
        )
        assert make_provisioner(tmp_path).run() == 1
        assert FakeProvider.instances[0].calls == []
        err = capsys.readouterr().err
        assert "Bad credentials." in err and "No systems were created" in err

    def test_unsupported_cloud(self, tmp_path, capsys, monkeypatch):
        monkeypatch.delitem(factory._REGISTRY, "ocpvirt")
        assert make_provisioner(tmp_path).run() == 1
        assert "not a registered provider" in capsys.readouterr().err

    def test_provider_failure_keeps_nodes_and_lists_them(self, tmp_path, capsys):
        layout = {
            "a": [{"node_id": "node1", "ip_address": "10.1.0.1", "roles": ["mon"]}],
            "b": [{"node_id": "node1", "ip_address": "10.2.0.1", "roles": ["mon"]}],
        }
        reset_provider(layout=layout, fail_on_cluster="b")
        assert make_provisioner(tmp_path, conf=make_conf("a", "b")).run() == 1

        err = capsys.readouterr().err
        assert "Provisioning failed: Required number of nodes not created" in err
        assert "NOT deleted" in err
        assert "RUN123" in err and "my-vms" in err
        assert "a: node1 node1-vm 10.1.0.1" in err
        assert "ceph-deploy.log" in err
        provider = FakeProvider.instances[0]
        assert provider.vms and not any(vm.deleted for vm in provider.vms)

    def test_provider_failure_without_created_nodes(self, tmp_path, capsys):
        reset_provider(layout=LAYOUT, fail_on_cluster="ceph")
        assert make_provisioner(tmp_path).run() == 1
        err = capsys.readouterr().err
        assert "No systems were reported by the provider" in err
        assert "nothing is deleted" in err

    def test_unexpected_provider_error_is_generic(self, tmp_path, capsys, monkeypatch):
        def boom(self, *args):
            raise RuntimeError(f"token={SECRET} leaked")

        monkeypatch.setattr(FakeProvider, "create_nodes", boom)
        assert make_provisioner(tmp_path).run() == 1
        err = capsys.readouterr().err
        assert "unexpected error (RuntimeError)" in err
        assert SECRET not in err and SECRET not in log_text(tmp_path)

    def test_provider_error_message_is_redacted(self, tmp_path, capsys, monkeypatch):
        def boom(self, *args):
            raise ProviderError(f"request failed, password={SECRET}")

        monkeypatch.setattr(FakeProvider, "create_nodes", boom)
        assert make_provisioner(tmp_path).run() == 1
        assert SECRET not in capsys.readouterr().err
        assert SECRET not in log_text(tmp_path)

    def test_keyboard_interrupt_reports_kept_systems_and_reraises(
        self, tmp_path, capsys, monkeypatch
    ):
        original = FakeProvider.create_nodes

        def create(self, cluster_conf, *args):
            if cluster_conf["name"] == "b":
                raise KeyboardInterrupt
            return original(self, cluster_conf, *args)

        layout = {
            "a": [{"node_id": "node1", "ip_address": "10.1.0.1", "roles": ["mon"]}]
        }
        reset_provider(layout=layout)
        monkeypatch.setattr(FakeProvider, "create_nodes", create)
        p = make_provisioner(tmp_path, conf=make_conf("a", "b"))
        with pytest.raises(KeyboardInterrupt):
            p.run()
        err = capsys.readouterr().err
        assert "interrupted" in err and "NOT deleted" in err
        assert "10.1.0.1" in err


class TestNoSecrets:
    def test_summary_and_logs_hold_no_secrets(self, tmp_path, capsys):
        assert make_provisioner(tmp_path).run() == 0
        captured = capsys.readouterr()
        assert SECRET not in captured.out + captured.err
        assert SECRET not in log_text(tmp_path)

    def test_failure_output_holds_no_secrets(self, tmp_path, capsys):
        reset_provider(layout=LAYOUT, fail_on_cluster="ceph")
        make_provisioner(tmp_path).run()
        captured = capsys.readouterr()
        assert SECRET not in captured.out + captured.err
        assert SECRET not in log_text(tmp_path)
