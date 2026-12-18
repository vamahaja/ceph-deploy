"""Exception hierarchy used across ceph_deploy.

All errors raised on purpose by this package derive from
:class:`CephDeployError`, so callers can catch a single type. Messages are
shown to the user and must never contain secrets (keys, tokens, passwords).
"""


class CephDeployError(Exception):
    """Base class for all errors raised by ceph_deploy."""


class ValidationError(CephDeployError):
    """Invalid user input, configuration file or credentials."""


class LoggerInitializationError(CephDeployError):
    """The run directory or the log handlers could not be set up."""


class ProviderError(CephDeployError):
    """A cloud provider failed to perform a request."""


class UnsupportedCloudError(ProviderError):
    """The requested cloud type has no registered provider."""


class NodeError(CephDeployError):
    """A node could not be created, reached or inspected."""


class SSHError(NodeError):
    """An SSH connection or remote command failed."""


class ManifestError(CephDeployError):
    """A manifest file could not be downloaded or is not usable."""
