"""Tests for ceph_deploy.cli."""

import stat
from pathlib import Path

import pytest

from ceph_deploy import cli
from ceph_deploy import logger as log

VALID_CONF = """\
globals:
  - ceph-cluster:
      name: ceph
      node1:
        role: [mon]
"""


@pytest.fixture(autouse=True)
def _cleanup_handlers():
    yield
    log.close_handlers()


VALID_VM_CONF = """\
instance:
  create:
    image-name: img
"""


def _run(tmp_path, conf_text, cloud="ibmc", vm_conf_text=VALID_VM_CONF, extra=()):
    conf = tmp_path / "conf.yaml"
    conf.write_text(conf_text)
    vm_conf = tmp_path / "vm-conf.yaml"
    vm_conf.write_text(vm_conf_text)
    return cli.main(
        [
            "--cluster-conf",
            str(conf),
            "--vm-conf",
            str(vm_conf),
            "--cloud",
            cloud,
            "--log-dir",
            str(tmp_path / "logs"),
            "--disable-console-log",
            *extra,
        ]
    )


def test_valid_conf_succeeds(tmp_path, capsys):
    assert _run(tmp_path, VALID_CONF) == cli.EXIT_OK
    assert "valid" in capsys.readouterr().out
    assert (tmp_path / "logs" / log.LOG_FILE_NAME).is_file()


def test_invalid_conf_is_a_usage_error(tmp_path, capsys):
    assert _run(tmp_path, "globals: []\n") == cli.EXIT_USAGE
    assert "globals" in capsys.readouterr().err


def test_unreadable_conf_is_a_usage_error(tmp_path, capsys):
    code = cli.main(
        [
            "--cluster-conf",
            str(tmp_path / "missing.yaml"),
            "--vm-conf",
            str(tmp_path / "vm-conf.yaml"),
            "--cloud",
            "ibmc",
            "--log-dir",
            str(tmp_path / "logs"),
            "--disable-console-log",
        ]
    )
    assert code == cli.EXIT_USAGE
    assert "--cluster-conf" in capsys.readouterr().err


def test_invalid_utf8_conf_is_a_usage_error(tmp_path, capsys):
    conf = tmp_path / "conf.yaml"
    conf.write_bytes(b"globals: \xff\xfe\n")
    code = cli.main(
        [
            "--cluster-conf",
            str(conf),
            "--cloud",
            "ibmc",
            "--log-dir",
            str(tmp_path / "logs"),
            "--disable-console-log",
        ]
    )
    assert code == cli.EXIT_USAGE
    assert "--cluster-conf" in capsys.readouterr().err


def test_invalid_vm_conf_is_a_usage_error(tmp_path, capsys):
    assert _run(tmp_path, VALID_CONF, "ibmc", "instance: {}\n") == cli.EXIT_USAGE
    assert "create section" in capsys.readouterr().err


def test_unreadable_vm_conf_is_a_usage_error(tmp_path, capsys):
    conf = tmp_path / "conf.yaml"
    conf.write_text(VALID_CONF)
    code = cli.main(
        [
            "--cluster-conf",
            str(conf),
            "--vm-conf",
            str(tmp_path / "missing.yaml"),
            "--cloud",
            "ibmc",
            "--log-dir",
            str(tmp_path / "logs"),
            "--disable-console-log",
        ]
    )
    assert code == cli.EXIT_USAGE
    assert "--vm-conf" in capsys.readouterr().err


def test_vm_conf_is_accepted(tmp_path):
    conf = tmp_path / "conf.yaml"
    conf.write_text(VALID_CONF)
    vm_conf_dir = Path(__file__).resolve().parents[1] / "conf/vm"
    code = cli.main(
        [
            "--cluster-conf",
            str(conf),
            "--vm-conf",
            str(vm_conf_dir / "ocpvirt" / "rhel-9-latest.yaml"),
            "--cloud",
            "ocpvirt",
            "--log-dir",
            str(tmp_path / "logs"),
            "--disable-console-log",
        ]
    )
    assert code == cli.EXIT_OK


def test_missing_required_argument_is_a_usage_error():
    assert cli.main(["--cloud", "ibmc"]) == cli.EXIT_USAGE


def test_unknown_cloud_is_a_usage_error(tmp_path):
    assert _run(tmp_path, VALID_CONF, "unknown") == cli.EXIT_USAGE


def test_unreadable_log_dir_fails_before_validation(tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("")
    conf = tmp_path / "conf.yaml"
    conf.write_text(VALID_CONF)
    code = cli.main(
        [
            "--cluster-conf",
            str(conf),
            "--vm-conf",
            str(conf),
            "--cloud",
            "ibmc",
            "--log-dir",
            str(blocker / "logs"),
        ]
    )
    assert code == cli.EXIT_FAILURE
    assert "log directory" in capsys.readouterr().err


def test_run_dir_and_log_file_are_private(tmp_path):
    assert _run(tmp_path, VALID_CONF) == cli.EXIT_OK
    logs = tmp_path / "logs"
    assert stat.S_IMODE(logs.stat().st_mode) == 0o700
    assert stat.S_IMODE((logs / log.LOG_FILE_NAME).stat().st_mode) == 0o600


def test_disable_console_log_keeps_stderr_empty(tmp_path, capsys):
    assert _run(tmp_path, VALID_CONF) == cli.EXIT_OK
    assert capsys.readouterr().err == ""


def test_log_level_filters_records(tmp_path):
    assert _run(tmp_path, VALID_CONF, extra=("--log-level", "error")) == cli.EXIT_OK
    assert "Run id:" not in (tmp_path / "logs" / log.LOG_FILE_NAME).read_text()


def test_invalid_log_level_is_a_usage_error(tmp_path):
    code = _run(tmp_path, VALID_CONF, extra=("--log-level", "verbose"))
    assert code == cli.EXIT_USAGE
