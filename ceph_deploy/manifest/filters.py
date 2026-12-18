"""Filter and order build records."""

import re
from dataclasses import replace
from typing import Iterable, List, Optional, Tuple

from ceph_deploy.manifest.models import BuildRecord, build_sort_key, normalize_build

_NUMBER_RE = re.compile(r"^\d+(\.\d+)*$")


def release_sort_key(release: str) -> Tuple[int, Tuple[int, ...], str]:
    """Sort key: numeric releases (``8.1``) first, ascending, then by name."""
    if _NUMBER_RE.match(release):
        return (0, tuple(int(part) for part in release.split(".")), release)
    return (1, (), release)


def narrow(
    record: BuildRecord,
    os_name: Optional[str] = None,
    datacenter: Optional[str] = None,
) -> Optional[BuildRecord]:
    """Return ``record`` reduced to ``os_name`` and ``datacenter``.

    Returns ``None`` if nothing is left: with a datacenter the record needs a
    repository in it; with only an OS it needs a repository or a repo id for it.
    """
    repositories = record.repositories
    repo_ids = record.repo_ids
    if datacenter:
        repositories = {
            dc: repos for dc, repos in repositories.items() if dc == datacenter
        }
    if os_name:
        repositories = {
            dc: {name: url for name, url in repos.items() if name == os_name}
            for dc, repos in repositories.items()
        }
        repositories = {dc: repos for dc, repos in repositories.items() if repos}
        repo_ids = {name: rid for name, rid in repo_ids.items() if name == os_name}

    if datacenter and not repositories:
        return None
    if os_name and not repositories and not repo_ids:
        return None
    return replace(record, repositories=repositories, repo_ids=repo_ids)


def filter_records(
    records: Iterable[BuildRecord],
    build: Optional[str] = None,
    os_name: Optional[str] = None,
    datacenter: Optional[str] = None,
) -> List[BuildRecord]:
    """Return the records of ``build`` that have ``os_name`` and ``datacenter``.

    ``build`` accepts the cephci aliases (``latest``, ``sanity``). The result is
    ordered by release, then by build (nightly, stable, rc, respin, released,
    hotfix, then ``z<N>`` newest first).
    """
    wanted = normalize_build(build) if build else None
    result: List[BuildRecord] = []
    for record in records:
        if wanted and record.build != wanted:
            continue
        narrowed = narrow(record, os_name, datacenter)
        if narrowed is not None:
            result.append(narrowed)
    result.sort(
        key=lambda rec: (
            rec.flavor,
            release_sort_key(rec.release),
            build_sort_key(rec.build),
        )
    )
    return result
