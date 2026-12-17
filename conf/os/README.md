# OS configurations

OS configurations describing the instances to create on a provider, passed to
`ceph-deploy provision up` with `--os-conf`. They are the inventories used by
[cephci](https://github.com/red-hat-storage/cephci/) (`conf/inventory/`), so
they hold the real images, ids and settings of the test clouds:

```
uv run ceph-deploy provision up --topology topologies/<component>/<file>.yaml \
  --provider <ibmc|ocpvirt|onecloud> \
  --os-conf conf/os/<provider>/<file>.yaml
```

## Layout

OS configurations are grouped in one directory per provider:

| Directory | Contents |
| --- | --- |
| [`ibmc/`](ibmc/) | IBM Cloud VPC OS configurations. |
| [`ocpvirt/`](ocpvirt/) | OCP Virtualization OS configurations. |
| [`onecloud/`](onecloud/) | OneCloud OS configurations. |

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

- The OS configuration is a non-empty mapping with an `instance` mapping.
- `instance.create` is a non-empty mapping of the instance properties.
- `instance.setup`, when present, is a string holding a YAML cloud-config
  mapping (the cloud-init user data). OneCloud ignores it, so its OS
  configurations have no `setup` section.
- `ibmc` and `ocpvirt`: `image-name` is a string, or a mapping from provider name
  to image that has an entry for the selected provider.
- `onecloud`: `image_id` and `imageID`, when present, are numeric ids.
- Each provider reads further keys from `instance.create`; the comments at the
  top of every file describe them.
- Validation failures never include the OS configuration content in the message.

## Available OS configurations

| File | Provider | Image |
| --- | --- | --- |
| [`ibmc/rhel-9-latest.yaml`](ibmc/rhel-9-latest.yaml) | `ibmc` | Latest RHEL 9, VPC image `rhel-99-server-amd64-kvm` |
| [`ocpvirt/rhel-9-latest.yaml`](ocpvirt/rhel-9-latest.yaml) | `ocpvirt` | Latest RHEL 9, datasource `datasource://rhel9` |
| [`onecloud/rhel-9.8-server-x86_64-medium.yaml`](onecloud/rhel-9.8-server-x86_64-medium.yaml) | `onecloud` | RHEL 9.8, `image_id` 537, medium profile |
| [`ibmc/rhel-10-latest.yaml`](ibmc/rhel-10-latest.yaml) | `ibmc` | Latest RHEL 10, VPC image `rhel-103-server-amd64-kvm` |
| [`ocpvirt/rhel-10-latest.yaml`](ocpvirt/rhel-10-latest.yaml) | `ocpvirt` | Latest RHEL 10, datasource `datasource://rhel10` |
| [`onecloud/rhel-10.2-server-x86_64-medium.yaml`](onecloud/rhel-10.2-server-x86_64-medium.yaml) | `onecloud` | RHEL 10.2, `image_id` 536, medium profile |

## Adding an OS configuration

- Copy the matching inventory from cephci into the directory of its provider,
  creating a new directory (and a row in the layout table) for a new provider.
- Keep the cephci file name without the cloud prefix, e.g. `ibm-rhel-9.6.yaml`
  becomes `ibmc/rhel-9.6.yaml`.
- Only RHEL 9 and RHEL 10 OS configurations are kept.
- Only public SSH keys belong in an OS configuration; never commit private keys,
  passwords or tokens.
- Add a row to the table above, and a case to
  `tests/unit/test_conf_examples.py`, which validates the OS configurations.
