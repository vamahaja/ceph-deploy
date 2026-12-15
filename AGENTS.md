# AGENTS.md

Guidance for AI coding agents working in this repository.

## Project overview

This repository contains Ceph cluster deployment scripts used for testing with
[red-hat-storage/cephci](https://github.com/red-hat-storage/cephci/). See
[`README.md`](README.md) for details.

## Guidelines

- Keep changes minimal and focused on the requested task.
- Follow the existing style and conventions of the files you edit.
- Do not commit secrets, credentials, keys, or `.env` files. Use environment
  variables or a secrets manager.
- Use TLS 1.2+ for network communication and never disable certificate
  validation.
- Use the latest stable, actively maintained versions of packages and container
  images (prefer Red Hat registry images, run as non-root).
- Validate inputs and avoid logging sensitive data.
- Update `README.md` when adding or changing scripts or their usage.

## Commits

- Keep the commit subject under 79 characters.
- Keep the description short, with each line under 79 characters.
- Sign off every commit (`git commit -s`) so it carries a `Signed-off-by`
  line.

## Validation

Run the relevant checks (lint, tests, script dry-runs) for any scripts you
change before considering work complete. Add the specific commands here as
tooling is introduced.
