"""Tests for ceph_deploy.providers.ibmc.lookup (name -> resource lookups)."""

import pytest

from ceph_deploy.core.exceptions import ValidationError
from ceph_deploy.providers.ibmc.api import IbmcResourceNotFound
from ceph_deploy.providers.ibmc.lookup import ResourceResolver
from tests.unit.ibmc_fakes import VPC_NAME, FakeIbmcApi


@pytest.fixture
def api():
    return FakeIbmcApi()


@pytest.fixture
def resolver(api):
    return ResourceResolver(api, VPC_NAME)


class TestLookups:
    def test_vpc_id(self, resolver):
        assert resolver.vpc_id() == "vpc-1"

    def test_subnet_returns_whole_object(self, resolver):
        subnet = resolver.subnet("sn-2")
        assert subnet["id"] == "id-sn-2"
        assert subnet["zone"] == {"name": "test-2"}

    def test_security_group_id(self, resolver):
        assert resolver.security_group_id("test-sg") == "sg-1"

    def test_image_id(self, resolver):
        assert resolver.image_id("rhel-10") == "img-10"

    def test_key_id(self, resolver):
        assert resolver.key_id("test-key") == "key-1"


class TestNotFound:
    @pytest.mark.parametrize(
        "call, arg",
        [
            ("subnet", "nope"),
            ("security_group_id", "nope"),
            ("image_id", "nope"),
            ("key_id", "nope"),
        ],
    )
    def test_unknown_name(self, resolver, call, arg):
        with pytest.raises(IbmcResourceNotFound) as err:
            getattr(resolver, call)(arg)
        assert "nope" in str(err.value)

    def test_unknown_vpc(self, api):
        api.vpcs = []
        with pytest.raises(IbmcResourceNotFound):
            ResourceResolver(api, VPC_NAME).vpc_id()

    def test_not_found_is_a_validation_error(self, resolver):
        with pytest.raises(ValidationError):
            resolver.image_id("nope")

    def test_entry_without_id_is_not_found(self, api, resolver):
        api.keys = [{"name": "test-key"}]
        with pytest.raises(IbmcResourceNotFound):
            resolver.key_id("test-key")


class TestCaching:
    def test_repeated_lookups_call_the_api_once(self, api, resolver):
        for _ in range(3):
            resolver.subnet("sn-1")
            resolver.image_id("rhel-9")
            resolver.key_id("test-key")
            resolver.security_group_id("test-sg")

        assert api.calls.count("list_vpcs") == 1
        assert api.calls.count("list_subnets") == 1
        assert api.calls.count("list_images") == 1
        assert api.calls.count("list_keys") == 1
        assert api.calls.count("list_security_groups") == 1

    def test_failures_are_not_cached(self, api, resolver):
        api.keys = []
        with pytest.raises(IbmcResourceNotFound):
            resolver.key_id("late-key")
        api.keys = [{"name": "late-key", "id": "key-9"}]
        assert resolver.key_id("late-key") == "key-9"

    def test_different_names_are_cached_separately(self, api, resolver):
        assert resolver.image_id("rhel-9") == "img-9"
        assert resolver.image_id("rhel-10") == "img-10"
        assert api.calls.count("list_images") == 2
