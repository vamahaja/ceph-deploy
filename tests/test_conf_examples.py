"""The VM configurations under conf/vm pass validate_vm_conf."""

from pathlib import Path

import pytest
import yaml

from ceph_deploy import config

CONF = Path(__file__).resolve().parents[1] / "conf"
VM_CONF_DIR = CONF / "vm"
VM_CONFS = {
    "ibmc": ["rhel-9-latest.yaml", "rhel-10-latest.yaml"],
    "ocpvirt": ["rhel-9-latest.yaml", "rhel-10-latest.yaml"],
    "onecloud": [
        "rhel-9.8-server-x86_64-medium.yaml",
        "rhel-10.2-server-x86_64-medium.yaml",
    ],
}
CASES = [(cloud, name) for cloud, names in VM_CONFS.items() for name in names]


def load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("cloud", "name"), CASES)
def test_vm_conf_passes_validate_vm_conf(cloud, name):
    config.validate_vm_conf(load(VM_CONF_DIR / cloud / name), cloud)


@pytest.mark.parametrize("cloud", sorted(VM_CONFS))
def test_every_vm_conf_file_is_listed(cloud):
    files = sorted(p.name for p in (VM_CONF_DIR / cloud).glob("*.yaml"))
    assert files == sorted(VM_CONFS[cloud])
