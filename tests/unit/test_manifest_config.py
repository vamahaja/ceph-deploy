"""Manifest configuration: defaults, validation and the token."""

import pytest

from ceph_deploy.core.exceptions import ValidationError
from ceph_deploy.manifest.config import (
    DEFAULT_REF,
    DEFAULT_URL,
    ManifestConfig,
    load_config,
    parse_config,
)
from ceph_deploy.manifest.models import KNOWN_RELEASES

TOKEN = "s3cr3t-token-value"


def test_defaults_without_a_manifest_section():
    config = parse_config({})
    assert config.url == DEFAULT_URL
    assert config.ref == DEFAULT_REF
    assert config.token == ""
    assert config.releases_for("community") == KNOWN_RELEASES["community"]


def test_overrides_are_applied():
    config = parse_config(
        {
            "manifest": {
                "url": "https://git.example.com/org/manifest/",
                "ref": "feature/x",
                "token_env": "MY_TOKEN",
                "releases": {"community": ["squid", "main"]},
            }
        },
        environ={"MY_TOKEN": TOKEN},
    )
    assert config.url == "https://git.example.com/org/manifest"
    assert config.ref == "feature/x"
    assert config.token == TOKEN
    assert config.releases_for("community") == ("squid", "main")
    assert config.releases_for("ibm") == KNOWN_RELEASES["ibm"]


def test_token_is_not_in_repr():
    assert TOKEN not in repr(ManifestConfig(token=TOKEN))


def test_missing_token_variable_names_the_variable_only():
    with pytest.raises(ValidationError) as exc:
        parse_config({"manifest": {"token_env": "MY_TOKEN"}}, environ={})
    assert "MY_TOKEN" in str(exc.value)


@pytest.mark.parametrize(
    "section",
    [
        {"url": "http://git.example.com/x"},
        {"url": "https://user:pw@git.example.com/x"},
        {"url": "https://git.example.com/x?a=b"},
        {"url": ""},
        {"url": 5},
        {"ref": "../etc"},
        {"ref": "a b"},
        {"ref": ""},
        {"token_env": "not valid"},
        {"token_env": 5},
        {"releases": ["squid"]},
        {"releases": {"unknown": ["squid"]}},
        {"releases": {"community": []}},
        {"releases": {"community": ["../squid"]}},
        {"releases": {"community": "squid"}},
        {"unknown": 1},
    ],
)
def test_invalid_values_are_rejected(section):
    with pytest.raises(ValidationError):
        parse_config({"manifest": section}, environ={"MY_TOKEN": TOKEN})


def test_credentials_in_the_url_are_not_echoed():
    with pytest.raises(ValidationError) as exc:
        parse_config({"manifest": {"url": "https://user:hunter2@git.example.com"}})
    assert "hunter2" not in str(exc.value)


def test_manifest_section_must_be_a_mapping():
    with pytest.raises(ValidationError):
        parse_config({"manifest": ["x"]})


def test_load_config_reads_the_given_file(tmp_path):
    path = tmp_path / "conf.yaml"
    path.write_text("manifest:\n  ref: dev\n", encoding="utf-8")
    assert load_config(path).ref == "dev"


def test_load_config_requires_the_given_file(tmp_path):
    with pytest.raises(ValidationError):
        load_config(tmp_path / "missing.yaml")


def test_load_config_uses_the_default_file_when_present(tmp_path):
    path = tmp_path / ".ceph-deploy.yaml"
    path.write_text("manifest:\n  ref: dev\n", encoding="utf-8")
    assert load_config(default_file=path).ref == "dev"


def test_load_config_without_any_file_uses_defaults(tmp_path):
    config = load_config(default_file=tmp_path / "absent.yaml")
    assert config == ManifestConfig()
