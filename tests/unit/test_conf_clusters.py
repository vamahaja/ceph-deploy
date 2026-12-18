"""The cluster files under topologies pass the validation of every provider."""

from pathlib import Path

import pytest
import yaml

from ceph_deploy import cli
from ceph_deploy.cli import exit_codes
from ceph_deploy.cli.provision import up
from ceph_deploy.core import config, logger

REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT = REPO_ROOT / "topologies"
CLUSTERS = sorted(ROOT.rglob("*.yaml"))
OS_CONF_DIR = REPO_ROOT / "conf" / "os"
OS_CONF_FILES = {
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
    assert "onecloud/6node-2client-cluster.yaml" in names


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
        return exit_codes.EXIT_OK


CUSTOM_ARGS = {
    "ibmc": "ibmc_vpc=vpc-cephci",
    "ocpvirt": "ocpvirt_namespace=rdu3_ceph_ci",
    "onecloud": "onecloud_site=POK",
}


@pytest.mark.parametrize("cloud", ["ibmc", "ocpvirt", "onecloud"])
@pytest.mark.parametrize("path", CLUSTERS, ids=_id)
def test_cli_accepts_the_cluster(path, cloud, tmp_path, monkeypatch):
    monkeypatch.setattr(up, "Provisioner", _NoopProvisioner)
    custom_arg = CUSTOM_ARGS[cloud]
    argv = [
        "provision",
        "up",
        "--topology",
        str(path),
        "--output-cluster-conf",
        str(tmp_path / "cluster-conf.yaml"),
        "--provider",
        cloud,
        "--os-conf",
        str(OS_CONF_DIR / cloud / OS_CONF_FILES[cloud]),
        "--env",
        "example",
        "--credentials",
        str(REPO_ROOT / "docs" / cloud / "cred-example.yaml"),
        "-c",
        custom_arg,
        "--log-dir",
        str(tmp_path / "logs"),
        "--disable-console-log",
    ]
    try:
        assert cli.main(argv) == exit_codes.EXIT_OK
    finally:
        logger.close_handlers()
