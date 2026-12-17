"""Tests for ceph_deploy.providers.ocpvirt.api (mocked kubernetes clients)."""

import logging
from unittest import mock

import pytest

from ceph_deploy.providers.ocpvirt import api as api_module
from ceph_deploy.providers.ocpvirt.api import (
    REQUEST_TIMEOUT,
    KubeApi,
    KubeApiError,
    Poller,
    is_log_attempt,
)
from tests.unit.ocpvirt_fakes import CA_PEM, PLACEHOLDER_BEARER, FakeClock, make_config


class _HttpError(Exception):
    def __init__(self, status, body="BODY-WITH-SECRET"):
        super().__init__(body)
        self.status = status
        self.body = body


def _api():
    custom, core = mock.MagicMock(), mock.MagicMock()
    return KubeApi(custom, core), custom, core


class TestFromConfig:
    def _build(self, config):
        with (
            mock.patch.object(api_module.client, "ApiClient") as api_client,
            mock.patch.object(api_module.client, "CustomObjectsApi"),
            mock.patch.object(api_module.client, "CoreV1Api"),
        ):
            KubeApi.from_config(config)
            return api_client.call_args.args[0]

    def test_tls_verification_on_and_bearer_token(self):
        configuration = self._build(make_config())
        assert configuration.verify_ssl is True
        assert configuration.host == "https://api.example.invalid:6443"
        assert configuration.api_key["authorization"] == PLACEHOLDER_BEARER
        assert configuration.api_key_prefix["authorization"] == "Bearer"

    def test_ca_data_used(self):
        configuration = self._build(make_config(ca_cert_data=CA_PEM))
        assert configuration.ca_cert_data == CA_PEM
        assert configuration.verify_ssl is True

    def test_ca_file_preferred(self):
        configuration = self._build(
            make_config(ca_cert_data=CA_PEM, ssl_ca_cert="/tmp/ca.crt")
        )
        assert configuration.ssl_ca_cert == "/tmp/ca.crt"
        assert not configuration.ca_cert_data

    def test_verification_never_disabled(self):
        source = open(api_module.__file__, encoding="utf-8").read()
        assert "verify_ssl = False" not in source


class TestCalls:
    def test_timeout_is_applied(self):
        api, custom, _core = _api()
        custom.get_namespaced_custom_object.return_value = {"a": 1}
        assert api.get_object("g", "v", "p", "n", namespace="ns") == {"a": 1}
        assert (
            custom.get_namespaced_custom_object.call_args.kwargs["_request_timeout"]
            == REQUEST_TIMEOUT
        )

    def test_cluster_scoped_get(self):
        api, custom, _core = _api()
        custom.get_cluster_custom_object.return_value = {"b": 2}
        assert api.get_object("g", "v", "p", "n") == {"b": 2}

    def test_get_404_is_none(self):
        api, custom, _core = _api()
        custom.get_namespaced_custom_object.side_effect = _HttpError(404)
        assert api.get_object("g", "v", "p", "n", namespace="ns") is None

    def test_get_other_error_raises_generic(self):
        api, custom, _core = _api()
        custom.get_namespaced_custom_object.side_effect = _HttpError(500)
        with pytest.raises(KubeApiError) as info:
            api.get_object("g", "v", "p", "n", namespace="ns")
        assert info.value.status == 500
        assert "BODY-WITH-SECRET" not in str(info.value)

    def test_error_without_status(self):
        api, custom, _core = _api()
        custom.create_namespaced_custom_object.side_effect = OSError("conn reset")
        with pytest.raises(KubeApiError) as info:
            api.create_object("g", "v", "p", "ns", {})
        assert info.value.status is None
        assert "conn reset" not in str(info.value)

    def test_details_only_at_debug(self, caplog):
        api, custom, _core = _api()
        custom.create_namespaced_custom_object.side_effect = _HttpError(403)
        with caplog.at_level(logging.INFO, logger="ceph_deploy"):
            with pytest.raises(KubeApiError):
                api.create_object("g", "v", "p", "ns", {})
        assert "BODY-WITH-SECRET" not in caplog.text

    def test_list_objects(self):
        api, custom, _core = _api()
        custom.list_namespaced_custom_object.return_value = {"items": [{"x": 1}]}
        custom.list_cluster_custom_object.return_value = {"items": None}
        assert api.list_objects("g", "v", "p", "ns") == [{"x": 1}]
        assert api.list_objects("g", "v", "p") == []

    def test_delete_passes_body(self):
        api, custom, _core = _api()
        api.delete_object("g", "v", "p", "ns", "n")
        assert custom.delete_namespaced_custom_object.call_args.kwargs["body"] == {}

    def test_patch(self):
        api, custom, _core = _api()
        api.patch_object("g", "v", "p", "ns", "n", {"spec": {}})
        assert custom.patch_namespaced_custom_object.called

    def test_secrets(self):
        api, _custom, core = _api()
        api.create_secret("ns", "body")
        api.replace_secret("n", "ns", "body")
        api.delete_secret("n", "ns")
        core.create_namespaced_secret.assert_called_once()
        core.replace_namespaced_secret.assert_called_once()
        core.delete_namespaced_secret.assert_called_once()

    def test_read_secret_404(self):
        api, _custom, core = _api()
        core.read_namespaced_secret.side_effect = _HttpError(404)
        assert api.read_secret("n", "ns") is None

    def test_read_secret_error(self):
        api, _custom, core = _api()
        core.read_namespaced_secret.side_effect = _HttpError(403)
        with pytest.raises(KubeApiError):
            api.read_secret("n", "ns")

    def test_limit_ranges_and_quotas(self):
        api, _custom, core = _api()
        core.list_namespaced_limit_range.return_value = mock.Mock(items=[1])
        core.list_namespaced_resource_quota.return_value = mock.Mock(items=None)
        assert api.list_limit_ranges("ns") == [1]
        assert api.list_resource_quotas("ns") == []


class TestPoller:
    def test_success_first_try(self):
        clock = FakeClock()
        poller = Poller(5, clock.sleep, clock.monotonic)
        assert poller.wait(lambda attempt: True, 100) is True
        assert clock.sleeps == []

    def test_eventually_true(self):
        clock = FakeClock()
        poller = Poller(5, clock.sleep, clock.monotonic)
        assert poller.wait(lambda attempt: attempt >= 3, 100) is True
        assert clock.sleeps == [5, 5]

    def test_timeout(self):
        clock = FakeClock()
        poller = Poller(10, clock.sleep, clock.monotonic)
        assert poller.wait(lambda attempt: False, 25) is False
        assert clock.now >= 25

    def test_check_runs_at_least_once_with_zero_timeout(self):
        clock = FakeClock()
        poller = Poller(10, clock.sleep, clock.monotonic)
        calls = []
        assert poller.wait(lambda a: calls.append(a), 0) is False
        assert calls == [1]

    def test_log_attempts(self):
        assert [n for n in range(1, 14) if is_log_attempt(n)] == [1, 6, 12]
