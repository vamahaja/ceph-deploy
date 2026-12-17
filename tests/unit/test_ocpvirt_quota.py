"""Tests for ceph_deploy.providers.ocpvirt.quota."""

import pytest

from ceph_deploy.core.exceptions import ProviderError, ValidationError
from ceph_deploy.providers.ocpvirt.api import KubeApiError
from ceph_deploy.providers.ocpvirt.quota import (
    QuotaChecker,
    format_bytes_gib,
    format_cpu_millicores,
    quantity_to_bytes,
    quantity_to_millicores,
    storage_class_quota_key,
)
from tests.unit.ocpvirt_fakes import (
    FakeKubeApi,
    instancetype,
    limit_range,
    resource_quota,
)

GIB = 1024**3


def _checker(api=None, storage_class="sc-one"):
    return QuotaChecker(api or FakeKubeApi(), "test-ns", storage_class), api


class TestQuantities:
    @pytest.mark.parametrize(
        "value, expected",
        [("1", 1000), ("500m", 500), ("1.5", 1500), (2, 2000), ("0", 0)],
    )
    def test_millicores(self, value, expected):
        assert quantity_to_millicores(value) == expected

    @pytest.mark.parametrize(
        "value, expected",
        [("1Gi", GIB), ("512Mi", 512 * 1024**2), ("1G", 10**9), (1024, 1024)],
    )
    def test_bytes(self, value, expected):
        assert quantity_to_bytes(value) == expected

    def test_invalid(self):
        with pytest.raises(ProviderError):
            quantity_to_bytes("abc")
        with pytest.raises(ProviderError):
            quantity_to_millicores("abc")

    def test_formatting(self):
        assert format_bytes_gib(2 * GIB) == "2Gi"
        assert format_bytes_gib(int(1.5 * GIB)) == "1.50Gi"
        assert format_cpu_millicores(3000) == "3"
        assert format_cpu_millicores(1500) == "1.5"

    def test_storage_key(self):
        assert (
            storage_class_quota_key("sc")
            == "sc.storageclass.storage.k8s.io/requests.storage"
        )


class TestLimitRange:
    def test_no_limit_ranges_skips(self):
        api = FakeKubeApi()
        checker = QuotaChecker(api, "ns")
        assert checker.namespace_resource_max() == {}
        checker.validate_limitrange(64, "512Gi")  # no error

    def test_tightest_of_container_and_pod(self):
        api = FakeKubeApi()
        api.limit_ranges = [
            limit_range(
                Container={"cpu": "8", "memory": "32Gi"},
                Pod={"cpu": "4", "memory": "64Gi"},
            )
        ]
        assert QuotaChecker(api, "ns").namespace_resource_max() == {
            "cpu": "4",
            "memory": "32Gi",
        }

    def test_dict_style_limit_range(self):
        api = FakeKubeApi()
        api.limit_ranges = [
            {"spec": {"limits": [{"type": "Container", "max": {"cpu": "2"}}]}}
        ]
        assert QuotaChecker(api, "ns").namespace_resource_max() == {"cpu": "2"}

    def test_ignores_other_types_and_missing_max(self):
        api = FakeKubeApi()
        api.limit_ranges = [limit_range(PersistentVolumeClaim={"storage": "1Gi"})]
        api.limit_ranges.append(limit_range(Container={}))
        assert QuotaChecker(api, "ns").namespace_resource_max() == {}

    def test_within_limit_passes(self):
        api = FakeKubeApi()
        api.limit_ranges = [limit_range(Container={"cpu": "20", "memory": "64Gi"})]
        QuotaChecker(api, "ns").validate_limitrange(19, "60Gi")

    def test_cpu_bump_exceeds(self):
        api = FakeKubeApi()
        api.limit_ranges = [limit_range(Container={"cpu": "20"})]
        with pytest.raises(ValidationError, match="cpu 20"):
            QuotaChecker(api, "ns").validate_limitrange(20, "8Gi")

    def test_memory_bump_exceeds(self):
        api = FakeKubeApi()
        api.limit_ranges = [limit_range(Container={"memory": "16Gi"})]
        with pytest.raises(ValidationError, match="memory 15Gi"):
            QuotaChecker(api, "ns").validate_limitrange(2, "15Gi")

    def test_both_errors_reported(self):
        api = FakeKubeApi()
        api.limit_ranges = [limit_range(Container={"cpu": "2", "memory": "4Gi"})]
        with pytest.raises(ValidationError) as info:
            QuotaChecker(api, "ns").validate_limitrange(4, "8Gi")
        assert "cpu 4" in str(info.value) and "memory 8Gi" in str(info.value)

    def test_list_failure_is_error(self):
        api = FakeKubeApi()

        def boom(namespace):
            raise KubeApiError("nope", 500)

        api.list_limit_ranges = boom
        with pytest.raises(KubeApiError):
            QuotaChecker(api, "ns").namespace_resource_max()


class TestEstimates:
    nodes = [
        {"no-of-volumes": 2, "disk-size": 20},
        {"no-of-volumes": 0},
        {},
    ]

    def test_pvc_peak_is_double(self):
        # (1+2) + (1+0) + (1+0) = 5 PVCs -> 10
        assert QuotaChecker.estimate_pvc_requirement(self.nodes) == 10

    def test_storage_root_double_blank_once(self):
        total = QuotaChecker.estimate_storage_bytes(self.nodes, "80Gi")
        assert total == 3 * 2 * 80 * GIB + 2 * 20 * GIB

    def test_storage_default_disk_size(self):
        total = QuotaChecker.estimate_storage_bytes(
            [{"no-of-volumes": 1}], root_disk_size=None
        )
        assert total == 2 * 80 * GIB + 15 * GIB

    def test_compute_custom(self):
        checker = QuotaChecker(FakeKubeApi(), "ns")
        out = checker.estimate_compute(3, cpu=4, memory="16Gi")
        assert out == {"cpu_millicores": 3 * 5000, "memory_bytes": 3 * 18 * GIB}

    def test_compute_instancetype_guest_only(self):
        api = FakeKubeApi()
        api.instancetypes = [instancetype("o1.large", cpu=2, memory="8Gi")]
        out = QuotaChecker(api, "ns").estimate_compute(2, instancetype="o1.large")
        assert out == {"cpu_millicores": 4000, "memory_bytes": 16 * GIB}

    def test_compute_zero_nodes(self):
        checker = QuotaChecker(FakeKubeApi(), "ns")
        assert checker.estimate_compute(0, cpu=1, memory="1Gi") == {
            "cpu_millicores": 0,
            "memory_bytes": 0,
        }

    def test_compute_missing_instancetype(self):
        with pytest.raises(ProviderError):
            QuotaChecker(FakeKubeApi(), "ns").estimate_compute(1, instancetype="nope")

    def test_compute_instancetype_without_guest(self):
        api = FakeKubeApi()
        api.instancetypes = [{"metadata": {"name": "x"}, "spec": {}}]
        with pytest.raises(ProviderError, match="guest"):
            QuotaChecker(api, "ns").estimate_compute(1, instancetype="x")

    def test_compute_needs_sizing(self):
        with pytest.raises(ValidationError):
            QuotaChecker(FakeKubeApi(), "ns").estimate_compute(1)


class TestEnsureQuota:
    def test_nothing_needed(self):
        api = FakeKubeApi()
        QuotaChecker(api, "ns").ensure_quota()
        assert api.calls == []

    def test_no_quota_objects_skips(self):
        QuotaChecker(FakeKubeApi(), "ns").ensure_quota(pvc_needed=100)

    def test_pass(self):
        api = FakeKubeApi()
        api.resource_quotas = [
            resource_quota(
                "q", {"persistentvolumeclaims": "20"}, {"persistentvolumeclaims": "5"}
            )
        ]
        QuotaChecker(api, "ns").ensure_quota(pvc_needed=15)

    def test_pvc_shortfall(self):
        api = FakeKubeApi()
        api.resource_quotas = [
            resource_quota(
                "q", {"persistentvolumeclaims": "20"}, {"persistentvolumeclaims": "15"}
            )
        ]
        with pytest.raises(ProviderError, match="PVC count") as info:
            QuotaChecker(api, "ns").ensure_quota(pvc_needed=6)
        assert "ResourceQuota/q" in str(info.value)

    def test_storage_uses_storage_class_key(self):
        api = FakeKubeApi()
        key = storage_class_quota_key("sc-one")
        api.resource_quotas = [
            resource_quota(
                "q", {key: "100Gi", "requests.storage": "10Ti"}, {key: "90Gi"}
            )
        ]
        with pytest.raises(ProviderError, match="storage"):
            QuotaChecker(api, "ns", "sc-one").ensure_quota(storage_bytes=20 * GIB)

    def test_unscoped_storage_key(self):
        api = FakeKubeApi()
        api.resource_quotas = [resource_quota("q", {"requests.storage": "10Gi"})]
        with pytest.raises(ProviderError, match="requests.storage"):
            QuotaChecker(api, "ns", "").ensure_quota(storage_bytes=20 * GIB)

    def test_cpu_and_memory_shortfalls_listed_together(self):
        api = FakeKubeApi()
        api.resource_quotas = [
            resource_quota(
                "q",
                {"requests.cpu": "4", "limits.memory": "8Gi"},
                {"requests.cpu": "1"},
            )
        ]
        with pytest.raises(ProviderError) as info:
            QuotaChecker(api, "ns").ensure_quota(
                cpu_millicores=4000, memory_bytes=16 * GIB
            )
        text = str(info.value)
        assert "requests.cpu" in text and "limits.memory" in text

    def test_absent_keys_skipped(self):
        api = FakeKubeApi()
        api.resource_quotas = [resource_quota("q", {"pods": "1"})]
        QuotaChecker(api, "ns").ensure_quota(
            pvc_needed=50, storage_bytes=GIB, cpu_millicores=1000, memory_bytes=GIB
        )

    def test_terminating_scope_ignored(self):
        api = FakeKubeApi()
        api.resource_quotas = [
            resource_quota("term", {"requests.cpu": "0"}, scopes=["Terminating"]),
            resource_quota("open", {"requests.cpu": "10"}, scopes=["NotTerminating"]),
        ]
        QuotaChecker(api, "ns").ensure_quota(cpu_millicores=4000)

    def test_tightest_quota_wins(self):
        api = FakeKubeApi()
        api.resource_quotas = [
            resource_quota("big", {"requests.cpu": "100"}),
            resource_quota("small", {"requests.cpu": "2"}),
        ]
        with pytest.raises(ProviderError, match="ResourceQuota/small"):
            QuotaChecker(api, "ns").ensure_quota(cpu_millicores=3000)

    def test_acrq_total_used(self):
        api = FakeKubeApi()
        api.acrq_items = [
            {
                "metadata": {"name": "tenant"},
                "spec": {"quota": {"scopes": ["NotTerminating"]}},
                "status": {
                    "total": {
                        "hard": {"persistentvolumeclaims": "10"},
                        "used": {"persistentvolumeclaims": "9"},
                    }
                },
            }
        ]
        with pytest.raises(ProviderError, match="AppliedClusterResourceQuota/tenant"):
            QuotaChecker(api, "ns").ensure_quota(pvc_needed=2)

    def test_acrq_terminating_only_ignored(self):
        api = FakeKubeApi()
        api.resource_quotas = [resource_quota("q", {"persistentvolumeclaims": "100"})]
        api.acrq_items = [
            {
                "metadata": {"name": "x-terminating"},
                "spec": {"quota": {"scopes": ["Terminating"]}},
                "status": {"total": {"hard": {"persistentvolumeclaims": "0"}}},
            }
        ]
        QuotaChecker(api, "ns").ensure_quota(pvc_needed=4)

    def test_acrq_unavailable_is_ignored(self):
        api = FakeKubeApi()
        api.acrq_error = KubeApiError("no such resource", 404)
        api.resource_quotas = [resource_quota("q", {"persistentvolumeclaims": "100"})]
        QuotaChecker(api, "ns").ensure_quota(pvc_needed=4)

    def test_resource_quota_listing_failure_is_non_fatal(self):
        api = FakeKubeApi()

        def boom(namespace):
            raise KubeApiError("forbidden", 403)

        api.list_resource_quotas = boom
        QuotaChecker(api, "ns").ensure_quota(pvc_needed=4)

    def test_unparsable_hard_value(self):
        api = FakeKubeApi()
        api.resource_quotas = [resource_quota("q", {"persistentvolumeclaims": "many"})]
        with pytest.raises(ProviderError, match="parse"):
            QuotaChecker(api, "ns").ensure_quota(pvc_needed=1)
