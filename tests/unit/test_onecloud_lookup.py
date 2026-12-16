"""Tests for ceph_deploy.providers.onecloud.lookup."""

import pytest

from ceph_deploy.core.exceptions import ValidationError
from ceph_deploy.providers.onecloud import lookup
from ceph_deploy.providers.onecloud.api import OnecloudApiError
from tests.unit.onecloud_fakes import FakeOnecloudApi, image


@pytest.fixture
def api():
    return FakeOnecloudApi()


class TestApiOsName:
    @pytest.mark.parametrize(
        "name,expected",
        [("RHEL", "RedHat"), ("centos", "CentOS"), ("SLES", "SuSE"), ("", "RedHat")],
    )
    def test_mapping(self, name, expected):
        assert lookup.api_os_name(name) == expected

    def test_unknown_defaults_to_redhat(self):
        assert lookup.api_os_name("plan9") == "RedHat"


class TestResolveImage:
    def test_preferred_image_wins(self, api):
        api.images = [image(1), image(537)]
        assert lookup.resolve_image(api, "TUC", 537) == 537

    def test_filters_are_sent_to_the_api(self, api):
        lookup.resolve_image(api, "TUC", 537, arch="x86_64", os_name="RHEL")
        assert api.calls[0] == ("list_images", "TUC", "x86_64", "RedHat")

    def test_first_image_without_preference(self, api):
        api.images = [image(5), image(6)]
        assert lookup.resolve_image(api, "TUC") == 5

    def test_windows_images_are_skipped(self, api):
        api.images = [image(1, "Windows Server 2022"), image(2, os="Windows"), image(3)]
        assert lookup.resolve_image(api, "TUC") == 3

    def test_unavailable_preferred_falls_back_to_the_site_images(self, api):
        api.images = [image(5), image(6)]
        assert lookup.resolve_image(api, "TUC", 99) == 5

    def test_version_is_preferred(self, api):
        api.images = [image(1, "RHEL 9.4"), image(2, "RHEL 9.8")]
        assert lookup.resolve_image(api, "TUC", version="9.8") == 2

    def test_closest_version_when_none_matches(self, api):
        api.images = [image(1, "RHEL 9.2"), image(2, "RHEL 9.7"), image(3, "RHEL 8.4")]
        assert lookup.resolve_image(api, "TUC", version="9.8") == 2

    def test_version_does_not_match_inside_a_longer_number(self, api):
        api.images = [image(1, "RHEL 19.8"), image(2, "RHEL 9.8")]
        assert lookup.resolve_image(api, "TUC", version="9.8") == 2

    def test_arch_filter(self, api):
        api.images = [image(1, arch="s390x"), image(2, arch="x86_64")]
        assert lookup.resolve_image(api, "TUC", arch="x86_64") == 2

    def test_arch_filter_keeps_all_when_nothing_matches(self, api):
        api.images = [image(1, arch="s390x")]
        assert lookup.resolve_image(api, "TUC", arch="x86_64") == 1

    def test_site_filter(self, api):
        api.images = [image(1, site="POK"), image(2, site="TUC")]
        assert lookup.resolve_image(api, "TUC") == 2

    def test_excluded_images_are_not_used(self, api):
        api.images = [image(1), image(2)]
        assert lookup.resolve_image(api, "TUC", 1, exclude=[1]) == 2

    def test_all_excluded_raises(self, api):
        api.images = [image(1)]
        with pytest.raises(ValidationError, match="No usable"):
            lookup.resolve_image(api, "TUC", exclude=[1])

    def test_empty_list_uses_preferred(self, api):
        api.images = []
        assert lookup.resolve_image(api, "TUC", 537) == 537

    def test_empty_list_without_preference_raises(self, api):
        api.images = []
        with pytest.raises(ValidationError):
            lookup.resolve_image(api, "TUC")

    def test_api_error_uses_preferred(self, api):
        def fail(*_a, **_k):
            raise OnecloudApiError("down")

        api.list_images = fail
        assert lookup.resolve_image(api, "TUC", 537) == 537

    def test_api_error_without_preference_propagates(self, api):
        def fail(*_a, **_k):
            raise OnecloudApiError("down")

        api.list_images = fail
        with pytest.raises(OnecloudApiError):
            lookup.resolve_image(api, "TUC")

    def test_alternative_id_fields(self, api):
        api.images = [{"id": "7", "name": "RHEL"}]
        assert lookup.resolve_image(api, "TUC") == 7


class TestResolveProject:
    def test_preferred_exists(self, api):
        api.projects = [{"projectid": 1}, {"id": 808}]
        assert lookup.resolve_project(api, "TUC", 808) == 808

    def test_preferred_missing_uses_first(self, api):
        api.projects = [{"projectid": 1}, {"projectid": 2}]
        assert lookup.resolve_project(api, "TUC", 808) == 1

    def test_first_without_preference(self, api):
        api.projects = [{"projectid": 4}]
        assert lookup.resolve_project(api, "TUC") == 4

    def test_empty_list_uses_preferred(self, api):
        api.projects = []
        assert lookup.resolve_project(api, "TUC", 808) == 808

    def test_empty_list_without_preference_raises(self, api):
        api.projects = []
        with pytest.raises(ValidationError, match="project"):
            lookup.resolve_project(api, "TUC")

    def test_invalid_entries_are_skipped(self, api):
        api.projects = [{"projectid": "x"}, {"projectid": 3}]
        assert lookup.resolve_project(api, "TUC") == 3

    def test_api_error(self, api):
        def fail(*_a, **_k):
            raise OnecloudApiError("down")

        api.list_projects = fail
        assert lookup.resolve_project(api, "TUC", 808) == 808
        with pytest.raises(OnecloudApiError):
            lookup.resolve_project(api, "TUC")


class TestResolveVlan:
    def test_no_site_returns_preferred(self, api):
        assert lookup.resolve_vlan(api, "", 5) == 5
        assert api.calls == []

    def test_preferred_is_available(self, api):
        api.networks = {
            "data": [{"site": "TUC", "vlan": 10}, {"site": "TUC", "vlan": 20}]
        }
        assert lookup.resolve_vlan(api, "TUC", 20) == 20

    def test_lowest_when_preferred_missing(self, api):
        api.networks = {
            "data": [{"site": "TUC", "vlan": 30}, {"site": "TUC", "vlan": 10}]
        }
        assert lookup.resolve_vlan(api, "TUC", 99) == 10

    def test_other_sites_are_ignored(self, api):
        api.networks = [{"site": "POK", "vlan": 1}, {"site": "Tucson", "vlan": 2}]
        assert lookup.resolve_vlan(api, "TUC") == 2

    def test_mapping_by_site(self, api):
        api.networks = {"data": {"TUC": [{"site": "TUC", "vlan": 4}]}}
        assert lookup.resolve_vlan(api, "TUC") == 4

    def test_no_vlan_ids_omits_the_vlan(self, api):
        api.networks = {"data": [{"site": "TUC", "vlan": None}]}
        assert lookup.resolve_vlan(api, "TUC", 2231) is None

    def test_api_error_omits_the_vlan(self, api):
        def fail(*_a, **_k):
            raise OnecloudApiError("down")

        api.list_networks = fail
        assert lookup.resolve_vlan(api, "TUC", 2231) is None

    def test_unusable_response(self, api):
        api.networks = "nonsense"
        assert lookup.resolve_vlan(api, "TUC") is None
