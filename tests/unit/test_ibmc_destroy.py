"""Tests for IbmcProvider.destroy_nodes."""

import pytest

from ceph_deploy.providers.ibmc.provider import IbmcProvider
from tests.unit.ibmc_fakes import (
    FakeIbmcApi,
    make_cloud_cred,
    make_config,
    make_waiter,
)


@pytest.fixture
def api():
    return FakeIbmcApi()


@pytest.fixture
def waiter():
    return make_waiter()


@pytest.fixture
def provider(api, waiter, tmp_path):
    conf_dir = tmp_path / "ibmc"
    conf_dir.mkdir()
    (conf_dir / "test-vpc.yaml").write_text("{}")
    p = IbmcProvider(
        make_cloud_cred(),
        {"ibmc_vpc": "test-vpc"},
        conf_dir=conf_dir,
        api=api,
        waiter=waiter,
    )
    p._config = make_config()
    return p


class TestIbmcDestroy:
    def test_dry_run_discovers_without_deleting(self, provider, api):
        inst_name = "ceph-myenv-run1-node1"
        api.instances["inst-1"] = {
            "id": "inst-1",
            "name": inst_name,
            "status": "running",
            "vpc": {"id": "vpc-1", "name": "test-vpc"},
        }
        api.records["rec-1"] = {
            "id": "rec-1",
            "name": inst_name,
            "type": "A",
            "rdata": "10.1.0.5",
        }

        cluster_conf = {"ceph-cluster": {"name": "ceph"}}
        result = provider.destroy_nodes(
            cluster_conf,
            instances_name="myenv",
            custom_config={"ibmc_vpc": "test-vpc"},
            dry_run=True,
        )

        assert result.vms == [inst_name]
        assert inst_name in result.dns_records
        # Ensure instance was NOT deleted
        assert "inst-1" in api.instances
        assert "inst-1" not in api.deleted

    def test_destroy_deletes_instances_and_dns(self, provider, api):
        inst_name = "ceph-myenv-run1-node1"
        api.instances["inst-1"] = {
            "id": "inst-1",
            "name": inst_name,
            "status": "running",
            "vpc": {"id": "vpc-1", "name": "test-vpc"},
        }
        api.records["rec-1"] = {
            "id": "rec-1",
            "name": inst_name,
            "type": "A",
            "rdata": "10.1.0.5",
        }

        cluster_conf = {"ceph-cluster": {"name": "ceph"}}
        result = provider.destroy_nodes(
            cluster_conf,
            instances_name="myenv",
            custom_config={"ibmc_vpc": "test-vpc"},
            dry_run=False,
        )

        assert result.vms == [inst_name]
        assert "inst-1" in api.deleted
        assert "inst-1" not in api.instances

    def test_destroy_when_nothing_matches(self, provider, api):
        cluster_conf = {"ceph-cluster": {"name": "ceph"}}
        result = provider.destroy_nodes(
            cluster_conf,
            instances_name="nonexistent",
            custom_config={"ibmc_vpc": "test-vpc"},
            dry_run=False,
        )
        assert result.vms == []
        assert result.dns_records == []

    def test_destroy_ignores_instances_in_other_vpcs(self, provider, api):
        inst_matching_vpc = "ceph-myenv-run1-node1"
        inst_other_vpc = "ceph-myenv-run1-node2"
        api.instances["inst-1"] = {
            "id": "inst-1",
            "name": inst_matching_vpc,
            "status": "running",
            "vpc": {"id": "vpc-1", "name": "test-vpc"},
        }
        api.instances["inst-2"] = {
            "id": "inst-2",
            "name": inst_other_vpc,
            "status": "running",
            "vpc": {"id": "vpc-other", "name": "other-vpc"},
        }

        cluster_conf = {"ceph-cluster": {"name": "ceph"}}
        result = provider.destroy_nodes(
            cluster_conf,
            instances_name="myenv",
            custom_config={"ibmc_vpc": "test-vpc"},
            dry_run=False,
        )

        assert result.vms == [inst_matching_vpc]
        assert "inst-1" in api.deleted
        assert "inst-1" not in api.instances
        assert "inst-2" not in api.deleted
        assert "inst-2" in api.instances
