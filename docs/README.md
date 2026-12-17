# Documentation

Guides for provisioning Ceph test clusters with `ceph-deploy provision up`, one directory per
provider. The guides explain how to create the inputs of a run; the
configurations themselves are in [`topologies/`](../topologies/) and [`conf/`](../conf/).

## Layout

| Directory | Contents |
| --- | --- |
| [`ibmc/`](ibmc/README.md) | IBM Cloud VPC: credentials, VPC platform files, placement and DNS. |
| [`ocpvirt/`](ocpvirt/README.md) | OCP Virtualization: credentials, namespace configs, sizing and quota checks. |

## Related configurations

| Directory | Contents |
| --- | --- |
| [`topologies/`](../topologies/README.md) | Cluster topology definitions, passed with `--topology`. |
| [`conf/os/`](../conf/os/README.md) | OS configurations, passed with `--os-conf`. |
| [`conf/providers/`](../conf/providers/README.md) | Provider settings, e.g. the OCP Virt namespace configs. |

## Adding a guide

- Create a directory named after the provider (as used by `--provider`) with a
  `README.md`, and add a row to the layout table.
- Keep credential examples next to the guide, named `cred-example.yaml`, with
  placeholders only; never commit secrets, keys or real hostnames.
  `tests/unit/test_conf_examples.py` validates the examples and scans every YAML
  file below this directory for secrets and real hosts.
