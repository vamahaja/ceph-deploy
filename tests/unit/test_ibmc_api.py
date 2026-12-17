"""Tests for ceph_deploy.providers.ibmc.api (mocked SDK, no network)."""

import logging
from unittest.mock import MagicMock, call, patch

import pytest
from ibm_cloud_sdk_core.api_exception import ApiException
from requests.exceptions import ConnectionError as RequestsConnectionError

from ceph_deploy.core.exceptions import ProviderError
from ceph_deploy.providers.ibmc import api as api_module
from ceph_deploy.providers.ibmc.api import (
    CONNECT_TIMEOUT,
    POOL_SIZE,
    RATE_LIMIT_MAX_WAIT,
    RATE_LIMIT_TRIES,
    READ_TIMEOUT,
    IbmcApi,
    IbmcApiError,
    Waiter,
    clear_shared_clients,
    get_dns_service,
    get_vpc_service,
    retry_on_rate_limit,
)
from tests.unit.ibmc_fakes import FakeClock, make_config

SECRET = "placeholder-iam-0000000000"


def rate_limited(retry_after=None, code=429):
    exc = ApiException(code=code, message="boom")
    if retry_after is not None:
        exc.http_response = MagicMock()
        exc.http_response.headers = {"Retry-After": str(retry_after)}
    return exc


class TestRetryOnRateLimit:
    def test_success_passthrough(self):
        fn = MagicMock(return_value="resp")
        sleep = MagicMock()
        assert retry_on_rate_limit(fn, "a", k=1, sleep_fn=sleep) == "resp"
        fn.assert_called_once_with("a", k=1)
        sleep.assert_not_called()

    def test_honors_retry_after(self):
        fn = MagicMock(side_effect=[rate_limited(7), "resp"])
        sleep = MagicMock()
        assert retry_on_rate_limit(fn, sleep_fn=sleep) == "resp"
        sleep.assert_called_once_with(7)

    def test_long_retry_after_does_not_burn_attempts(self):
        fn = MagicMock(side_effect=[rate_limited(300), "resp"])
        sleep = MagicMock()
        assert retry_on_rate_limit(fn, sleep_fn=sleep) == "resp"
        sleep.assert_called_once_with(300)

    def test_total_cooldown_is_bounded(self):
        fn = MagicMock(side_effect=rate_limited(300))
        sleep = MagicMock()
        with pytest.raises(ApiException):
            retry_on_rate_limit(fn, sleep_fn=sleep)
        honored = [c for c in sleep.call_args_list if c.args[0] == 300]
        assert len(honored) == RATE_LIMIT_MAX_WAIT // 300

    def test_exponential_backoff_without_header(self):
        fn = MagicMock(side_effect=[rate_limited()] * 4 + ["resp"])
        sleep = MagicMock()
        assert retry_on_rate_limit(fn, sleep_fn=sleep) == "resp"
        assert sleep.call_args_list == [call(5), call(10), call(20), call(40)]

    def test_backoff_is_capped(self):
        fn = MagicMock(side_effect=[rate_limited()] * 4 + ["resp"])
        sleep = MagicMock()
        with patch.object(api_module, "_MAX_BACKOFF", 12):
            retry_on_rate_limit(fn, sleep_fn=sleep)
        assert sleep.call_args_list == [call(5), call(10), call(12), call(12)]

    @pytest.mark.parametrize("header", ["0", "-3", "soon", ""])
    def test_non_positive_or_bad_retry_after_uses_backoff(self, header):
        exc = rate_limited(header)
        fn = MagicMock(side_effect=[exc, "resp"])
        sleep = MagicMock()
        retry_on_rate_limit(fn, sleep_fn=sleep)
        sleep.assert_called_once_with(5)

    def test_other_error_raises_immediately(self):
        fn = MagicMock(side_effect=ApiException(code=404, message="nope"))
        sleep = MagicMock()
        with pytest.raises(ApiException):
            retry_on_rate_limit(fn, sleep_fn=sleep)
        sleep.assert_not_called()

    def test_persistent_rate_limit_gives_up(self):
        fn = MagicMock(side_effect=rate_limited())
        with pytest.raises(ApiException):
            retry_on_rate_limit(fn, sleep_fn=MagicMock())
        assert fn.call_count == RATE_LIMIT_TRIES

    def test_non_api_exception_propagates(self):
        fn = MagicMock(side_effect=RuntimeError("x"))
        with pytest.raises(RuntimeError):
            retry_on_rate_limit(fn, sleep_fn=MagicMock())


class TestSharedClients:
    def setup_method(self):
        clear_shared_clients()

    def teardown_method(self):
        clear_shared_clients()

    def test_same_key_same_client(self):
        assert get_vpc_service(
            SECRET, "https://vpc.example.invalid"
        ) is get_vpc_service(SECRET, "https://vpc.example.invalid")
        assert get_dns_service(SECRET) is get_dns_service(SECRET)

    def test_different_key_or_url_distinct(self):
        a = get_vpc_service(SECRET, "https://vpc.example.invalid")
        assert a is not get_vpc_service(SECRET + "x", "https://vpc.example.invalid")
        assert a is not get_vpc_service(SECRET, "https://other.example.invalid")

    def test_vpc_and_dns_distinct(self):
        assert get_vpc_service(
            SECRET, "https://x.example.invalid"
        ) is not get_dns_service(SECRET, "https://x.example.invalid")

    def test_key_is_not_stored_in_cache_keys(self):
        get_vpc_service(SECRET, "https://vpc.example.invalid")
        assert all(SECRET not in str(key) for key in api_module._CLIENTS)

    def test_timeouts_and_pool(self):
        service = get_vpc_service(SECRET, "https://vpc.example.invalid")
        assert service.service_url == "https://vpc.example.invalid"
        assert service.http_config["timeout"] == (CONNECT_TIMEOUT, READ_TIMEOUT)
        adapter = service.http_client.get_adapter("https://vpc.example.invalid")
        assert adapter._pool_maxsize == POOL_SIZE

    def test_tls_verification_stays_on(self):
        service = get_vpc_service(SECRET, "https://vpc.example.invalid")
        assert service.disable_ssl_verification is False
        assert service.http_config.get("verify") is not False

    def test_dns_headers(self):
        service = get_dns_service(SECRET)
        assert service.service_url == "https://api.dns-svcs.cloud.ibm.com/v1"
        assert service.default_headers["Accept"] == "application/json"

    def test_from_config_uses_shared_clients(self):
        config = make_config()
        first = IbmcApi.from_config(config)
        second = IbmcApi.from_config(config)
        assert first._vpc is second._vpc
        assert first._dns is second._dns


class TestWaiter:
    def test_returns_when_condition_met(self):
        clock = FakeClock()
        waiter = Waiter(5, sleep_fn=clock.sleep, clock=clock.monotonic)
        assert waiter.wait(lambda attempt: attempt == 3, 100) is True
        assert clock.sleeps == [5, 5]

    def test_times_out_after_one_check(self):
        clock = FakeClock()
        waiter = Waiter(5, sleep_fn=clock.sleep, clock=clock.monotonic)
        assert waiter.wait(lambda attempt: False, 0) is False

    def test_times_out(self):
        clock = FakeClock()
        waiter = Waiter(5, sleep_fn=clock.sleep, clock=clock.monotonic)
        assert waiter.wait(lambda attempt: False, 12) is False
        assert clock.now >= 12


def make_api(vpc=None, dns=None):
    return IbmcApi(vpc or MagicMock(), dns or MagicMock(), sleep_fn=MagicMock())


def response(result):
    resp = MagicMock()
    resp.get_result.return_value = result
    return resp


class TestIbmcApi:
    def test_rate_limit_is_retried(self):
        vpc = MagicMock()
        vpc.get_subnet.side_effect = [rate_limited(2), response({"id": "s"})]
        api = make_api(vpc)
        assert api.get_subnet("s") == {"id": "s"}
        api._sleep.assert_called_once_with(2)

    def test_api_exception_becomes_generic_error(self):
        vpc = MagicMock()
        vpc.list_vpcs.side_effect = ApiException(
            code=500, message=f"detail with {SECRET}"
        )
        with pytest.raises(IbmcApiError) as exc_info:
            make_api(vpc).list_vpcs()
        assert exc_info.value.status == 500
        assert SECRET not in str(exc_info.value)
        assert "detail" not in str(exc_info.value)
        assert isinstance(exc_info.value, ProviderError)

    def test_transport_error_becomes_generic_error(self):
        vpc = MagicMock()
        vpc.list_keys.side_effect = RequestsConnectionError(f"host {SECRET}")
        with pytest.raises(IbmcApiError) as exc_info:
            make_api(vpc).list_keys()
        assert exc_info.value.status is None
        assert SECRET not in str(exc_info.value)

    def test_error_detail_only_at_debug(self, caplog):
        vpc = MagicMock()
        vpc.list_vpcs.side_effect = ApiException(code=500, message="server detail")
        with caplog.at_level(logging.INFO):
            with pytest.raises(IbmcApiError):
                make_api(vpc).list_vpcs()
        assert "server detail" not in caplog.text

    def test_pagination_is_followed(self):
        vpc = MagicMock()
        vpc.list_vpcs.side_effect = [
            response(
                {
                    "vpcs": [{"name": "a"}],
                    "next": {
                        "href": "https://x.example.invalid/v1/vpcs?start=p2&limit=100"
                    },
                }
            ),
            response({"vpcs": [{"name": "b"}]}),
        ]
        assert make_api(vpc).list_vpcs() == [{"name": "a"}, {"name": "b"}]
        assert vpc.list_vpcs.call_args_list == [
            call(limit=100),
            call(limit=100, start="p2"),
        ]

    def test_pagination_without_start_stops(self):
        vpc = MagicMock()
        vpc.list_vpcs.return_value = response(
            {
                "vpcs": [{"name": "a"}],
                "next": {"href": "https://x.example.invalid/v1/vpcs"},
            }
        )
        assert make_api(vpc).list_vpcs() == [{"name": "a"}]
        assert vpc.list_vpcs.call_count == 1

    def test_scoped_lookups_pass_filters(self):
        vpc = MagicMock()
        vpc.list_subnets.return_value = response({"subnets": []})
        vpc.list_security_groups.return_value = response({"security_groups": []})
        vpc.list_images.return_value = response({"images": []})
        api = make_api(vpc)
        api.list_subnets("vpc-1")
        api.list_security_groups("vpc-1")
        api.list_images("rhel-9")
        assert vpc.list_subnets.call_args.kwargs["vpc_id"] == "vpc-1"
        assert vpc.list_security_groups.call_args.kwargs["vpc_id"] == "vpc-1"
        assert vpc.list_images.call_args.kwargs["name"] == "rhel-9"

    def test_get_instance_404_is_none(self):
        vpc = MagicMock()
        vpc.get_instance.side_effect = ApiException(code=404, message="gone")
        assert make_api(vpc).get_instance("x") is None

    def test_get_instance_other_error_raises(self):
        vpc = MagicMock()
        vpc.get_instance.side_effect = ApiException(code=500, message="x")
        with pytest.raises(IbmcApiError):
            make_api(vpc).get_instance("x")

    def test_delete_instance_404_is_false(self):
        vpc = MagicMock()
        vpc.delete_instance.side_effect = ApiException(code=404, message="gone")
        assert make_api(vpc).delete_instance("x") is False

    def test_delete_instance_true(self):
        vpc = MagicMock()
        assert make_api(vpc).delete_instance("x") is True
        vpc.delete_instance.assert_called_once_with("x")

    def test_delete_instance_rate_limited_is_retried(self):
        vpc = MagicMock()
        vpc.delete_instance.side_effect = [rate_limited(), MagicMock()]
        api = make_api(vpc)
        assert api.delete_instance("x") is True
        assert vpc.delete_instance.call_count == 2

    def test_find_instance_exact_match(self):
        vpc = MagicMock()
        vpc.list_instances.return_value = response(
            {"instances": [{"name": "node10"}, {"name": "node1", "id": "i"}]}
        )
        assert make_api(vpc).find_instance("node1")["id"] == "i"
        assert make_api(vpc).find_instance("node") is None

    def test_instance_action(self):
        vpc = MagicMock()
        make_api(vpc).instance_action("i-1", "stop")
        vpc.create_instance_action.assert_called_once_with("i-1", type="stop")

    def test_floating_ips(self):
        vpc = MagicMock()
        vpc.list_instance_network_interface_floating_ips.return_value = response(
            {"floating_ips": [{"address": "1.2.3.4", "status": "available"}]}
        )
        assert make_api(vpc).list_floating_ips("i", "n")[0]["address"] == "1.2.3.4"

    def test_dns_zone_and_records(self):
        dns = MagicMock()
        dns.list_dnszones.return_value = response(
            {"dnszones": [{"name": "z", "id": "1"}]}
        )
        dns.list_resource_records.return_value = response(
            {"resource_records": [{"id": "r"}]}
        )
        api = make_api(dns=dns)
        assert api.list_dns_zones("svc") == [{"name": "z", "id": "1"}]
        assert api.list_records("svc", "z1", name="n", record_type="A") == [{"id": "r"}]
        kwargs = dns.list_resource_records.call_args.kwargs
        assert kwargs == {
            "instance_id": "svc",
            "dnszone_id": "z1",
            "limit": 1,
            "name": "n",
            "type": "A",
        }

    def test_create_and_delete_record(self):
        dns = MagicMock()
        api = make_api(dns=dns)
        api.create_record("svc", "z1", "A", "n", "rdata", 900)
        dns.create_resource_record.assert_called_once_with(
            instance_id="svc",
            dnszone_id="z1",
            type="A",
            ttl=900,
            name="n",
            rdata="rdata",
        )
        api.delete_record("svc", "z1", "r1")
        dns.delete_resource_record.assert_called_once_with(
            instance_id="svc", dnszone_id="z1", record_id="r1"
        )

    def test_create_instance_error_does_not_leak_user_data(self):
        vpc = MagicMock()
        vpc.create_instance.side_effect = ApiException(code=400, message="x")
        with pytest.raises(IbmcApiError) as exc_info:
            make_api(vpc).create_instance({"user_data": "ssh-ed25519 FAKEKEYDATA"})
        assert "FAKEKEYDATA" not in str(exc_info.value)
