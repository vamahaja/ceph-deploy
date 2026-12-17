#!/usr/bin/env python3
"""Thin entry point; all logic lives in the ceph_deploy package."""

import sys

from ceph_deploy.cli.provision import main

if __name__ == "__main__":
    sys.exit(main())
