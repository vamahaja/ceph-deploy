# Cluster conf

`ceph-deploy provision up --output-cluster-conf <path>` writes the provisioned
systems to a cluster-conf YAML file. [`cluster-conf-example.yaml`](cluster-conf-example.yaml)
is a sample of the file for
[`topologies/minimal/4node-3mon-2osd-1client.yaml`](../../topologies/minimal/4node-3mon-2osd-1client.yaml).

## Format

| Key | Description |
| --- | --- |
| `globals[].ceph-cluster.name` | Cluster name of the topology. One entry per cluster. |
| `networks.public` | Subnets of the nodes of the cluster. |
| `nodes[].id` | Node id of the topology (`node1`, `node2`, ...). |
| `nodes[].hostname` | Hostname the node reports. |
| `nodes[].ip` | IP address of the node (IPv4). |
| `nodes[].role` | Roles of the node in the topology. |
| `nodes[].root_private_key` | Path of the SSH private key; never its content. |
| `nodes[].volumes` | Data disks of the node. Only present for nodes with volumes. |

The file has mode 0600. It is written only when the whole run succeeded and
never replaces an input file. The first line is a comment with the run id,
provider and environment.

## Commands

Prepare the credentials from the example of the provider
([`ocpvirt`](../ocpvirt/cred-example.yaml), [`ibmc`](../ibmc/cred-example.yaml)
or [`onecloud`](../onecloud/cred-example.yaml)) and keep them outside the
repository.

Check the options:

```bash
uv run ceph-deploy provision up --help
```

Provision the systems and write the cluster conf. OCP Virt:

```bash
uv run ceph-deploy provision up \
  --provider ocpvirt \
  --credentials ~/ceph-deploy/ocpvirt-cred.yaml \
  -c ocpvirt_namespace=rdu3_ceph_jenkins \
  --env my-run \
  --os-conf conf/os/ocpvirt/rhel-9-latest.yaml \
  --topology topologies/minimal/4node-3mon-2osd-1client.yaml \
  --output-cluster-conf ~/ceph-deploy/my-run-cluster-conf.yaml \
  --ssh-private-key ~/.ssh/id_ed25519_ceph \
  --log-dir ~/ceph-deploy/logs
```

IBM Cloud VPC:

```bash
uv run ceph-deploy provision up \
  --provider ibmc \
  --credentials ~/ceph-deploy/ibmc-cred.yaml \
  -c ibmc_vpc=vpc-cephci \
  --env my-run \
  --os-conf conf/os/ibmc/rhel-9-latest.yaml \
  --topology topologies/minimal/4node-3mon-2osd-1client.yaml \
  --output-cluster-conf ~/ceph-deploy/my-run-cluster-conf.yaml \
  --ssh-private-key ~/.ssh/id_ed25519_ceph
```

OneCloud:

```bash
uv run ceph-deploy provision up \
  --provider onecloud \
  --credentials ~/ceph-deploy/onecloud-cred.yaml \
  -c onecloud_site=<site> \
  --env my-run \
  --os-conf conf/os/onecloud/rhel-9.8-server-x86_64-medium.yaml \
  --topology topologies/minimal/4node-3mon-2osd-1client.yaml \
  --output-cluster-conf ~/ceph-deploy/my-run-cluster-conf.yaml \
  --ssh-private-key ~/.ssh/id_ed25519_onecloud
```

Check the result:

```bash
echo $?                                          # 0 when the run succeeded
ls -l ~/ceph-deploy/my-run-cluster-conf.yaml     # mode -rw-------
python3 -c "import yaml, sys; print(yaml.safe_load(open(sys.argv[1]))['globals'][0]['ceph-cluster']['name'])" \
  ~/ceph-deploy/my-run-cluster-conf.yaml
```

Log in to a node (the `ip` and `root_private_key` values are in the file):

```bash
ssh -i <root_private_key> root@<ip>
```

Write the cluster conf again for systems that already exist (for example when
the file was lost or `up` was interrupted after the systems were created).
`provision status` takes the same parameters as `up` and `destroy`, finds the
systems by name and changes nothing. Pass `--run-id` (printed in the summary
of `up`) when the systems of several runs exist for the same topology and env:

```bash
uv run ceph-deploy provision status \
  --provider ocpvirt \
  --credentials ~/ceph-deploy/ocpvirt-cred.yaml \
  -c ocpvirt_namespace=rdu3_ceph_jenkins \
  --env my-run \
  --topology topologies/minimal/4node-3mon-2osd-1client.yaml \
  --output-cluster-conf ~/ceph-deploy/my-run-cluster-conf.yaml \
  --ssh-private-key ~/.ssh/id_ed25519_ceph \
  [--run-id <id>]
```

For `ibmc` use `-c ibmc_vpc=vpc-cephci` and for `onecloud`
`-c onecloud_site=<site>`; the other options are the same.

Remove the systems when they are no longer needed. Preview first with
`--dry-run`:

```bash
uv run ceph-deploy provision destroy \
  --provider ocpvirt \
  --credentials ~/ceph-deploy/ocpvirt-cred.yaml \
  -c ocpvirt_namespace=rdu3_ceph_jenkins \
  --env my-run \
  --topology topologies/minimal/4node-3mon-2osd-1client.yaml \
  --dry-run
```

Run the same command without `--dry-run` to delete them.
