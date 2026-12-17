"""Tests for ceph_deploy.core.logger."""

import logging
import stat
import time

import pytest

from ceph_deploy.core import logger as log
from ceph_deploy.core.exceptions import LoggerInitializationError, ValidationError


@pytest.fixture(autouse=True)
def _cleanup_handlers():
    yield
    log.close_handlers()


def test_generate_run_id_default_length_and_charset():
    run_id = log.generate_run_id()
    assert len(run_id) == 6
    assert run_id.isalnum() and run_id == run_id.upper()


def test_generate_run_id_is_random():
    assert len({log.generate_run_id(12) for _ in range(20)}) > 1


@pytest.mark.parametrize("length", [0, -1, "6", None])
def test_generate_run_id_rejects_bad_length(length):
    with pytest.raises(ValidationError):
        log.generate_run_id(length)


def test_create_run_dir_custom_dir_is_private(tmp_path):
    target = tmp_path / "logs" / "run"
    run_dir = log.create_run_dir("ABC123", str(target))
    assert run_dir == target and run_dir.is_dir()
    assert stat.S_IMODE(run_dir.stat().st_mode) == 0o700


def test_create_run_dir_tightens_existing_directory_permissions(tmp_path):
    target = tmp_path / "existing_dir"
    target.mkdir(mode=0o755)
    target.chmod(0o755)
    run_dir = log.create_run_dir("ABC123", str(target))
    assert stat.S_IMODE(run_dir.stat().st_mode) == 0o700


def test_create_run_dir_default_uses_run_id(tmp_path, monkeypatch):
    monkeypatch.setattr(log.tempfile, "gettempdir", lambda: str(tmp_path))
    run_dir = log.create_run_dir("ABC123")
    assert run_dir == tmp_path / "ceph-deploy-run-ABC123"
    assert run_dir.is_dir()


def test_create_run_dir_relative_path_is_resolved(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert log.create_run_dir("ABC123", "rel") == tmp_path / "rel"


@pytest.mark.parametrize("run_id", ["", "../x", "a/b", "x" * 33, None])
def test_create_run_dir_rejects_bad_run_id(run_id):
    with pytest.raises(ValidationError):
        log.create_run_dir(run_id)


def test_create_run_dir_failure_is_wrapped(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(LoggerInitializationError):
        log.create_run_dir("ABC123", str(blocker / "sub"))


def test_setup_logger_writes_file_and_console(tmp_path, capsys):
    logger = log.setup_logger(tmp_path)
    logger.info("hello world")
    content = (tmp_path / log.LOG_FILE_NAME).read_text()
    assert "hello world" in content
    assert "hello world" in capsys.readouterr().err
    assert stat.S_IMODE((tmp_path / log.LOG_FILE_NAME).stat().st_mode) == 0o600


def test_setup_logger_tightens_existing_log_file_permissions(tmp_path):
    log_file = tmp_path / log.LOG_FILE_NAME
    log_file.write_text("prior log")
    log_file.chmod(0o644)
    log.setup_logger(tmp_path)
    assert stat.S_IMODE(log_file.stat().st_mode) == 0o600


def test_setup_logger_disable_console_log(tmp_path, capsys):
    logger = log.setup_logger(tmp_path, disable_console_log=True)
    logger.info("file only")
    assert "file only" in (tmp_path / log.LOG_FILE_NAME).read_text()
    assert capsys.readouterr().err == ""
    assert all(isinstance(h, logging.FileHandler) for h in logger.handlers)


def test_setup_logger_level_filtering(tmp_path):
    logger = log.setup_logger(tmp_path, "warning", disable_console_log=True)
    logger.info("hidden")
    logger.warning("shown")
    content = (tmp_path / log.LOG_FILE_NAME).read_text()
    assert "hidden" not in content and "shown" in content


def test_setup_logger_twice_does_not_duplicate_handlers(tmp_path):
    log.setup_logger(tmp_path)
    logger = log.setup_logger(tmp_path)
    assert len(logger.handlers) == 2


def test_setup_logger_rejects_bad_level(tmp_path):
    with pytest.raises(ValidationError):
        log.setup_logger(tmp_path, "verbose")


def test_setup_logger_unwritable_dir(tmp_path):
    with pytest.raises(LoggerInitializationError):
        log.setup_logger(tmp_path / "missing")


def test_secrets_are_masked_in_file_and_console(tmp_path, capsys):
    logger = log.setup_logger(tmp_path)
    logger.info("login password=hunter2 token: abc123")
    logger.info("cfg %s", {"api_key": "k-999"})
    logger.info(
        "key -----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n"
        "-----END OPENSSH PRIVATE KEY-----"
    )
    content = (tmp_path / log.LOG_FILE_NAME).read_text()
    err = capsys.readouterr().err
    for text in (content, err):
        for secret in ("hunter2", "abc123", "k-999", "AAAA"):
            assert secret not in text
        assert "<masked>" in text


@pytest.mark.parametrize(
    ("message", "secrets", "kept"),
    [
        ("password=my secret phrase", ("my", "secret", "phrase"), "password="),
        ("login password: my secret phrase", ("my", "secret", "phrase"), "login"),
        (
            "password=my secret phrase, user=bob",
            ("my", "secret", "phrase"),
            "user=bob",
        ),
        ("token=a b c; next", ("a b c",), "next"),
        ("{'password': 'my secret phrase'}", ("my", "secret", "phrase"), "{'password'"),
        ('password="my secret phrase" ok', ("my", "secret", "phrase"), "ok"),
        ("password=my secret phrase  \nnext line", ("my", "secret", "phrase"), "next"),
    ],
)
def test_redact_masks_values_containing_spaces(message, secrets, kept):
    redacted = log.redact(message)
    for secret in secrets:
        assert secret not in redacted
    assert "<masked>" in redacted
    assert kept in redacted


def test_redact_keeps_text_without_sensitive_names():
    assert log.redact("user=bob host=a b") == "user=bob host=a b"


def test_spaced_secret_is_masked_in_file_and_console(tmp_path, capsys):
    logger = log.setup_logger(tmp_path)
    logger.info("login password=my secret phrase")
    content = (tmp_path / log.LOG_FILE_NAME).read_text()
    err = capsys.readouterr().err
    for text in (content, err):
        assert "secret phrase" not in text
        assert "password=<masked>" in text


def test_secrets_are_masked_in_tracebacks(tmp_path):
    logger = log.setup_logger(tmp_path, disable_console_log=True)
    try:
        raise RuntimeError("bad password=s3cret")
    except RuntimeError:
        logger.exception("failed")
    content = (tmp_path / log.LOG_FILE_NAME).read_text()
    assert "s3cret" not in content and "failed" in content


def test_get_logger_returns_child():
    assert log.get_logger("ssh").name == "ceph_deploy.ssh"
    assert log.get_logger().name == "ceph_deploy"


def test_redact_is_fast_on_long_whitespace_runs():
    start = time.monotonic()
    log.redact("password=" + " " * 50000 + "x")
    log.redact("password=" + " " * 50000)
    assert time.monotonic() - start < 2
