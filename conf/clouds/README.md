# Cloud configurations

Non-secret settings of the clouds, used together with the credentials passed
to `run.py` with `--cloud-cred` (an example is in
[`docs/ocpvirt/`](../../docs/ocpvirt/README.md)).
They are the tenant templates used by
[cephci](https://github.com/red-hat-storage/cephci/) (`conf/ocpvirt/`), so they
hold the real settings of the test clouds:

```
uv run python run.py --cluster-conf conf/clusters/<component>/<file>.yaml \
  --cloud ocpvirt \
  --vm-conf conf/vm/ocpvirt/<file>.yaml \
  --cloud-cred <your copy of docs/ocpvirt/cred-example.yaml> \
  --instances-name <name> \
  -c ocpvirt_namespace=<file name without .yaml>
```

See [`docs/ocpvirt/`](../../docs/ocpvirt/README.md) for how to create a
namespace configuration.

## Layout

Cloud configurations are grouped in one directory per cloud:

| Directory | Contents |
| --- | --- |
| [`ocpvirt/`](ocpvirt/) | OCP Virtualization namespace configurations. |

## Format

```yaml
server: https://api.example.invalid:6443
namespace: ceph-ci--runtime-int
storage_class: rh-restricted-nfs
network: ceph-public
subnet: 192.168.0.0/20
root_disk_size: 80Gi
datasources:
  rhel9: datasource://openshift-virtualization-os-images/rhel9
access_modes:
  - ReadWriteMany
```

- `ocpvirt`: the file is selected with `-c ocpvirt_namespace=<name>`, where
  `<name>` is the file name without `.yaml`.
- `server` is an `https://` URL; `namespace` and `storage_class` are required.
- `network` is a Multus network name, or `default` for pod networking.
- `subnet` is a hint used when the guest subnet cannot be derived.
- `root_disk_size` defaults to `80Gi`; `access_modes` defaults to
  `ReadWriteOnce`.
- `datasources` maps the short image names of the VM configurations
  (`datasource://rhel9`) to full datasource URLs.
- The credentials (token, CA) belong in the `--cloud-cred` file, not here. Keys
  of the credentials file override the same keys of this file.
- Validation failures never include the file content in the message.

## Available cloud configurations

| File | Cloud | Tenant namespace |
| --- | --- | --- |
| [`ocpvirt/rdu3_ceph_ci.yaml`](ocpvirt/rdu3_ceph_ci.yaml) | `ocpvirt` | `ceph-ci--runtime-int` |
| [`ocpvirt/rdu3_ceph_core.yaml`](ocpvirt/rdu3_ceph_core.yaml) | `ocpvirt` | `ceph-core--runtime-int` |
| [`ocpvirt/rdu3_ceph_jenkins.yaml`](ocpvirt/rdu3_ceph_jenkins.yaml) | `ocpvirt` | `ceph-jenkins--runtime-int` |
| [`ocpvirt/rdu3_ceph_perf.yaml`](ocpvirt/rdu3_ceph_perf.yaml) | `ocpvirt` | `ceph-perf--runtime-int` |
| [`ocpvirt/rdu3_ceph_sys_test.yaml`](ocpvirt/rdu3_ceph_sys_test.yaml) | `ocpvirt` | `ceph-sys-test--runtime-int` (65Gi root disk) |
| [`ocpvirt/rdu3_ceph_teuthology.yaml`](ocpvirt/rdu3_ceph_teuthology.yaml) | `ocpvirt` | `ceph-teuthology--runtime-int` (`ReadWriteMany`) |

## Adding a cloud configuration

- Copy the matching template from cephci into the directory of its cloud,
  creating a new directory (and a row in the layout table) for a new cloud.
- Keep the cephci file name.
- Only the datasources used by the VM configurations in `conf/vm/<cloud>/` are
  kept.
- Never commit tokens, keys or passwords; they belong in the credentials file.
- Add a row to the table above. `tests/test_conf_examples.py` validates every
  file of `ocpvirt/` against the VM configurations and the CLI.
