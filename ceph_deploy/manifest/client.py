"""Download and parse the manifest files.

Only reads. TLS certificates are always verified, the token is sent only in the
``Authorization`` header and never appears in messages or logs.
"""

from typing import Any, Dict, List, Optional

import requests
import yaml

from ceph_deploy.core.exceptions import ManifestError
from ceph_deploy.core.logger import get_logger
from ceph_deploy.manifest.config import ManifestConfig
from ceph_deploy.manifest.models import FLAVOR_DIRS, BuildRecord

# (connect, read) timeout in seconds.
TIMEOUT = (10, 30)


def manifest_url(config: ManifestConfig, flavor: str, release: str) -> str:
    """Return the URL of the manifest file of ``release``."""
    return f"{config.url}/{config.ref}/{FLAVOR_DIRS[flavor]}/{release}.yaml"


def fetch_manifest(
    config: ManifestConfig,
    flavor: str,
    release: str,
    session: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """Download and parse one manifest file.

    Args:
        config: The manifest repository settings.
        flavor: ``community``, ``redhat`` or ``ibm``.
        release: File name without ``.yaml``.
        session: Object with a ``get`` method like ``requests.Session``.

    Returns:
        The parsed mapping of build sections, or ``None`` if the file does not
        exist (HTTP 404).

    Raises:
        ManifestError: On a network or TLS failure, an HTTP error or content
            that is not a manifest.
    """
    logger = get_logger("manifest")
    url = manifest_url(config, flavor, release)
    headers = {"Accept": "text/plain"}
    if config.token:
        headers["Authorization"] = f"Bearer {config.token}"

    logger.debug("Fetching %s", url)
    try:
        response = (session or requests).get(url, headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        logger.debug("Download failed for %s", url, exc_info=True)
        raise ManifestError(
            f"Unable to download the {flavor} manifest of {release}; see the "
            "log with --log-level debug for details."
        ) from exc

    if response.status_code == 404:
        logger.debug("No manifest file at %s", url)
        return None
    if response.status_code in (401, 403):
        raise ManifestError(
            f"Access to the {flavor} manifest of {release} was denied "
            f"(HTTP {response.status_code}); check manifest.token_env."
        )
    if response.status_code != 200:
        raise ManifestError(
            f"Unable to download the {flavor} manifest of {release} "
            f"(HTTP {response.status_code})."
        )

    try:
        data = yaml.safe_load(response.text)
    except yaml.YAMLError as exc:
        logger.debug("Cannot parse %s", url, exc_info=True)
        raise ManifestError(f"The {flavor} manifest of {release} is not YAML.") from exc
    if not isinstance(data, dict) or not all(
        isinstance(body, dict) for body in data.values()
    ):
        raise ManifestError(
            f"The {flavor} manifest of {release} must map build sections to mappings."
        )
    return data


def _mapping(
    body: Dict[str, Any], key: str, flavor: str, release: str, build: str
) -> Dict[str, Any]:
    if key not in body:
        return {}
    value = body[key]
    if not isinstance(value, dict):
        raise ManifestError(
            f"{key} of {build} in the {flavor} manifest of {release} must be a mapping."
        )
    return value


def parse_records(flavor: str, release: str, data: Dict[str, Any]) -> List[BuildRecord]:
    """Convert the parsed content of a manifest file into build records.

    Raises:
        ManifestError: If ``repositories``, ``images`` or ``repo_ids`` of a
            section are not mappings.
    """
    records: List[BuildRecord] = []
    for build, body in data.items():
        build = str(build)
        repositories = _mapping(body, "repositories", flavor, release, build)
        for repos in repositories.values():
            if not isinstance(repos, dict):
                raise ManifestError(
                    f"repositories of {build} in the {flavor} manifest of "
                    f"{release} must map datacenters to mappings."
                )
        records.append(
            BuildRecord(
                flavor=flavor,
                release=release,
                build=build,
                ceph_version=str(body.get("version", "")),
                repositories={
                    str(dc): {str(os_name): str(url) for os_name, url in repos.items()}
                    for dc, repos in repositories.items()
                },
                images={
                    str(name): str(image)
                    for name, image in _mapping(
                        body, "images", flavor, release, build
                    ).items()
                },
                repo_ids={
                    str(os_name): str(repo_id)
                    for os_name, repo_id in _mapping(
                        body, "repo_ids", flavor, release, build
                    ).items()
                },
            )
        )
    return records
