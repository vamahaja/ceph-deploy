"""Read-only access to the qe-ceph-manifest repository."""

from typing import Any, Optional

from ceph_deploy.core.exceptions import ValidationError
from ceph_deploy.manifest.client import fetch_manifest, parse_records
from ceph_deploy.manifest.config import ManifestConfig, load_config
from ceph_deploy.manifest.filters import filter_records
from ceph_deploy.manifest.models import FLAVORS, NAME_RE, BuildList, BuildRecord

__all__ = [
    "BuildList",
    "BuildRecord",
    "ManifestConfig",
    "list_builds",
    "load_config",
]


def _check_name(value: Optional[str], option: str) -> None:
    if value is not None and not NAME_RE.match(value):
        raise ValidationError(
            f"{option} may only contain letters, digits, '.', '_' and '-' "
            "(at most 64 characters, starting with a letter or digit)."
        )


def list_builds(
    config: ManifestConfig,
    flavor: str,
    release: Optional[str] = None,
    build: Optional[str] = None,
    os_name: Optional[str] = None,
    datacenter: Optional[str] = None,
    session: Optional[Any] = None,
) -> BuildList:
    """List the builds of a flavor that match the filters.

    Without ``release`` the releases of the flavor known to ``config`` are read
    and the ones without a manifest file are reported in
    ``BuildList.missing_releases``. ``build`` accepts ``latest`` and ``sanity``.

    Raises:
        ValidationError: On an unknown flavor or a malformed filter value.
        ManifestError: If a manifest file cannot be downloaded or parsed.
    """
    if flavor not in FLAVORS:
        raise ValidationError(f"Unsupported flavor. Supported: {', '.join(FLAVORS)}.")
    _check_name(release, "--release")
    _check_name(build, "--build")
    _check_name(os_name, "--os")
    _check_name(datacenter, "--datacenter")

    releases = (release,) if release else config.releases_for(flavor)
    records = []
    missing = []
    for name in releases:
        data = fetch_manifest(config, flavor, name, session)
        if data is None:
            missing.append(name)
            continue
        records.extend(parse_records(flavor, name, data))
    return BuildList(
        records=filter_records(records, build, os_name, datacenter),
        missing_releases=missing,
    )
