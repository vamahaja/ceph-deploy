"""Tests for ceph_deploy.providers.base."""

import pytest

from ceph_deploy.providers.base import (
    DEFAULT_POST_CREATE_WAIT,
    CloudProvider,
    SSHSettings,
    VMNode,
)


class _ConcreteProvider(CloudProvider):
    """Minimal concrete subclass for instantiation tests."""

    name = "test-cloud"

    def __init__(self, cloud_cred=None, custom_config=None):
        self.cloud_cred = cloud_cred or {}
        self.custom_config = custom_config or {}

    def validate_credentials(self):
        pass  # no-op for tests

    def create_nodes(
        self, cluster_conf, vm_conf, run_id, instances_name, custom_config
    ):
        return {}


class TestVMNode:
    def test_delete_raises_not_implemented(self):
        vm = VMNode()
        with pytest.raises(NotImplementedError):
            vm.delete()

    def test_annotations_exist(self):
        """VMNode must carry annotations for the required attributes."""
        annotations = VMNode.__annotations__
        for attr in ("ip_address", "hostname", "subnet", "role", "no_of_volumes", "id"):
            assert attr in annotations, f"Missing annotation: {attr}"


class TestSSHSettings:
    def test_defaults(self):
        s = SSHSettings(username="cephuser")
        assert s.root_username == "root"
        assert s.private_key_path == ""
        assert s.private_key_password == ""
        assert s.bootstrap_key_path == ""
        assert s.bootstrap_key_password == ""

    def test_all_fields(self):
        s = SSHSettings(
            username="cephuser",
            root_username="admin",
            private_key_path="/key",
            private_key_password="secret",
            bootstrap_key_path="/boot",
            bootstrap_key_password="boot-secret",
        )
        assert s.username == "cephuser"
        assert s.root_username == "admin"
        assert s.private_key_path == "/key"
        assert s.private_key_password == "secret"
        assert s.bootstrap_key_path == "/boot"
        assert s.bootstrap_key_password == "boot-secret"


class TestCloudProviderABC:
    def test_cannot_instantiate_bare_abc(self):
        """CloudProvider itself cannot be instantiated (abstractmethods)."""
        with pytest.raises(TypeError):
            CloudProvider()  # type: ignore[abstract]

    def test_concrete_subclass_instantiable(self):
        p = _ConcreteProvider()
        assert p is not None

    def test_post_create_wait_default(self):
        p = _ConcreteProvider()
        assert p.post_create_wait_seconds == DEFAULT_POST_CREATE_WAIT

    def test_subclass_missing_name_still_works(self):
        """Subclass can omit name and still be instantiable (not checked here)."""

        class _NoName(CloudProvider):
            def validate_credentials(self):
                pass

            def create_nodes(self, cc, inv, run_id, inst, cc2):
                return {}

        # No name set – that's fine from the ABC's point of view.
        p = _NoName()
        assert not hasattr(p, "name") or p.__class__.name is CloudProvider.__dict__.get(
            "name", None
        )

    def test_subclass_missing_abstract_method_raises(self):
        """Missing an abstract method prevents instantiation."""
        with pytest.raises(TypeError):

            class _Partial(CloudProvider):
                name = "partial"

                def validate_credentials(self):
                    pass

                # create_nodes not implemented

            _Partial()
