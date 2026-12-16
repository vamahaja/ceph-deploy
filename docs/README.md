# Documentation

Guides for provisioning Ceph test clusters with `run.py`, one directory per
cloud. The guides explain how to create the inputs of a run; the
configurations themselves are in [`conf/`](../conf/).

## Layout

| Directory | Contents |
| --- | --- |
| [`ibmc/`](ibmc/README.md) | IBM Cloud VPC: credentials, VPC platform files, placement and DNS. |
| [`ocpvirt/`](ocpvirt/README.md) | OCP Virtualization: credentials, namespace configs, sizing and quota checks. |

## Related configurations

| Directory | Contents |
| --- | --- |
| [`conf/clusters/`](../conf/clusters/README.md) | Cluster definitions, passed with `--cluster-conf`. |
| [`conf/vm/`](../conf/vm/README.md) | VM configurations, passed with `--vm-conf`. |
| [`conf/clouds/`](../conf/clouds/README.md) | Cloud settings, e.g. the OCP Virt namespace configs. |

## Adding a guide

- Create a directory named after the cloud (as used by `--cloud`) with a
  `README.md`, and add a row to the layout table.
- Keep credential examples next to the guide, named `cred-example.yaml`, with
  placeholders only; never commit secrets, keys or real hostnames.
  `tests/test_conf_examples.py` validates the examples and scans every YAML
  file below this directory for secrets and real hosts.
