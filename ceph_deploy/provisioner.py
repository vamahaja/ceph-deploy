"""Provisioner: create the systems of the clusters of a run.

Flow of :meth:`Provisioner.run`::

    provider -> validate credentials -> create nodes (per cluster) -> summary

Systems that were created are never deleted, also not when a later step
fails: they are kept for debugging and listed in the failure message.
"""

import logging
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from ceph_deploy.config import RunInputs
from ceph_deploy.exceptions import CephDeployError, ValidationError
from ceph_deploy.logger import LOG_FILE_NAME, generate_run_id, redact
from ceph_deploy.providers.base import CloudProvider
from ceph_deploy.providers.factory import get_provider

EXIT_OK = 0
EXIT_FAILURE = 1


class Provisioner:
    """Orchestrates one provisioning run."""

    def __init__(
        self,
        inputs: RunInputs,
        prepared: Any,
        run_dir: Path,
        logger: logging.Logger,
        run_id: Optional[str] = None,
    ) -> None:
        """Create the provisioner.

        Args:
            inputs: Validated command line inputs.
            prepared: :class:`ceph_deploy.cli.PreparedRun` (validated conf,
                VM configuration and cloud credentials).
            run_dir: Run directory (log file).
            logger: Logger of the run; details go here, never secrets.
            run_id: Run identifier used in the names of the systems
                (generated when omitted).
        """
        self.inputs = inputs
        self.prepared = prepared
        self.run_dir = Path(run_dir)
        self.logger = logger
        self.run_id = run_id or generate_run_id()
        self.clusters: Dict[str, Dict[str, Any]] = {}
        self._created: List[str] = []
        self._creating = False  # set once a provider may have created systems

    def run(self) -> int:
        """Provision the systems.

        Returns:
            0 on success, 1 on failure (a message is printed to stderr and
            the systems that exist are kept). ``KeyboardInterrupt`` is
            re-raised after the kept systems were reported.
        """
        try:
            self._provision()
        except KeyboardInterrupt:
            self.logger.error("Run interrupted")
            self._print_kept("Provisioning interrupted.")
            raise
        except Exception as exc:
            self._report_failure(exc)
            return EXIT_FAILURE
        self._print_summary()
        return EXIT_OK

    def _provision(self) -> None:
        entries = self._cluster_entries()

        provider = get_provider(
            self.inputs.cloud, self.prepared.cloud_cred, self.inputs.custom_config
        )
        provider.validate_credentials()

        self._creating = True
        for ceph_cluster in entries:
            name = ceph_cluster.get("name", "ceph")
            self.clusters[name] = self._create_cluster(provider, ceph_cluster)
        self.logger.info("Done creating instances")

    def _cluster_entries(self) -> List[Dict[str, Any]]:
        """Return the ``ceph-cluster`` mappings; names must be unique."""
        entries = []
        names = set()
        for item in self.prepared.conf.get("globals") or []:
            ceph_cluster = item["ceph-cluster"]
            name = ceph_cluster.get("name", "ceph")
            if name in names:
                raise ValidationError(f"The cluster name {name!r} is used twice.")
            names.add(name)
            entries.append(ceph_cluster)
        return entries

    def _create_cluster(
        self, provider: CloudProvider, ceph_cluster: Dict[str, Any]
    ) -> Dict[str, Any]:
        name = ceph_cluster.get("name", "ceph")
        self.logger.info("Creating the systems of cluster %s", name)
        vms = provider.create_nodes(
            ceph_cluster,
            self.prepared.vm_conf,
            self.run_id,
            self.inputs.instances_name,
            self.inputs.custom_config,
        )
        for vm in vms.values():
            self._created.append(
                f"{name}: {getattr(vm, 'id', '?')} "
                f"{getattr(vm, 'hostname', '?')} {getattr(vm, 'ip_address', '?')}"
            )
        return vms

    def _print_kept(self, headline: str) -> None:
        """Tell the user which systems were kept (stderr)."""
        lines = [headline]
        if self._created:
            lines.append(
                "Systems that were already created were NOT deleted; they are "
                "kept for debugging and must be removed manually "
                f"(run id {self.run_id}, instances name "
                f"{self.inputs.instances_name})."
            )
            lines.append("Created systems:")
            lines.extend(f"  {entry}" for entry in self._created)
        elif self._creating:
            lines.append(
                "No systems were reported by the provider. Check the cloud for "
                "leftovers (nothing is deleted by this tool; "
                f"run id {self.run_id}, instances name "
                f"{self.inputs.instances_name})."
            )
        else:
            lines.append("No systems were created.")
        lines.append(f"Details: {self.run_dir / LOG_FILE_NAME}")
        print("\n".join(lines), file=sys.stderr)

    def _report_failure(self, exc: Exception) -> None:
        """Log the details and print a generic message."""
        if isinstance(exc, CephDeployError):
            reason = redact(str(exc))
        else:
            reason = f"unexpected error ({type(exc).__name__})"
        self.logger.error("Run failed: %s", reason)
        self.logger.debug("Failure details", exc_info=True)
        self._print_kept(f"Provisioning failed: {reason}")

    def _print_summary(self) -> None:
        """Print the provisioned systems; no key or credential is shown."""
        print("\nProvisioned systems:")
        for name, vms in self.clusters.items():
            print(f"  Cluster: {name}")
            for key, vm in vms.items():
                roles = ",".join(vm.role.to_list(exclude_pool=True))
                print(
                    f"    {key:<8s} {vm.hostname:<40s} "
                    f"{str(vm.ip_address):<40s} {roles}"
                )
        print(f"\nRun directory : {self.run_dir}")
