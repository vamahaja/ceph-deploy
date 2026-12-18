# Provision

`cephforge provision up` provisions the systems of the clusters in a cluster
topology on OCP Virt (`--provider ocpvirt`), IBM Cloud VPC (`--provider ibmc`)
or OneCloud (`--provider onecloud`). For each cluster it creates the systems,
connects to them over SSH, reads the data disks of the nodes and prints a
summary with the IP addresses. The systems are written to
`--output-cluster-conf` as a cluster-conf YAML that lists the provisioned
systems.

## Up

```
uv run cephforge provision up \
    --topology <topology.yaml> \
    --os-conf <os-conf.yaml> \
    --output-cluster-conf <cluster-conf.yaml> \
    --provider <ocpvirt|ibmc|onecloud> \
    --env <name> \
    --credentials <credentials.yaml> \
    -c <ocpvirt_namespace=namespace|ibmc_vpc=vpc-name|onecloud_site=site> \
    --ssh-private-key <path-to-private-key>
```

See `uv run cephforge provision up --help` for all options.

- `--credentials`: credentials file, see the examples for
  [OCP Virtualization](../ocpvirt/cred-example.yaml),
  [IBM Cloud VPC](../ibmc/cred-example.yaml) or
  [OneCloud](../onecloud/cred-example.yaml).
- `--output-cluster-conf`: file to which the generated cluster-conf YAML is written
  (mode 0600; the directory is created). It lists, per cluster, the networks,
  and per node the id, hostname, IP address, roles, the path of the private
  key and the data disks (`volumes`). It is written only when the whole run
  succeeded and never replaces an input file. See
  the [cluster conf guide](../cluster-conf/README.md) for the format, a sample
  and the commands.
- `-c use_ipv6=true` records and connects to the IPv6 address of the nodes
  where the provider reports one (`up` and `status`).
- `--image`: image of the instances; overrides the image of the OS
  configuration (image name for `ibmc` and `ocpvirt`, positive numeric image
  id for `onecloud`).
- `-c ocpvirt_namespace=<namespace>` selects the namespace config of that name,
  see the [provider configurations](../../conf/providers/README.md) for the available namespaces.
- `-c ibmc_vpc=<name>` optionally selects the platform file of that name, see
  the [IBM Cloud VPC guide](../ibmc/README.md).
- `-c onecloud_*=<value>` optionally overrides the site, project, group, VLAN,
  image or resource profile of the OS configuration, see
  the [OneCloud guide](../onecloud/README.md).
- `--env` is the prefix of the instance names; `.` is replaced by
  `-`.
- `--ssh-private-key`: key used to access the systems as `cephuser` (and
  `root`). Its public key (`<private key>.pub`, or `--ssh-pub-key`) is
  authorized for both users through the cloud-init user data. Without it the
  `private_key_path` of the credentials file is used.
- `--strict-host-key-checking`: only accept hosts from `known_hosts`. By
  default the host keys of newly created systems are accepted.
- Concurrent SSH work is limited by `CEPHFORGE_CONNECT_CONCURRENCY`
  (default 32).

After the systems are created the tool waits 15 seconds, then connects as
`cephuser` and `root` (with retries and exponential backoff) and adopts the
hostname each system reports. The data disks are read before anything is
deployed on the nodes, as OSDs claim the disks later. OneCloud nodes are
logged in once with the bootstrap key through the system `ssh` client, which
authorizes the regular key (see the [OneCloud guide](../onecloud/README.md)).

Systems that were created are NOT deleted when a run fails or is interrupted;
the summary and the log file list them so they can be removed manually or via
`cephforge provision destroy`.

## Destroy

`cephforge provision destroy` tears down and deletes the cloud resources
(VirtualMachines, DataVolumes, secrets on OCP Virt; instances, DNS records on
IBM Cloud; clusters and VMs on OneCloud) created for a given topology and
environment prefix:

```
uv run cephforge provision destroy \
    --topology <topology.yaml> \
    --provider <ocpvirt|ibmc|onecloud> \
    --env <name> \
    --credentials <credentials.yaml> \
    -c <ocpvirt_namespace=namespace|ibmc_vpc=vpc-name|onecloud_site=site> \
    [--dry-run]
```

Use `--dry-run` to discover and preview matching resources without deleting them.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | All systems were created, are reachable over SSH and the cluster-conf was written. |
| 1 | The run failed. |
| 2 | Usage or validation error. |
| 130 | Interrupted (Ctrl-C). |

## Logging

Each run has a run directory (`<tmp>/cephforge-run-<run id>` or `--log-dir`,
mode 0700) holding the log file (mode 0600). Secrets are masked in the log.
Use `--log-level` and `--disable-console-log` to control the logging.
