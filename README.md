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

`run.py` provisions the systems of the clusters in a cluster configuration on
OCP Virt (`--cloud ocpvirt`) or IBM Cloud VPC (`--cloud ibmc`). For each
cluster it creates the systems and prints a summary with the IP addresses.
SSH access, bootstrap, `--store-file` and OneCloud are added in later changes.

```
uv run python run.py \
    --cluster-conf <cluster-conf.yaml> \
    --vm-conf <vm-conf.yaml> \
    --cloud <ocpvirt|ibmc> \
    --instances-name <name> \
    --cloud-cred <cloud-cred.yaml> \
    -c <ocpvirt_namespace=namespace|ibmc_vpc=vpc-name>
```

See `uv run python run.py --help` for all options.

- `--cloud-cred`: credentials file, see
  [`docs/ocpvirt/cred-example.yaml`](docs/ocpvirt/cred-example.yaml) or
  [`docs/ibmc/cred-example.yaml`](docs/ibmc/cred-example.yaml).
- `-c ocpvirt_namespace=<namespace>` selects `conf/clouds/ocpvirt/<namespace>.yaml`,
  see [`conf/clouds/`](conf/clouds/README.md) for the available namespaces.
- `-c ibmc_vpc=<name>` optionally selects `conf/clouds/ibmc/<name>.yaml`, see
  [`docs/ibmc/`](docs/ibmc/README.md).
- `--instances-name` is the prefix of the instance names; `.` is replaced by
  `-`.

Systems that were created are NOT deleted when a run fails or is interrupted;
the summary and the log file list them so they can be removed manually.

| Code | Meaning |
| --- | --- |
| 0 | All systems were created. |
| 1 | The run failed. |
| 2 | Usage or validation error. |
| 130 | Interrupted (Ctrl-C). |

Each run has a run directory (`<tmp>/ceph-deploy-run-<run id>` or `--log-dir`,
mode 0700) holding the log file (mode 0600). Secrets are masked in the log.
Use `--log-level` and `--disable-console-log` to control the logging.

## Documentation

- [`docs/`](docs/README.md): guides per cloud, e.g.
  [`docs/ocpvirt/`](docs/ocpvirt/README.md) (credentials, namespace configs,
  sizing, quota checks) and [`docs/ibmc/`](docs/ibmc/README.md) (credentials,
  VPC platform files, placement, DNS).
- [`conf/clusters/`](conf/clusters/README.md): cluster definitions
  (`--cluster-conf`).
- [`conf/vm/`](conf/vm/README.md): VM configurations (`--vm-conf`).
- [`conf/clouds/`](conf/clouds/README.md): cloud settings, e.g. the OCP Virt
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
uv run python run.py --help
uv lock --check
```

Fix findings automatically with `uv run ruff check --fix` and
`uv run ruff format .`. The tests need no network or cloud account.

## Security

Do not commit credentials, keys, or `.env` files. Provide secrets through
environment variables or a secrets manager.
