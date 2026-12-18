# AGENTS.md

Guidance for AI coding agents working in this repository.

## Project overview

This repository contains Ceph cluster deployment scripts used for testing with
[red-hat-storage/cephci](https://github.com/red-hat-storage/cephci/). See
[`README.md`](README.md) for details.

## Project structure

The `ceph-deploy` command (`[project.scripts]` in `pyproject.toml`) is the
entry point (`ceph_deploy/cli/__init__.py` dispatches `ceph-deploy <tool> <command>`);
the code is in `ceph_deploy/`: `cli/` (the tools;
`cli/provision/` provisions clusters, `cli/manifest/` lists builds), `core/`
(exceptions, logger, SSH, models, configuration), `providers/`
(`providers/<provider>/` and the provisioner), `manifest/` (read-only access
to the qe-ceph-manifest repository) and, later, `ceph/` (Ceph operations).
Dependencies only point down: `cli` -> `providers` -> `core` and
`cli` -> `manifest` -> `core`. The unit tests are in `tests/unit/`.
Cluster
topologies are in `topologies/`, platform and OS configurations are in `conf/`
(`os/`, `providers/`), and the guides with their placeholder-only credential
and configuration examples are in `docs/<provider>/` and `docs/manifest/`.
When a file under `topologies/`, `conf/` or
`docs/` changes, `tests/unit/test_conf_examples.py` must still pass: it loads each
file through the real validation code.

## Guidelines

- Keep changes minimal and focused on the requested task.
- Follow the existing style and conventions of the files you edit.
- Do not commit secrets, credentials, private keys, or `.env` files. Use
  environment variables or a secrets manager. The only exception is the public
  SSH keys of the CI users in `conf/os/`.
- Use TLS 1.2+ for network communication and never disable certificate
  validation.
- Use the latest stable, actively maintained versions of packages and container
  images (prefer Red Hat registry images, run as non-root).
- Validate inputs and avoid logging sensitive data.
- Update `README.md` (and the guides in `docs/`) when adding or changing
  scripts or their usage.

## Commits

- Keep the commit subject under 79 characters.
- Keep the description short, with each line under 79 characters.
- Sign off every commit (`git commit -s`) so it carries a `Signed-off-by`
  line.

## Validation

Run the relevant checks for any code you change before considering work
complete. Use Python 3.12 and [uv](https://docs.astral.sh/uv/):

```
uv sync
```

Then run, from the repository root:

```
uv run pytest tests
uv run ruff check
uv run ruff format --check --diff .
uv run yamllint -d relaxed --no-warnings .
uv run ceph-deploy --help
uv run ceph-deploy provision up --help
uv run ceph-deploy provision destroy --help
uv run ceph-deploy provision status --help
uv run ceph-deploy manifest list --help
uv lock --check
```

Pin new dependencies to verified latest stable versions in `pyproject.toml`
and refresh the lock with `uv lock`.
