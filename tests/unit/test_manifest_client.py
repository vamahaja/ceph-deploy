"""Manifest client: download rules, parsing and error handling."""

import logging

import pytest
import requests

from ceph_deploy.core.exceptions import ManifestError
from ceph_deploy.manifest.client import fetch_manifest, manifest_url, parse_records
from ceph_deploy.manifest.config import ManifestConfig

TOKEN = "s3cr3t-token-value"

MANIFEST = """
nightly:
  version: 19.2.3-414
  repositories:
    default:
      centos-9: https://repo.invalid/squid/centos/9
  images:
    ceph-base: quay.invalid/ceph:abc
released:
  version: 19.2.3-400
  repo_ids:
    rhel-9: rhceph-tools
  repositories:
    default:
      rhel-9: https://repo.invalid/rhel9
"""


class FakeResponse:
    def __init__(self, status_code=200, text=""):
        self.status_code = status_code
        self.text = text


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response or FakeResponse(200, MANIFEST)
        self.error = error
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return self.response


def test_url_uses_the_flavor_directory():
    config = ManifestConfig(url="https://git.invalid/m", ref="main")
    assert (
        manifest_url(config, "community", "squid")
        == "https://git.invalid/m/main/ceph/squid.yaml"
    )
    assert (
        manifest_url(config, "ibm", "9.0") == "https://git.invalid/m/main/ibm/9.0.yaml"
    )
    assert (
        manifest_url(config, "redhat", "8.1")
        == "https://git.invalid/m/main/redhat/8.1.yaml"
    )


def test_fetch_uses_a_timeout_and_never_disables_verification():
    session = FakeSession()
    fetch_manifest(ManifestConfig(), "community", "squid", session)
    _, kwargs = session.calls[0]
    assert kwargs["timeout"]
    assert "verify" not in kwargs


def test_token_is_sent_only_when_configured():
    anonymous = FakeSession()
    fetch_manifest(ManifestConfig(), "community", "squid", anonymous)
    assert "Authorization" not in anonymous.calls[0][1]["headers"]

    authenticated = FakeSession()
    fetch_manifest(ManifestConfig(token=TOKEN), "community", "squid", authenticated)
    headers = authenticated.calls[0][1]["headers"]
    assert headers["Authorization"] == f"Bearer {TOKEN}"


def test_not_found_returns_none():
    session = FakeSession(FakeResponse(404))
    assert fetch_manifest(ManifestConfig(), "community", "nope", session) is None


@pytest.mark.parametrize("status", [401, 403])
def test_denied_access_is_reported_without_the_token(status):
    session = FakeSession(FakeResponse(status))
    with pytest.raises(ManifestError) as exc:
        fetch_manifest(ManifestConfig(token=TOKEN), "ibm", "9.0", session)
    assert str(status) in str(exc.value)
    assert TOKEN not in str(exc.value)


def test_other_http_errors_fail():
    session = FakeSession(FakeResponse(500))
    with pytest.raises(ManifestError, match="500"):
        fetch_manifest(ManifestConfig(), "ibm", "9.0", session)


def test_network_errors_fail_without_leaking_the_token(caplog):
    session = FakeSession(error=requests.ConnectionError(f"boom {TOKEN}"))
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ManifestError) as exc:
            fetch_manifest(ManifestConfig(token=TOKEN), "ibm", "9.0", session)
    assert TOKEN not in str(exc.value)
    # The request URL and headers are not logged either.
    assert "Authorization" not in caplog.text


@pytest.mark.parametrize("text", ["a: [", "- x", "a: 1", ""])
def test_content_that_is_not_a_manifest_fails(text):
    session = FakeSession(FakeResponse(200, text))
    with pytest.raises(ManifestError):
        fetch_manifest(ManifestConfig(), "community", "squid", session)


def test_parse_records():
    records = parse_records(
        "redhat",
        "8.1",
        fetch_manifest(ManifestConfig(), "redhat", "8.1", FakeSession()),
    )
    assert [rec.build for rec in records] == ["nightly", "released"]
    nightly, released = records
    assert nightly.ceph_version == "19.2.3-414"
    assert nightly.repositories == {
        "default": {"centos-9": "https://repo.invalid/squid/centos/9"}
    }
    assert nightly.images == {"ceph-base": "quay.invalid/ceph:abc"}
    assert nightly.repo_ids == {}
    assert released.repo_ids == {"rhel-9": "rhceph-tools"}
    assert released.os_names == ["rhel-9"]


@pytest.mark.parametrize(
    "data",
    [
        {"nightly": {"repositories": ["x"]}},
        {"nightly": {"repositories": {"default": "x"}}},
        {"nightly": {"images": "x"}},
        {"nightly": {"repo_ids": ["x"]}},
    ],
)
def test_malformed_sections_fail(data):
    with pytest.raises(ManifestError):
        parse_records("community", "squid", data)


@pytest.mark.parametrize("key", ["repositories", "images", "repo_ids"])
@pytest.mark.parametrize("value", [[], "", 0, False, None])
def test_falsy_non_mappings_are_rejected(key, value):
    with pytest.raises(ManifestError, match=key):
        parse_records("community", "squid", {"nightly": {key: value}})


@pytest.mark.parametrize("value", [[], "", 0, False, None])
def test_falsy_non_mapping_datacenter_is_rejected(value):
    data = {"nightly": {"repositories": {"default": value}}}
    with pytest.raises(ManifestError, match="repositories"):
        parse_records("community", "squid", data)


@pytest.mark.parametrize("key", ["repositories", "images", "repo_ids"])
def test_empty_mappings_are_accepted(key):
    (record,) = parse_records("community", "squid", {"nightly": {key: {}}})
    assert not getattr(record, key)


def test_section_without_optional_keys_is_accepted():
    (record,) = parse_records("community", "squid", {"nightly": {"version": "1"}})
    assert record.repositories == {} and record.images == {}
