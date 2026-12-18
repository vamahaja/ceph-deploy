"""Constants and models of the qe-ceph-manifest repository.

The repository holds one YAML file per release: ``ceph/<release>.yaml``,
``redhat/<release>.yaml`` and ``ibm/<release>.yaml``. Each file maps a build
section (``nightly``, ``stable``, ``rc``, ``respin``, ``released``, ``z<N>``,
``hotfix``) to ``version``, ``repositories``, ``images`` and, for some builds,
``repo_ids``. See ``docs/manifest/README.md``.
"""

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

FLAVORS = ("community", "redhat", "ibm")

# The directory of each flavor in the manifest repository.
FLAVOR_DIRS = {"community": "ceph", "redhat": "redhat", "ibm": "ibm"}

# The releases (file names without ``.yaml``) tried when no release is given.
# Overridable per flavor with ``manifest.releases`` in the config file.
KNOWN_RELEASES: Dict[str, Tuple[str, ...]] = {
    "community": ("main", "squid", "tentacle", "umbrella"),
    "redhat": ("5.3", "6.1", "7.0", "7.1", "8.0", "8.1", "9.0", "9.1", "9.2", "10.0"),
    "ibm": ("5.3", "6.1", "7.0", "7.1", "8.0", "8.1", "9.0", "9.1", "9.2", "10.0"),
}

# Names accepted for ``--build`` that cephci maps to another section.
BUILD_ALIASES = {"latest": "nightly", "sanity": "stable"}

# Listing order of the build sections; ``z<N>`` follows, newest first.
BUILD_ORDER = ("nightly", "stable", "rc", "respin", "released", "hotfix")

# Release, build, OS and datacenter values: a file name or a mapping key.
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_ZSTREAM_RE = re.compile(r"^z(\d+)$")


def normalize_build(build: str) -> str:
    """Return the manifest section name of ``build`` (resolves the aliases)."""
    return BUILD_ALIASES.get(build, build)


def build_sort_key(build: str) -> Tuple[int, int, str]:
    """Sort key: ``BUILD_ORDER``, then ``z<N>`` newest first, then the rest."""
    if build in BUILD_ORDER:
        return (BUILD_ORDER.index(build), 0, build)
    match = _ZSTREAM_RE.match(build)
    if match:
        return (len(BUILD_ORDER), -int(match.group(1)), build)
    return (len(BUILD_ORDER) + 1, 0, build)


@dataclass(frozen=True)
class BuildRecord:
    """One build section of one manifest file.

    Attributes:
        flavor: ``community``, ``redhat`` or ``ibm``.
        release: The manifest file name without ``.yaml``, e.g. ``squid``.
        build: The section name, e.g. ``nightly`` or ``z3``.
        ceph_version: The ``version`` key of the section (the Ceph NVR).
        repositories: ``{datacenter: {os: repository url}}``.
        images: ``{name: container image}``.
        repo_ids: ``{os: repository id}``; only some builds have it.
    """

    flavor: str
    release: str
    build: str
    ceph_version: str
    repositories: Dict[str, Dict[str, str]] = field(default_factory=dict)
    images: Dict[str, str] = field(default_factory=dict)
    repo_ids: Dict[str, str] = field(default_factory=dict)

    @property
    def os_names(self) -> List[str]:
        """The OS values (e.g. ``rhel-9``) the record has a repository for."""
        names = {os_name for repos in self.repositories.values() for os_name in repos}
        names.update(self.repo_ids)
        return sorted(names)

    def to_dict(self, summary: bool = False) -> Dict[str, Any]:
        """Return the record for JSON/YAML output.

        Args:
            summary: Only the summary fields, without repositories, images and
                repo ids.
        """
        data: Dict[str, Any] = {
            "flavor": self.flavor,
            "release": self.release,
            "build": self.build,
            "ceph_version": self.ceph_version,
            "os": self.os_names,
        }
        if not summary:
            data["repositories"] = {
                dc: dict(repos) for dc, repos in self.repositories.items()
            }
            data["images"] = dict(self.images)
            if self.repo_ids:
                data["repo_ids"] = dict(self.repo_ids)
        return data


@dataclass(frozen=True)
class BuildList:
    """The result of a listing.

    Attributes:
        records: The builds that match the filters.
        missing_releases: Releases without a manifest file (HTTP 404).
    """

    records: List[BuildRecord] = field(default_factory=list)
    missing_releases: List[str] = field(default_factory=list)
