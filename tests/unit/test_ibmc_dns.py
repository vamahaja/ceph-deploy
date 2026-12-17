"""Tests for ceph_deploy.providers.ibmc.dns (A/PTR records)."""

import pytest

from ceph_deploy.providers.ibmc.api import IbmcApiError, IbmcResourceNotFound
from ceph_deploy.providers.ibmc.dns import (
    DNS_RETRY_TRIES,
    RECORD_TTL,
    DnsRecords,
)
from tests.unit.ibmc_fakes import DNS_SVC_ID, ZONE_NAME, FakeIbmcApi, sdk_error


@pytest.fixture
def api():
    return FakeIbmcApi()


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def dns(api, sleeps):
    return DnsRecords(api, ZONE_NAME, DNS_SVC_ID, sleep_fn=sleeps.append)


def records_of(api, record_type):
    return [r for r in api.records.values() if r["type"] == record_type]


class TestZone:
    def test_zone_id_found_and_cached(self, api, dns):
        assert dns.zone_id() == "zone-1"
        assert dns.zone_id() == "zone-1"
        assert api.calls.count("list_dns_zones") == 1

    def test_zone_not_found(self, api, dns):
        api.zones = [{"name": "other.example.invalid", "id": "zone-9"}]
        with pytest.raises(IbmcResourceNotFound):
            dns.zone_id()

    def test_failed_lookup_is_not_cached(self, api, dns):
        api.zones = []
        with pytest.raises(IbmcResourceNotFound):
            dns.zone_id()
        api.zones = [{"name": ZONE_NAME, "id": "zone-2"}]
        assert dns.zone_id() == "zone-2"


class TestAddNodeRecords:
    def test_creates_a_and_ptr(self, api, dns):
        dns.add_node_records("node-1", "10.0.0.5")

        (a_record,) = records_of(api, "A")
        (ptr,) = records_of(api, "PTR")
        assert a_record["name"] == "node-1"
        assert a_record["rdata"] == {"ip": "10.0.0.5"}
        assert a_record["ttl"] == RECORD_TTL
        assert ptr["name"] == "10.0.0.5"
        assert ptr["rdata"] == {"ptrdname": f"node-1.{ZONE_NAME}"}
        assert ptr["ttl"] == RECORD_TTL

    def test_replaces_stale_records_of_same_ip(self, api, dns):
        dns.add_node_records("old-node", "10.0.0.5")
        old_ids = set(api.records)

        dns.add_node_records("new-node", "10.0.0.5")

        assert old_ids.isdisjoint(api.records)
        assert [r["name"] for r in records_of(api, "A")] == ["new-node"]
        assert [r["rdata"]["ptrdname"] for r in records_of(api, "PTR")] == [
            f"new-node.{ZONE_NAME}"
        ]

    def test_replaces_stale_a_record_of_same_name(self, api, dns):
        dns.add_node_records("node-1", "10.0.0.5")
        dns.add_node_records("node-1", "10.0.0.6")

        (a_record,) = records_of(api, "A")
        assert a_record["rdata"] == {"ip": "10.0.0.6"}

    def test_does_not_touch_other_nodes(self, api, dns):
        dns.add_node_records("node-1", "10.0.0.5")
        dns.add_node_records("node-2", "10.0.0.6")

        assert sorted(r["name"] for r in records_of(api, "A")) == ["node-1", "node-2"]
        assert len(records_of(api, "PTR")) == 2

    def test_retries_api_errors_with_backoff(self, api, dns, sleeps):
        api.dns_errors = [sdk_error(503), sdk_error(429)]

        dns.add_node_records("node-1", "10.0.0.5")

        assert len(records_of(api, "A")) == 1
        assert len(sleeps) == 2
        assert sleeps[1] > sleeps[0]

    def test_retry_is_bounded(self, api, dns, sleeps):
        api.dns_errors = [sdk_error(503) for _ in range(DNS_RETRY_TRIES + 5)]

        with pytest.raises(IbmcApiError):
            dns.add_node_records("node-1", "10.0.0.5")

        assert api.calls.count("create_record") == DNS_RETRY_TRIES
        assert len(sleeps) == DNS_RETRY_TRIES - 1

    def test_missing_zone_is_not_retried(self, api, dns, sleeps):
        api.zones = []
        with pytest.raises(IbmcResourceNotFound):
            dns.add_node_records("node-1", "10.0.0.5")
        assert sleeps == []


class TestRemoveNodeRecords:
    def test_removes_a_and_linked_ptr(self, api, dns):
        dns.add_node_records("node-1", "10.0.0.5")
        dns.add_node_records("node-2", "10.0.0.6")

        dns.remove_node_records("node-1")

        assert [r["name"] for r in records_of(api, "A")] == ["node-2"]
        assert [r["name"] for r in records_of(api, "PTR")] == ["10.0.0.6"]

    def test_unknown_node_is_a_no_op(self, api, dns):
        dns.remove_node_records("ghost")
        assert "delete_record" not in api.calls

    def test_a_record_without_ptr(self, api, dns):
        dns.add_node_records("node-1", "10.0.0.5")
        for record in records_of(api, "A"):
            record["linked_ptr_record"] = None

        dns.remove_node_records("node-1")

        assert records_of(api, "A") == []
        assert len(records_of(api, "PTR")) == 1
