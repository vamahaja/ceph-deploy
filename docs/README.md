# Documentation

Guides for provisioning Ceph test clusters with `ceph-deploy provision up`, one directory per
provider, and for reading builds with `ceph-deploy manifest list`. The provider guides
explain how to create the inputs of a run; the
configurations themselves are in [`topologies/`](../topologies/) and [`conf/`](../conf/).

## Layout

| Directory | Contents |
| --- | --- |
| [`ibmc/`](ibmc/README.md) | IBM Cloud VPC: credentials, VPC platform files, placement and DNS. |
| [`ocpvirt/`](ocpvirt/README.md) | OCP Virtualization: credentials, namespace configs, sizing and quota checks. |
| [`cluster-conf/`](cluster-conf/README.md) | The file written by `--output-cluster-conf`: format, a sample and the commands to create, re-collect (`provision status`) and destroy a run. |
| [`manifest/`](manifest/README.md) | `ceph-deploy manifest list`: the qe-ceph-manifest format, filters, and the configuration of the manifest repository and its authentication. |
| [`onecloud/`](onecloud/README.md) | OneCloud: credentials, site resources (project, VLAN, image) and OS configurations. |

## Related configurations

| Directory | Contents |
| --- | --- |
| [`topologies/`](../topologies/README.md) | Cluster topology definitions, passed with `--topology`. |
| [`conf/os/`](../conf/os/README.md) | OS configurations, passed with `--os-conf`. |
| [`conf/providers/`](../conf/providers/README.md) | Provider settings, e.g. the OCP Virt namespace configs. |

## Adding a guide

- Create a directory named after the provider (as used by `--provider`) or the
  tool with a `README.md`, and add a row to the layout table.
- Keep credential or configuration examples next to the guide (`cred-example.yaml`,
  `config-example.yaml`), with placeholders only; never commit secrets, keys or real
  hostnames.
  `tests/unit/test_conf_examples.py` validates the examples and scans every YAML
  file below this directory for secrets and real hosts.
