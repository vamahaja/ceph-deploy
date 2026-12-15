"""YAML loading and cluster-conf validation.

Everything here works on plain data (dicts, paths) and raises
:class:`~ceph_deploy.exceptions.ValidationError` on bad input. Error messages
name the offending option, file or node but never include file contents, so
credentials and keys cannot leak through them. Only ``yaml.safe_load`` is used.
"""

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping

import yaml

from ceph_deploy.exceptions import ValidationError
from ceph_deploy.logger import get_logger

SUPPORTED_CLOUDS = ("ibmc", "onecloud", "ocpvirt")

_NODE_KEY_RE = re.compile(r"^node\d+$")


def expand_path(value: Any) -> Path:
    """Return ``value`` as a Path with a leading ``~`` expanded.

    Unlike ``Path.expanduser`` this never raises for unknown users (``~foo``);
    the path is left unchanged and fails the later existence check.
    """
    return Path(os.path.expanduser(str(value)))


def load_yaml_file(path: Any, label: str = "file") -> Any:
    """Load a YAML file with ``yaml.safe_load``.

    Args:
        path: File to read (``~`` is expanded).
        label: Option name used in error messages, e.g. ``--cluster-conf``.

    Raises:
        ValidationError: If the file cannot be read or parsed. The parser
            message is not included because it may quote file content.
    """
    file_path = expand_path(path)
    try:
        with open(file_path, "r", encoding="utf-8") as stream:
            return yaml.safe_load(stream)
    except OSError as exc:
        get_logger("config").debug("Cannot read %s", file_path, exc_info=True)
        raise ValidationError(f"Unable to read the file provided to {label}.") from exc
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        get_logger("config").debug("Cannot parse %s", file_path, exc_info=True)
        raise ValidationError(
            f"The file provided to {label} is not valid UTF-8 YAML."
        ) from exc


def load_yaml_mapping(path: Any, label: str = "file") -> Dict[str, Any]:
    """Load a YAML file whose top level must be a mapping (empty gives ``{}``)."""
    content = load_yaml_file(path, label)
    if content is None:
        return {}
    if not isinstance(content, dict):
        raise ValidationError(f"The file provided to {label} must contain a mapping.")
    return content


def _node_entries(ceph_cluster: Mapping[str, Any], cluster_idx: int) -> Dict[str, Any]:
    """Return ``{node id: node dict}`` for one ``ceph-cluster`` section."""
    where = f"globals[{cluster_idx}]"
    nodes = ceph_cluster.get("nodes")
    if "nodes" in ceph_cluster and not isinstance(nodes, list):
        raise ValidationError(f"{where}: 'nodes' must be a list.")
    entries: Dict[str, Any] = {}
    seen_duplicates: List[str] = []

    def add(node_id: Any, node: Any, source: str) -> None:
        if not isinstance(node, dict):
            raise ValidationError(f"{where}: {source} must be a mapping.")
        key = str(node_id)
        if key in entries:
            seen_duplicates.append(key)
        entries[key] = node

    if nodes:
        for idx, node in enumerate(nodes):
            node_id = node.get("id") if isinstance(node, dict) else None
            add(node_id or f"node{idx + 1}", node, f"nodes[{idx}]")
    else:
        node_keys = [
            key
            for key in ceph_cluster
            if isinstance(key, str) and _NODE_KEY_RE.match(key)
        ]
        for key in sorted(node_keys):
            node = ceph_cluster[key]
            add(
                (node.get("id") if isinstance(node, dict) else None) or key,
                node,
                key,
            )

    if seen_duplicates:
        raise ValidationError(
            f"{where}: nodes do not have unique ids ({', '.join(seen_duplicates)}). "
            "Set a unique 'id' for each node; ids must not collide with the "
            "generated node1, node2, ... names."
        )
    if not entries:
        raise ValidationError(f"{where}: the ceph-cluster section defines no nodes.")
    return entries


def validate_conf(conf: Any) -> None:
    """Validate the cluster configuration (``--cluster-conf``).

    Rules:
        * ``globals`` is a non-empty list of mappings, each with a
          ``ceph-cluster`` mapping.
        * A cluster defines nodes either as ``nodeN`` keys or as a ``nodes``
          list; every node is a mapping and has a unique id (``id`` if given,
          otherwise ``nodeN`` / ``node<index+1>``).
        * ``role`` of a node, when present, is a string or a list of strings.
        * A multisite configuration (more than one entry in ``globals``) gives
          every cluster a unique, non-empty string ``name``.

    Raises:
        ValidationError: On the first violation found.
    """
    if not isinstance(conf, dict):
        raise ValidationError("The cluster configuration must be a mapping.")
    clusters = conf.get("globals")
    if not isinstance(clusters, list) or not clusters:
        raise ValidationError("The cluster configuration needs a 'globals' list.")

    seen_names: List[str] = []
    for idx, cluster in enumerate(clusters):
        ceph_cluster = (
            cluster.get("ceph-cluster") if isinstance(cluster, dict) else None
        )
        if not isinstance(ceph_cluster, dict):
            raise ValidationError(f"globals[{idx}] needs a 'ceph-cluster' mapping.")
        if len(clusters) > 1:
            name = ceph_cluster.get("name")
            if not isinstance(name, str) or not name:
                raise ValidationError(
                    f"globals[{idx}]: a multisite configuration needs a 'name' "
                    "for every cluster."
                )
            if name in seen_names:
                raise ValidationError(
                    f"globals[{idx}]: cluster name '{name}' is used more than once."
                )
            seen_names.append(name)
        entries = _node_entries(ceph_cluster, idx)
        for node_id, node in entries.items():
            role = node.get("role")
            if role is None:
                continue
            roles = role if isinstance(role, list) else [role]
            if not all(isinstance(item, str) for item in roles):
                raise ValidationError(
                    f"globals[{idx}]: role of node '{node_id}' must be a string "
                    "or a list of strings."
                )
        get_logger("config").info(
            "Cluster %s: %d node(s) validated",
            ceph_cluster.get("name", "ceph"),
            len(entries),
        )
