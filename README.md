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

`run.py` currently only sets up the run directory and the log file;
provisioning will be added in later changes.

```
uv run python run.py [--log-level LEVEL] [--log-dir DIR] [--disable-console-log]
```

See `uv run python run.py --help` for all options.

| Code | Meaning |
| --- | --- |
| 0 | Success. |
| 1 | The run failed. |
| 2 | Usage or validation error. |

Each run has a run directory (`<tmp>/ceph-deploy-run-<run id>` or `--log-dir`,
mode 0700) holding the log file (mode 0600). Secrets are masked in the log.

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
```

Fix findings automatically with `uv run ruff check --fix` and
`uv run ruff format .`. The tests need no network, cloud account or SSH server.

## Security

Do not commit credentials, keys, or `.env` files. Provide secrets through
environment variables or a secrets manager.
