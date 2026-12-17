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

`ceph-deploy provision up` provisions the systems of the clusters in a cluster topology on
OCP Virt (`--provider ocpvirt`) or IBM Cloud VPC (`--provider ibmc`). For each
cluster it creates the systems, connects to them over SSH and prints a summary
with the IP addresses. Disk capture, `--store-file` and OneCloud are added in
later changes.

```
uv run ceph-deploy provision up \
    --topology <topology.yaml> \
    --os-conf <os-conf.yaml> \
    --provider <ocpvirt|ibmc> \
    --env <name> \
    --credentials <credentials.yaml> \
    -c <ocpvirt_namespace=namespace|ibmc_vpc=vpc-name> \
    --ssh-private-key <path-to-private-key>
```

See `uv run ceph-deploy provision up --help` for all options.

- `--credentials`: credentials file, see
  [`docs/ocpvirt/cred-example.yaml`](docs/ocpvirt/cred-example.yaml) or
  [`docs/ibmc/cred-example.yaml`](docs/ibmc/cred-example.yaml).
- `-c ocpvirt_namespace=<namespace>` selects `conf/providers/ocpvirt/<namespace>.yaml`,
  see [`conf/providers/`](conf/providers/README.md) for the available namespaces.
- `-c ibmc_vpc=<name>` optionally selects `conf/providers/ibmc/<name>.yaml`, see
  [`docs/ibmc/`](docs/ibmc/README.md).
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
hostname each system reports.

Systems that were created are NOT deleted when a run fails or is interrupted;
the summary and the log file list them so they can be removed manually.

| Code | Meaning |
| --- | --- |
| 0 | All systems were created and are reachable over SSH. |
| 1 | The run failed. |
| 2 | Usage or validation error. |
| 130 | Interrupted (Ctrl-C). |

Each run has a run directory (`<tmp>/ceph-deploy-run-<run id>` or `--log-dir`,
mode 0700) holding the log file (mode 0600). Secrets are masked in the log.
Use `--log-level` and `--disable-console-log` to control the logging.

## Documentation

- [`docs/`](docs/README.md): guides per provider, e.g.
  [`docs/ocpvirt/`](docs/ocpvirt/README.md) (credentials, namespace configs,
  sizing, quota checks) and [`docs/ibmc/`](docs/ibmc/README.md) (credentials,
  VPC platform files, placement, DNS).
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
uv lock --check
```

Fix findings automatically with `uv run ruff check --fix` and
`uv run ruff format .`. The tests need no network or cloud account.

## Security

Do not commit credentials, keys, or `.env` files. Provide secrets through
environment variables or a secrets manager.
