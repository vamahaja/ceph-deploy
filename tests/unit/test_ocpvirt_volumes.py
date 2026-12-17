"""Tests for ceph_deploy.providers.ocpvirt.volumes."""

import logging

import pytest

from ceph_deploy.core.exceptions import NodeError
from ceph_deploy.providers.ocpvirt.volumes import (
    PRECREATED_LABEL,
    DataVolumeManager,
)
from tests.unit.ocpvirt_fakes import FakeKubeApi, api_error, make_config, make_poller

NS = "test-ns"


def manager(api=None, **config):
    api = api or FakeKubeApi()
    return api, DataVolumeManager(api, make_config(**config), poller=make_poller())


def put_volume(api, name, labels=None, phase="Succeeded"):
    api.objects[("datavolumes", NS, name)] = {
        "metadata": {"name": name, "labels": labels or {}},
        "status": {"phase": phase},
    }


class TestEnsureBlank:
    def test_creates_labelled_blank_volume(self):
        api, vols = manager()
        vols.ensure_blank("vol-a", 25)
        body = api.objects[("datavolumes", NS, "vol-a")]
        assert body["metadata"]["labels"][PRECREATED_LABEL] == "true"
        assert body["spec"]["source"] == {"blank": {}}
        assert body["spec"]["storage"]["resources"]["requests"]["storage"] == "25Gi"
        assert api.count("create", "datavolumes") == 1

    def test_reuses_own_volume(self):
        api, vols = manager()
        put_volume(api, "vol-a", {PRECREATED_LABEL: "true"})
        vols.ensure_blank("vol-a", 25)
        assert api.count("create", "datavolumes") == 0

    def test_refuses_foreign_volume(self):
        api, vols = manager()
        put_volume(api, "vol-a", {"app": "someone-else"})
        with pytest.raises(NodeError, match="not created by this tool"):
            vols.ensure_blank("vol-a", 25)
        assert ("datavolumes", NS, "vol-a") in api.objects

    def test_create_api_error_is_generic(self):
        api, vols = manager()
        api.dv_create_failures["vol-a"] = api_error(500, "secret detail")
        with pytest.raises(NodeError) as info:
            vols.ensure_blank("vol-a", 25)
        assert "secret detail" not in str(info.value)

    def test_failed_phase(self):
        api, vols = manager()
        api.dv_phase = "Failed"
        with pytest.raises(NodeError, match="failed with phase Failed"):
            vols.ensure_blank("vol-a", 25)

    def test_timeout(self):
        api, vols = manager()
        api.dv_phase = "Pending"
        with pytest.raises(NodeError, match="not ready within"):
            vols.wait_succeeded("vol-a", timeout=30)

    def test_wait_missing_volume_times_out(self):
        _, vols = manager()
        with pytest.raises(NodeError, match="not ready within"):
            vols.wait_succeeded("nope", timeout=20)

    def test_default_size_when_unset(self):
        api, vols = manager()
        vols.ensure_blank("vol-a", None)
        body = api.objects[("datavolumes", NS, "vol-a")]
        assert body["spec"]["storage"]["resources"]["requests"]["storage"].endswith(
            "Gi"
        )


class TestDelete:
    def test_deletes_own_volume(self):
        api, vols = manager()
        put_volume(api, "vol-a", {PRECREATED_LABEL: "true"})
        vols.delete("vol-a")
        assert ("datavolumes", NS, "vol-a") not in api.objects

    def test_skips_foreign_volume(self):
        api, vols = manager()
        put_volume(api, "vol-a", {})
        vols.delete("vol-a")
        assert ("datavolumes", NS, "vol-a") in api.objects
        assert api.count("delete", "datavolumes") == 0

    def test_missing_volume_is_ignored(self):
        api, vols = manager()
        vols.delete("vol-a")
        assert api.count("delete", "datavolumes") == 0

    def test_api_error_is_logged_not_raised(self, caplog):
        api, vols = manager()
        put_volume(api, "vol-a", {PRECREATED_LABEL: "true"})

        def boom(*_args, **_kwargs):
            raise api_error(500)

        api.delete_object = boom
        with caplog.at_level(logging.WARNING):
            vols.delete("vol-a")
        assert "Deleting DataVolume vol-a failed" in caplog.text

    def test_404_on_delete_is_quiet(self, caplog):
        api, vols = manager()
        put_volume(api, "vol-a", {PRECREATED_LABEL: "true"})

        def gone(*_args, **_kwargs):
            raise api_error(404)

        api.delete_object = gone
        with caplog.at_level(logging.WARNING):
            vols.delete("vol-a")
        assert "failed" not in caplog.text

    def test_cleanup_many_and_none(self):
        api, vols = manager()
        for name in ("a", "b"):
            put_volume(api, name, {PRECREATED_LABEL: "true"})
        put_volume(api, "c", {})
        vols.cleanup(["a", "b", "c"])
        vols.cleanup(None)
        assert api.names("datavolumes") == ["c"]
