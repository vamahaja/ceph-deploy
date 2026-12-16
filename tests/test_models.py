"""Tests for ceph_deploy.models."""

import pytest

from ceph_deploy.exceptions import ValidationError
from ceph_deploy.models import RolesContainer


class TestRolesContainer:
    def test_default_is_pool(self):
        assert list(RolesContainer()) == ["pool"]
        assert list(RolesContainer([])) == ["pool"]

    def test_string_role(self):
        assert RolesContainer("mon").to_list() == ["mon"]

    def test_dedupes_and_keeps_order(self):
        roles = RolesContainer(["osd", "mon", "osd", " mgr "])
        assert roles.to_list() == ["osd", "mon", "mgr"]
        roles.extend(["mon", "client"])
        roles.append("osd")
        assert list(roles) == ["osd", "mon", "mgr", "client"]

    @pytest.mark.parametrize("bad", ["", "  ", None, 5])
    def test_rejects_invalid_role(self, bad):
        with pytest.raises(ValidationError):
            RolesContainer(["mon", bad])

    def test_update_role_drops_pool(self):
        roles = RolesContainer()
        roles.update_role(["mon", "osd"])
        assert roles.to_list() == ["mon", "osd"]

    def test_clear_resets_to_pool(self):
        roles = RolesContainer(["mon"])
        roles.clear()
        assert roles.to_list() == ["pool"]

    def test_to_list_excludes_pool(self):
        roles = RolesContainer(["pool", "mon"])
        assert roles.to_list(exclude_pool=True) == ["mon"]
        assert roles.to_list() == ["pool", "mon"]

    def test_to_list_returns_copy(self):
        roles = RolesContainer(["mon"])
        roles.to_list().append("x")
        assert list(roles) == ["mon"]

    def test_remove(self):
        roles = RolesContainer(["mon", "osd"])
        roles.remove("mon")
        assert list(roles) == ["osd"]
        with pytest.raises(ValueError):
            roles.remove("mon")

    def test_sequence_protocol(self):
        roles = RolesContainer(["mon", "osd"])
        assert len(roles) == 2
        assert roles[0] == "mon"
        assert "osd" in roles and "rgw" not in roles

    def test_equality(self):
        roles = RolesContainer(["mon", "osd"])
        assert roles == "mon"
        assert not roles == "rgw"
        assert roles != "rgw"
        assert roles == RolesContainer(["osd", "mon"])
        assert roles == ["osd", "mon"]
        assert roles != ["osd"]
        assert roles != 5

    def test_repr(self):
        assert repr(RolesContainer("mon")) == "RolesContainer(['mon'])"
