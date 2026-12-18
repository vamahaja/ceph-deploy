"""Manifest filters, ordering and the list_builds entry point."""

import pytest

from ceph_deploy.core.exceptions import ManifestError, ValidationError
from ceph_deploy.manifest import ManifestConfig, list_builds
from ceph_deploy.manifest.filters import filter_records, narrow, release_sort_key
from ceph_deploy.manifest.models import BuildRecord, build_sort_key


def record(build, release="8.1", flavor="redhat", repositories=None, repo_ids=None):
    return BuildRecord(
        flavor=flavor,
        release=release,
        build=build,
        ceph_version="1.0",
        repositories=repositories
        if repositories is not None
        else {
            "default": {
                "rhel-9": "https://r.invalid/9",
                "rhel-10": "https://r.invalid/10",
            },
            "eu-de": {"rhel-9": "https://lab.invalid/9"},
        },
        images={"ceph-base": "img"},
        repo_ids=repo_ids or {},
    )


def test_latest_and_sanity_are_aliases():
    records = [record("nightly"), record("stable"), record("rc")]
    assert [r.build for r in filter_records(records, "latest")] == ["nightly"]
    assert [r.build for r in filter_records(records, "sanity")] == ["stable"]
    assert [r.build for r in filter_records(records, "rc")] == ["rc"]


def test_os_filter_drops_sections_without_the_os_and_narrows_the_rest():
    both = record("nightly")
    only9 = record(
        "hotfix", repositories={"default": {"rhel-9": "https://r.invalid/9"}}
    )
    result = filter_records([both, only9], os_name="rhel-10")
    assert [r.build for r in result] == ["nightly"]
    assert result[0].repositories == {"default": {"rhel-10": "https://r.invalid/10"}}
    assert result[0].images == {"ceph-base": "img"}


def test_os_filter_narrows_repo_ids():
    rec = record("released", repo_ids={"rhel-9": "a", "rhel-10": "b"})
    (result,) = filter_records([rec], os_name="rhel-10")
    assert result.repo_ids == {"rhel-10": "b"}


def test_datacenter_filter():
    (result,) = filter_records([record("nightly")], datacenter="eu-de")
    assert list(result.repositories) == ["eu-de"]
    assert filter_records([record("nightly")], datacenter="tucson") == []


def test_os_and_datacenter_together():
    (result,) = filter_records(
        [record("nightly")], os_name="rhel-9", datacenter="eu-de"
    )
    assert result.repositories == {"eu-de": {"rhel-9": "https://lab.invalid/9"}}
    assert (
        filter_records([record("nightly")], os_name="rhel-10", datacenter="eu-de") == []
    )


def test_unknown_os_matches_nothing():
    assert filter_records([record("nightly")], os_name="rhel-11") == []


def test_narrow_does_not_change_the_record():
    rec = record("nightly")
    narrow(rec, "rhel-9", "eu-de")
    assert len(rec.repositories["default"]) == 2


def test_build_order():
    builds = [
        "z1",
        "hotfix",
        "z10",
        "released",
        "custom",
        "respin",
        "rc",
        "stable",
        "z2",
        "nightly",
    ]
    assert sorted(builds, key=build_sort_key) == [
        "nightly",
        "stable",
        "rc",
        "respin",
        "released",
        "hotfix",
        "z10",
        "z2",
        "z1",
        "custom",
    ]


def test_release_order_is_numeric_then_by_name():
    names = ["9.0", "10.0", "8.1", "squid", "main"]
    assert sorted(names, key=release_sort_key) == [
        "8.1",
        "9.0",
        "10.0",
        "main",
        "squid",
    ]


def test_records_are_ordered_by_release_then_build():
    records = [
        record("released", "10.0"),
        record("nightly", "9.0"),
        record("z1", "9.0"),
        record("rc", "9.0"),
    ]
    result = filter_records(records)
    assert [(r.release, r.build) for r in result] == [
        ("9.0", "nightly"),
        ("9.0", "rc"),
        ("9.0", "z1"),
        ("10.0", "released"),
    ]


def test_to_dict_summary_and_full():
    rec = record("released", repo_ids={"rhel-9": "a"})
    assert rec.to_dict(summary=True) == {
        "flavor": "redhat",
        "release": "8.1",
        "build": "released",
        "ceph_version": "1.0",
        "os": ["rhel-10", "rhel-9"],
    }
    full = rec.to_dict()
    assert set(full) == {
        "flavor",
        "release",
        "build",
        "ceph_version",
        "os",
        "repositories",
        "images",
        "repo_ids",
    }
    assert "repo_ids" not in record("nightly").to_dict()


SQUID = """
nightly:
  version: 19.2.3-414
  repositories:
    default:
      centos-9: https://repo.invalid/squid
  images:
    ceph-base: quay.invalid/ceph:abc
"""
MAIN = """
nightly:
  version: 22.0.0-1
  repositories:
    default:
      centos-9: https://repo.invalid/main
      rocky-10: https://repo.invalid/main-rocky
  images:
    ceph-base: quay.invalid/ceph:def
"""


class Response:
    def __init__(self, status_code, text=""):
        self.status_code = status_code
        self.text = text


class Session:
    """Serves squid and main; every other release is a 404."""

    FILES = {"/ceph/squid.yaml": SQUID, "/ceph/main.yaml": MAIN}

    def __init__(self):
        self.urls = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        for suffix, text in self.FILES.items():
            if url.endswith(suffix):
                return Response(200, text)
        return Response(404)


def test_list_all_community_builds_skips_missing_releases():
    session = Session()
    result = list_builds(ManifestConfig(), "community", session=session)
    assert [(r.release, r.build) for r in result.records] == [
        ("main", "nightly"),
        ("squid", "nightly"),
    ]
    assert result.missing_releases == ["tentacle", "umbrella"]
    assert len(session.urls) == 4


def test_list_one_release_reads_one_file():
    session = Session()
    result = list_builds(
        ManifestConfig(), "community", release="squid", session=session
    )
    assert len(session.urls) == 1
    assert [r.ceph_version for r in result.records] == ["19.2.3-414"]


def test_list_latest_of_a_release():
    result = list_builds(
        ManifestConfig(),
        "community",
        release="squid",
        build="latest",
        session=Session(),
    )
    assert [r.build for r in result.records] == ["nightly"]


def test_list_with_os_filter():
    result = list_builds(
        ManifestConfig(),
        "community",
        release="main",
        os_name="rocky-10",
        session=Session(),
    )
    assert result.records[0].repositories == {
        "default": {"rocky-10": "https://repo.invalid/main-rocky"}
    }


def test_configured_releases_replace_the_known_ones():
    session = Session()
    config = ManifestConfig(releases={"community": ("squid",)})
    list_builds(config, "community", session=session)
    assert len(session.urls) == 1


def test_missing_requested_release_is_reported():
    result = list_builds(
        ManifestConfig(), "community", release="nope", session=Session()
    )
    assert result.records == []
    assert result.missing_releases == ["nope"]


def test_http_errors_propagate():
    class Failing:
        def get(self, url, **kwargs):
            return Response(500)

    with pytest.raises(ManifestError):
        list_builds(ManifestConfig(), "community", release="squid", session=Failing())


@pytest.mark.parametrize(
    "kwargs",
    [
        {"flavor": "other"},
        {"flavor": "community", "release": "../x"},
        {"flavor": "community", "build": "a b"},
        {"flavor": "community", "os_name": "rhel/9"},
        {"flavor": "community", "datacenter": ""},
    ],
)
def test_invalid_filters_are_rejected_before_any_request(kwargs):
    session = Session()
    with pytest.raises(ValidationError):
        list_builds(ManifestConfig(), session=session, **kwargs)
    assert session.urls == []
