"""The cluster files under conf/clusters pass the validation of every cloud."""

from pathlib import Path

import pytest
import yaml

from ceph_deploy import cli, config, logger

ROOT = Path(__file__).resolve().parents[1] / "conf" / "clusters"
CLUSTERS = sorted(ROOT.rglob("*.yaml"))
VM_CONF_DIR = ROOT.parent / "vm"
VM_CONF_FILES = {
    "ibmc": "rhel-9-latest.yaml",
    "ocpvirt": "rhel-9-latest.yaml",
    "onecloud": "rhel-9.8-server-x86_64-medium.yaml",
}


def _id(path):
    return str(path.relative_to(ROOT))


def test_clusters_are_found():
    names = {_id(path) for path in CLUSTERS}
    assert "minimal/4node-3mon-2osd-1client.yaml" in names
    assert "multisite/2x4node-3mon-2osd-1rgw.yaml" in names


@pytest.mark.parametrize("path", CLUSTERS, ids=_id)
def test_cluster_is_in_a_component_directory(path):
    assert path.parent != ROOT


@pytest.mark.parametrize("path", CLUSTERS, ids=_id)
def test_cluster_is_valid(path):
    config.validate_conf(yaml.safe_load(path.read_text(encoding="utf-8")))


class _NoopProvisioner:
    def __init__(self, *args, **kwargs):
        pass

    def run(self):
        return cli.EXIT_OK


@pytest.mark.parametrize("cloud", ["ibmc", "ocpvirt"])
@pytest.mark.parametrize("path", CLUSTERS, ids=_id)
def test_cli_accepts_the_cluster(path, cloud, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "Provisioner", _NoopProvisioner)
    custom_arg = (
        "ibmc_vpc=vpc-cephci" if cloud == "ibmc" else "ocpvirt_namespace=rdu3_ceph_ci"
    )
    argv = [
        "--cluster-conf",
        str(path),
        "--cloud",
        cloud,
        "--vm-conf",
        str(VM_CONF_DIR / cloud / VM_CONF_FILES[cloud]),
        "--instances-name",
        "example",
        "--cloud-cred",
        str(ROOT.parents[1] / "docs" / cloud / "cred-example.yaml"),
        "-c",
        custom_arg,
        "--log-dir",
        str(tmp_path / "logs"),
        "--disable-console-log",
    ]
    try:
        assert cli.main(argv) == cli.EXIT_OK
    finally:
        logger.close_handlers()
