"""Tests for OnecloudProvider.destroy_nodes."""

import pytest

from ceph_deploy.core.exceptions import NodeError
from ceph_deploy.providers.base import DestroyResult
from ceph_deploy.providers.onecloud import OnecloudProvider
from ceph_deploy.providers.onecloud.api import OnecloudApiError
from tests.unit.onecloud_fakes import FakeOnecloudApi, make_cloud_cred, make_waiter

CLUSTER = {"name": "ceph"}


@pytest.fixture
def api():
    fake = FakeOnecloudApi()
    fake.add_cluster(7, "ceph-inst-RUN1", ["ci-inst-RUN1-node2", "ci-inst-RUN1-node1"])
    fake.add_cluster(8, "ceph-other-RUN2", ["ci-other-RUN2-node1"])
    fake.add_cluster(9, "ceph-inst-other-RUN3", ["ci-inst-other-node1"])
    return fake


@pytest.fixture
def provider(api):
    return OnecloudProvider(make_cloud_cred(), {}, api=api, waiter=make_waiter())


def destroy(provider, env="inst", dry_run=False, cluster=None):
    return provider.destroy_nodes(cluster or CLUSTER, env, {}, dry_run=dry_run)


class TestOnecloudDestroy:
    def test_dry_run_discovers_without_deleting(self, provider, api):
        result = destroy(provider, dry_run=True)
        assert result == DestroyResult(vms=["ci-inst-RUN1-node1", "ci-inst-RUN1-node2"])
        assert api.deleted == []
        assert api.deleted_clusters == []

    def test_destroys_matching_clusters_only(self, provider, api):
        result = destroy(provider)
        assert result.vms == ["ci-inst-RUN1-node1", "ci-inst-RUN1-node2"]
        assert len(api.deleted) == 2
        assert api.deleted_clusters == [7]

    def test_accepts_wrapped_cluster_section(self, provider, api):
        destroy(provider, cluster={"ceph-cluster": CLUSTER})
        assert api.deleted_clusters == [7]

    def test_no_matching_cluster(self, provider, api):
        assert destroy(provider, env="nothing") == DestroyResult()
        assert api.deleted == []
        assert api.deleted_clusters == []

    def test_cluster_name_is_part_of_the_match(self, provider, api):
        assert destroy(provider, cluster={"name": "site2"}).vms == []
        assert api.deleted == []

    def test_vms_are_deleted_before_the_cluster(self, provider, api):
        destroy(provider)
        calls = [c[0] for c in api.calls if c[0].startswith("delete")]
        assert calls == ["delete_vm", "delete_vm", "delete_cluster"]

    def test_fails_when_a_vm_stays_listed(self, provider, api):
        api.keep_deleted_vms = True
        with pytest.raises(NodeError, match="still listed"):
            destroy(provider)
        assert api.deleted_clusters == []

    def test_fails_when_a_vm_cannot_be_deleted(self, provider, api):
        api.delete_error = OnecloudApiError("DELETE failed", status=500)
        with pytest.raises(NodeError, match="Failed to remove"):
            destroy(provider)
        assert api.deleted_clusters == []

    def test_cluster_delete_not_supported_is_tolerated(self, provider, api):
        api.cluster_delete_error = OnecloudApiError("no", status=405)
        assert len(destroy(provider).vms) == 2

    def test_cluster_delete_failure_is_reported(self, provider, api):
        api.cluster_delete_error = OnecloudApiError("boom", status=500)
        with pytest.raises(NodeError, match="Failed to remove cluster"):
            destroy(provider)

    def test_logs_do_not_contain_secrets(self, provider, caplog):
        caplog.set_level("DEBUG")
        destroy(provider)
        assert "example-api-token" not in caplog.text
