# VM configurations

VM configurations describing the instances to create on a cloud, passed to
`run.py` with `--vm-conf`. They are the inventories used by
[cephci](https://github.com/red-hat-storage/cephci/) (`conf/inventory/`), so
they hold the real images, ids and settings of the test clouds:

```
uv run python run.py --cluster-conf conf/clusters/<component>/<file>.yaml \
  --cloud <ibmc|ocpvirt|onecloud> \
  --vm-conf conf/vm/<cloud>/<file>.yaml
```

## Layout

VM configurations are grouped in one directory per cloud:

| Directory | Contents |
| --- | --- |
| [`ibmc/`](ibmc/) | IBM Cloud VPC inventories. |
| [`ocpvirt/`](ocpvirt/) | OCP Virtualization inventories. |
| [`onecloud/`](onecloud/) | OneCloud inventories. |

## Format

```yaml
version_id: "9"
id: rhel
instance:
  create:
    image-name: rhel-99-server-amd64-kvm
  setup: |
    #cloud-config
    users:
      - name: cephuser
```

- The VM configuration is a non-empty mapping with an `instance` mapping.
- `instance.create` is a non-empty mapping of the instance properties.
- `instance.setup`, when present, is a string holding a YAML cloud-config
  mapping (the cloud-init user data). OneCloud ignores it, so its VM
  configurations have no `setup` section.
- `ibmc` and `ocpvirt`: `image-name` is a string, or a mapping from cloud name
  to image that has an entry for the selected cloud.
- `onecloud`: `image_id` and `imageID`, when present, are numeric ids.
- Each cloud reads further keys from `instance.create`; the comments at the
  top of every file describe them.
- Validation failures never include the VM configuration content in the message.

## Available VM configurations

| File | Cloud | Image |
| --- | --- | --- |
| [`ibmc/rhel-9-latest.yaml`](ibmc/rhel-9-latest.yaml) | `ibmc` | Latest RHEL 9, VPC image `rhel-99-server-amd64-kvm` |
| [`ocpvirt/rhel-9-latest.yaml`](ocpvirt/rhel-9-latest.yaml) | `ocpvirt` | Latest RHEL 9, datasource `datasource://rhel9` |
| [`onecloud/rhel-9.8-server-x86_64-medium.yaml`](onecloud/rhel-9.8-server-x86_64-medium.yaml) | `onecloud` | RHEL 9.8, `image_id` 537, medium profile |
| [`ibmc/rhel-10-latest.yaml`](ibmc/rhel-10-latest.yaml) | `ibmc` | Latest RHEL 10, VPC image `rhel-103-server-amd64-kvm` |
| [`ocpvirt/rhel-10-latest.yaml`](ocpvirt/rhel-10-latest.yaml) | `ocpvirt` | Latest RHEL 10, datasource `datasource://rhel10` |
| [`onecloud/rhel-10.2-server-x86_64-medium.yaml`](onecloud/rhel-10.2-server-x86_64-medium.yaml) | `onecloud` | RHEL 10.2, `image_id` 536, medium profile |

## Adding a VM configuration

- Copy the matching inventory from cephci into the directory of its cloud,
  creating a new directory (and a row in the layout table) for a new cloud.
- Keep the cephci file name without the cloud prefix, e.g. `ibm-rhel-9.6.yaml`
  becomes `ibmc/rhel-9.6.yaml`.
- Only RHEL 9 and RHEL 10 VM configurations are kept.
- Only public SSH keys belong in a VM configuration; never commit private keys,
  passwords or tokens.
- Add a row to the table above, and a case to
  `tests/test_conf_examples.py`, which validates the VM configurations.
