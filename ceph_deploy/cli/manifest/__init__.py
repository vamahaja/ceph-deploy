"""The ``manifest`` tool: reads build details from the qe-ceph-manifest repository."""

import argparse

from ceph_deploy.cli.manifest import list_cmd


def register(tools: "argparse._SubParsersAction") -> None:
    """Add the ``manifest`` tool and its commands to ``tools``."""
    manifest = tools.add_parser(
        "manifest",
        help="Read build details from the qe-ceph-manifest repository.",
        description="Read build details from the qe-ceph-manifest repository.",
    )
    actions = manifest.add_subparsers(dest="action", required=True, metavar="ACTION")
    list_parser = actions.add_parser(
        "list",
        help="List the builds of a flavor, optionally filtered.",
        description="List the builds of a flavor, optionally filtered by release, "
        "build, OS and datacenter.",
    )
    list_cmd.add_arguments(list_parser)
    list_parser.set_defaults(func=list_cmd.run)
