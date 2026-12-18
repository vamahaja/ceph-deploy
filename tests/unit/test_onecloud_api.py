"""Tests for ceph_deploy.providers.onecloud.api (no network)."""

import pytest
import requests

from ceph_deploy.providers.onecloud import api as api_mod
from ceph_deploy.providers.onecloud.api import (
    OnecloudApi,
    OnecloudApiError,
    parse_items,
    vm_id,
    vm_ip,
    vm_name,
    vm_state,
)
from tests.unit.onecloud_fakes import BASE_URL, PLACEHOLDER_TOKEN, make_waiter


class FakeResponse:
    def __init__(self, status=200, payload=None, text="", content=None):
        self.status_code = status
        self._payload = payload
        self.text = text
        self.content = (
            content if content is not None else (b"x" if payload is not None else b"")
        )

    def json(self):
        if self._payload is ValueError:
            raise ValueError("bad json")
        return self._payload


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def make_api(*responses, ca=""):
    session = FakeSession(*responses)
    return OnecloudApi(BASE_URL + "/", PLACEHOLDER_TOKEN, ca, session=session), session


class TestParseItems:
    def test_list(self):
        assert parse_items([{"a": 1}, "x", {"b": 2}]) == [{"a": 1}, {"b": 2}]

    @pytest.mark.parametrize(
        "data",
        [{"data": [{"a": 1}]}, {"data": {"data": [{"a": 1}]}}, {"vms": [{"a": 1}]}],
    )
    def test_wrapped(self, data):
        assert parse_items(data, ("data", "vms")) == [{"a": 1}]

    @pytest.mark.parametrize("data", [None, "x", 5, {}, {"data": 3}])
    def test_other(self, data):
        assert parse_items(data) == []


class TestVmHelpers:
    def test_name(self):
        assert vm_name({"vmName": " web "}) == "web"
        assert vm_name({}) == ""

    def test_ip(self):
        assert vm_ip({"network": {"ipaddr": " 10.0.0.1 "}}) == "10.0.0.1"
        assert vm_ip({"floating_ip": "10.0.0.2"}) == "10.0.0.2"
        assert vm_ip({"network": None}) == ""

    def test_state(self):
        assert vm_state({"status": "RUNNING"}) == "running"
        assert vm_state({}) == ""

    def test_id(self):
        assert vm_id({"vmID": "5"}) == 5
        assert vm_id({"vmid": 0}) == 0
        assert vm_id({"vmid": "x"}) is None
        assert vm_id({}) is None


class TestRequest:
    def test_sends_to_base_url_with_timeout_and_verification(self):
        api, session = make_api(FakeResponse(200, []))
        api.list_projects("POK")
        method, url, kwargs = session.requests[0]
        assert (method, url) == ("GET", BASE_URL + "/projects")
        assert kwargs["params"] == {"site": "POK"}
        assert kwargs["timeout"] == api_mod.REQUEST_TIMEOUT
        assert kwargs["verify"] is True

    def test_ca_bundle_is_used_for_verification(self):
        api, session = make_api(FakeResponse(200, []), ca="/ca.pem")
        api.list_projects()
        assert session.requests[0][2]["verify"] == "/ca.pem"

    def test_default_session_has_auth_and_retry(self):
        session = OnecloudApi._build_session(PLACEHOLDER_TOKEN)
        assert session.headers["Authorization"] == f"Bearer {PLACEHOLDER_TOKEN}"
        retry = session.get_adapter("https://x").max_retries
        assert retry.allowed_methods == {"GET", "DELETE"}
        assert 429 in retry.status_forcelist

    def test_transport_error_is_wrapped_without_detail(self):
        api, _ = make_api(requests.ConnectionError(f"boom {PLACEHOLDER_TOKEN}"))
        with pytest.raises(OnecloudApiError) as err:
            api.list_projects()
        assert PLACEHOLDER_TOKEN not in str(err.value)
        assert err.value.status is None

    def test_error_status_hides_the_body(self):
        api, _ = make_api(FakeResponse(500, text="secret body"))
        with pytest.raises(OnecloudApiError) as err:
            api.list_projects()
        assert err.value.status == 500
        assert "secret body" not in str(err.value)

    def test_invalid_json(self):
        api, _ = make_api(FakeResponse(200, ValueError))
        with pytest.raises(OnecloudApiError, match="invalid response"):
            api.list_projects()


class TestEndpoints:
    def test_list_images_params(self):
        api, session = make_api(FakeResponse(200, {"data": [{"imageid": 1}]}))
        assert api.list_images("POK", "x86_64", "RedHat") == [{"imageid": 1}]
        params = session.requests[0][2]["params"]
        assert params == {"site": "POK", "arch": "x86_64", "os": "RedHat"}

    def test_list_images_without_filters(self):
        api, session = make_api(FakeResponse(200, []))
        api.list_images()
        assert session.requests[0][2]["params"] is None

    def test_list_networks_returns_raw(self):
        api, _ = make_api(FakeResponse(200, {"data": []}))
        assert api.list_networks("POK") == {"data": []}

    @pytest.mark.parametrize(
        "payload", [{"clusterid": 7}, {"data": {"clusterID": "7"}}]
    )
    def test_create_cluster(self, payload):
        api, session = make_api(FakeResponse(201, payload))
        assert api.create_cluster({"name": "c"}) == 7
        method, url, kwargs = session.requests[0]
        assert (method, url) == ("POST", BASE_URL + "/clusters")
        assert kwargs["json"] == {"name": "c"}

    @pytest.mark.parametrize("payload", [{}, {"clusterid": "x"}, [1]])
    def test_create_cluster_without_id(self, payload):
        api, _ = make_api(FakeResponse(200, payload))
        with pytest.raises(OnecloudApiError, match="no cluster id"):
            api.create_cluster({})

    def test_create_cluster_image_rejected(self):
        text = "The Image is not available at the given site"
        api, _ = make_api(FakeResponse(400, text=text))
        with pytest.raises(OnecloudApiError) as err:
            api.create_cluster({})
        assert err.value.image_rejected is True
        assert text not in str(err.value)

    def test_create_cluster_other_400_is_not_an_image_error(self):
        api, _ = make_api(FakeResponse(400, text="bad vlan"))
        with pytest.raises(OnecloudApiError) as err:
            api.create_cluster({})
        assert err.value.image_rejected is False

    def test_list_cluster_vms(self):
        api, session = make_api(
            FakeResponse(200, {"data": {"virtualMachines": [{"vmid": 1}]}})
        )
        assert api.list_cluster_vms(7) == [{"vmid": 1}]
        assert session.requests[0][2]["params"] == {"clusterid": 7}

    @pytest.mark.parametrize(
        "payload", [{"vmid": 1}, {"data": {"vmid": 1}}, {"data": [{"vmid": 1}]}]
    )
    def test_get_vm(self, payload):
        api, session = make_api(FakeResponse(200, payload))
        assert api.get_vm(1) == {"vmid": 1}
        assert session.requests[0][1] == BASE_URL + "/vm/1"

    def test_get_vm_invalid(self):
        api, _ = make_api(FakeResponse(200, [1]))
        with pytest.raises(OnecloudApiError):
            api.get_vm(1)

    def test_list_clusters(self):
        api, session = make_api(
            FakeResponse(200, {"data": [{"clusterid": 7, "cluster_name": "c"}]})
        )
        assert api.list_clusters() == [{"clusterid": 7, "cluster_name": "c"}]
        assert session.requests[0][:2] == ("GET", BASE_URL + "/clusters")

    def test_delete_cluster(self):
        api, session = make_api(FakeResponse(204))
        assert api.delete_cluster(7) is True
        assert session.requests[0][:2] == ("DELETE", BASE_URL + "/clusters/7")

    def test_delete_missing_cluster(self):
        api, _ = make_api(FakeResponse(404))
        assert api.delete_cluster(7) is False

    def test_delete_cluster_failure(self):
        api, _ = make_api(FakeResponse(500))
        with pytest.raises(OnecloudApiError):
            api.delete_cluster(7)

    def test_delete_vm(self):
        api, session = make_api(FakeResponse(204))
        assert api.delete_vm(3) is True
        assert session.requests[0][:2] == ("DELETE", BASE_URL + "/vm/3")

    def test_delete_missing_vm(self):
        api, _ = make_api(FakeResponse(404))
        assert api.delete_vm(3) is False

    def test_delete_failure(self):
        api, _ = make_api(FakeResponse(500))
        with pytest.raises(OnecloudApiError):
            api.delete_vm(3)


class TestWaiter:
    def test_returns_when_condition_holds(self):
        waiter = make_waiter()
        assert waiter.wait(lambda attempt: attempt == 3, 1000) is True

    def test_times_out(self):
        waiter = make_waiter(interval=10)
        calls = []
        assert waiter.wait(lambda attempt: calls.append(attempt) and False, 25) is False
        assert calls == [1, 2, 3, 4]

    def test_checks_at_least_once(self):
        calls = []
        make_waiter().wait(lambda attempt: calls.append(attempt) and False, 0)
        assert calls == [1]
