"""Tests for ceph_deploy.cli."""

import stat

import pytest

from ceph_deploy import cli
from ceph_deploy import logger as log


@pytest.fixture(autouse=True)
def _cleanup_handlers():
    yield
    log.close_handlers()


def test_main_creates_run_dir_and_log_file(tmp_path, capsys):
    logs = tmp_path / "logs"
    assert cli.main(["--log-dir", str(logs), "--disable-console-log"]) == cli.EXIT_OK
    log_file = logs / log.LOG_FILE_NAME
    assert str(log_file) in capsys.readouterr().out
    assert "Run id:" in log_file.read_text()
    assert stat.S_IMODE(logs.stat().st_mode) == 0o700
    assert stat.S_IMODE(log_file.stat().st_mode) == 0o600


def test_disable_console_log_keeps_stderr_empty(tmp_path, capsys):
    cli.main(["--log-dir", str(tmp_path), "--disable-console-log"])
    assert capsys.readouterr().err == ""


def test_console_log_is_written_by_default(tmp_path, capsys):
    cli.main(["--log-dir", str(tmp_path)])
    assert "Run id:" in capsys.readouterr().err


def test_log_level_filters_records(tmp_path):
    cli.main(["--log-dir", str(tmp_path), "--log-level", "error"])
    assert "Run id:" not in (tmp_path / log.LOG_FILE_NAME).read_text()


def test_invalid_log_level_is_a_usage_error():
    assert cli.main(["--log-level", "verbose"]) == cli.EXIT_USAGE


def test_unusable_log_dir_fails(tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("")
    assert cli.main(["--log-dir", str(blocker / "logs")]) == cli.EXIT_FAILURE
    assert "log directory" in capsys.readouterr().err
