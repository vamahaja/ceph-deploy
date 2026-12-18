# ceph-deploy

Ceph cluster deployment scripts used for testing with
[red-hat-storage/cephci](https://github.com/red-hat-storage/cephci/).

## Purpose

This repository contains scripts to deploy Ceph clusters that serve as test
environments for the CephCI test framework.

## Install

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required.

```
uv sync
```

## Usage

`ceph-deploy provision up` provisions the systems of the clusters in a cluster
topology on OCP Virt (`--provider ocpvirt`), IBM Cloud VPC (`--provider ibmc`)
or OneCloud (`--provider onecloud`). For each cluster it creates the systems,
connects to them over SSH, reads the data disks of the nodes and prints a
summary with the IP addresses. The systems are written to
`--output-cluster-conf` as a cluster-conf YAML that lists the provisioned
systems.

```
uv run ceph-deploy provision up \
    --topology <topology.yaml> \
    --os-conf <os-conf.yaml> \
    --output-cluster-conf <cluster-conf.yaml> \
    --provider <ocpvirt|ibmc|onecloud> \
    --env <name> \
    --credentials <credentials.yaml> \
    -c <ocpvirt_namespace=namespace|ibmc_vpc=vpc-name|onecloud_site=site> \
    --ssh-private-key <path-to-private-key>
```

See `uv run ceph-deploy provision up --help` for all options.

- `--credentials`: credentials file, see
  [`docs/ocpvirt/cred-example.yaml`](docs/ocpvirt/cred-example.yaml),
  [`docs/ibmc/cred-example.yaml`](docs/ibmc/cred-example.yaml) or
  [`docs/onecloud/cred-example.yaml`](docs/onecloud/cred-example.yaml).
- `--output-cluster-conf`: file to which the generated cluster-conf YAML is written
  (mode 0600; the directory is created). It lists, per cluster, the networks,
  and per node the id, hostname, IP address, roles, the path of the private
  key and the data disks (`volumes`). It is written only when the whole run
  succeeded and never replaces an input file. See
  [`docs/cluster-conf/`](docs/cluster-conf/README.md) for the format, a sample
  and the commands.
- `-c use_ipv6=true` records and connects to the IPv6 address of the nodes
  where the provider reports one (`up` and `status`).
- `--image`: image of the instances; overrides the image of the OS
  configuration (image name for `ibmc` and `ocpvirt`, positive numeric image
  id for `onecloud`).
- `-c ocpvirt_namespace=<namespace>` selects `conf/providers/ocpvirt/<namespace>.yaml`,
  see [`conf/providers/`](conf/providers/README.md) for the available namespaces.
- `-c ibmc_vpc=<name>` optionally selects `conf/providers/ibmc/<name>.yaml`, see
  [`docs/ibmc/`](docs/ibmc/README.md).
- `-c onecloud_*=<value>` optionally overrides the site, project, group, VLAN,
  image or resource profile of the OS configuration, see
  [`docs/onecloud/`](docs/onecloud/README.md).
- `--env` is the prefix of the instance names; `.` is replaced by
  `-`.
- `--ssh-private-key`: key used to access the systems as `cephuser` (and
  `root`). Its public key (`<private key>.pub`, or `--ssh-pub-key`) is
  authorized for both users through the cloud-init user data. Without it the
  `private_key_path` of the credentials file is used.
- `--strict-host-key-checking`: only accept hosts from `known_hosts`. By
  default the host keys of newly created systems are accepted.
- Concurrent SSH work is limited by `CEPH_DEPLOY_CONNECT_CONCURRENCY`
  (default 32).

After the systems are created the tool waits 15 seconds, then connects as
`cephuser` and `root` (with retries and exponential backoff) and adopts the
hostname each system reports. The data disks are read before anything is
deployed on the nodes, as OSDs claim the disks later. OneCloud nodes are
logged in once with the bootstrap key through the system `ssh` client, which
authorizes the regular key (see [`docs/onecloud/`](docs/onecloud/README.md)).

Systems that were created are NOT deleted when a run fails or is interrupted;
the summary and the log file list them so they can be removed manually or via `ceph-deploy provision destroy`.

`ceph-deploy provision destroy` tears down and deletes the cloud resources (VirtualMachines, DataVolumes, secrets on OCP Virt; instances, DNS records on IBM Cloud; clusters and VMs on OneCloud) created for a given topology and environment prefix:

```
uv run ceph-deploy provision destroy \
    --topology <topology.yaml> \
    --provider <ocpvirt|ibmc|onecloud> \
    --env <name> \
    --credentials <credentials.yaml> \
    -c <ocpvirt_namespace=namespace|ibmc_vpc=vpc-name|onecloud_site=site> \
    [--dry-run]
```

Use `--dry-run` to discover and preview matching resources without deleting them.

| Code | Meaning |
| --- | --- |
| 0 | All systems were created, are reachable over SSH and the cluster-conf was written. |
| 1 | The run failed. |
| 2 | Usage or validation error. |
| 130 | Interrupted (Ctrl-C). |

Each run has a run directory (`<tmp>/ceph-deploy-run-<run id>` or `--log-dir`,
mode 0700) holding the log file (mode 0600). Secrets are masked in the log.
Use `--log-level` and `--disable-console-log` to control the logging.

### Manifest

`ceph-deploy manifest list` reads the build details (Ceph version, RPM
repositories and container images) that CephCI uses from the
[qe-ceph-manifest](https://github.com/ibmstorage/qe-ceph-manifest) repository
and prints them as JSON (default) or YAML. It only reads.

```
uv run ceph-deploy manifest list --flavor community
uv run ceph-deploy manifest list --flavor community --release squid
uv run ceph-deploy manifest list --flavor community --release squid --build latest
```

- `--flavor <community|redhat|ibm>` is required. `--release`, `--build` (`latest`
  means `nightly`, `sanity` means `stable`), `--os` (for example `rhel-9`) and
  `--datacenter` narrow the result.
- `--output <json|yaml>` selects the format; `--summary` leaves out the
  repositories and images.
- `--config <file>` (or `~/.ceph-deploy.yaml`) changes the manifest repository
  and its authentication; the token is read from the environment variable named
  by `manifest.token_env`. See [`docs/manifest/`](docs/manifest/README.md) and
  [`config-example.yaml`](docs/manifest/config-example.yaml).

Exit codes: 0 success (also when nothing matches, the output is `[]`), 1
download or manifest failure, 2 usage or validation error.

## Documentation

- [`docs/`](docs/README.md): guides per provider, e.g.
  [`docs/ocpvirt/`](docs/ocpvirt/README.md) (credentials, namespace configs,
  sizing, quota checks), [`docs/ibmc/`](docs/ibmc/README.md) (credentials,
  VPC platform files, placement, DNS),
  [`docs/onecloud/`](docs/onecloud/README.md) (credentials, site resources,
  OS configurations) and
  [`docs/manifest/`](docs/manifest/README.md) (manifest format, filters and
  configuration).
- [`topologies/`](topologies/README.md): cluster topology definitions
  (`--topology`).
- [`conf/os/`](conf/os/README.md): OS configurations (`--os-conf`).
- [`conf/providers/`](conf/providers/README.md): provider settings, e.g. the OCP Virt
  namespace configs (`-c ocpvirt_namespace=<name>`) and IBM Cloud VPC platform
  files (`-c ibmc_vpc=<name>`).

## Development

Linting and formatting use [Ruff](https://docs.astral.sh/ruff/), configured in
`pyproject.toml`:

```
uv sync
uv run pytest tests
uv run ruff check
uv run ruff format --check --diff .
uv run yamllint -d relaxed --no-warnings .
uv run ceph-deploy provision up --help
uv run ceph-deploy provision destroy --help
uv run ceph-deploy provision status --help
uv run ceph-deploy manifest list --help
uv lock --check
```

Fix findings automatically with `uv run ruff check --fix` and
`uv run ruff format .`. The tests need no network or cloud account.

## Security

Do not commit credentials, keys, or `.env` files. Provide secrets through
environment variables or a secrets manager.
