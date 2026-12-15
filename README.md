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

Scripts and usage instructions will be added as they are developed.

## Development

Linting and formatting use [Ruff](https://docs.astral.sh/ruff/), configured in
`pyproject.toml`:

```
uv sync
uv run ruff check
uv run ruff format --check --diff .
uv run yamllint -d relaxed --no-warnings .
```

Fix findings automatically with `uv run ruff check --fix` and
`uv run ruff format .`.

## Security

Do not commit credentials, keys, or `.env` files. Provide secrets through
environment variables or a secrets manager.
