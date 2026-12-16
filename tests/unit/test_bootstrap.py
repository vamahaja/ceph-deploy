"""Tests for ceph_deploy.core.bootstrap (the ssh subprocess is faked)."""

import base64
import os
import subprocess

import pytest

from ceph_deploy.core import bootstrap as bs
from ceph_deploy.core.exceptions import SSHError
from ceph_deploy.core.models import ClusterNode

PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAItestblob user@host"
SECRET = "boot-pass-phrase-XYZ"


def make_node(tmp_path, password="", strict=False, root="onecloud-user"):
    key = tmp_path / "id_regular"
    key.write_text("private")
    (tmp_path / "id_regular.pub").write_text(PUB + "\n")
    return ClusterNode(
        "node1",
        "node1-vm",
        "10.1.0.5",
        root,
        root_username=root,
        private_key_path=str(key),
        bootstrap_key_path=str(tmp_path / "bootstrap"),
        bootstrap_key_password=password,
        strict_host_key_checking=strict,
    )


class Runner:
    def __init__(self, results=None):
        self.results = list(results or [])
        self.calls = []
        self.envs = []
        self.askpass_seen = []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        env = kwargs.get("env")
        self.envs.append(env)
        if env and "SSH_ASKPASS" in env:
            self.askpass_seen.append(
                (env["SSH_ASKPASS"], os.path.exists(env["SSH_ASKPASS"]))
            )
        result = self.results.pop(0) if self.results else 0
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(argv, result, "", "")


class TestPublicKey:
    def test_reads_pub_file(self, tmp_path):
        node = make_node(tmp_path)
        assert bs.read_public_key(node.private_key_path) == PUB

    def test_falls_back_to_cert_pub(self, tmp_path):
        key = tmp_path / "k"
        (tmp_path / "k-cert.pub").write_text(PUB)
        assert bs.read_public_key(str(key)) == PUB

    @pytest.mark.parametrize(
        "content", ["", "not a key", PUB + "\n" + PUB, "-----BEGIN PRIVATE KEY-----"]
    )
    def test_invalid_content(self, tmp_path, content):
        (tmp_path / "k.pub").write_text(content)
        with pytest.raises(SSHError, match="public key"):
            bs.read_public_key(str(tmp_path / "k"))

    def test_missing(self, tmp_path):
        with pytest.raises(SSHError):
            bs.read_public_key(str(tmp_path / "none"))


class TestCommands:
    def test_commands_authorize_both_users(self):
        text = "\n".join(bs.setup_commands(PUB))
        assert "/home/cephuser/.ssh/authorized_keys" in text
        assert "/root/.ssh/authorized_keys" in text
        assert "sudo touch /ceph-qa-ready" in text
        assert base64.b64encode(PUB.encode()).decode() in text
        assert "grep -qF 'AAAAC3NzaC1lZDI1NTE5AAAAItestblob'" in text

    def test_invalid_key_rejected(self):
        with pytest.raises(SSHError):
            bs.setup_commands("x'; rm -rf / #")


class TestBootstrapNode:
    def run(self, tmp_path, node, runner):
        sleeps = []
        bs.bootstrap_node(node, tmp_path, runner=runner, sleep_fn=sleeps.append)
        return sleeps

    def test_runs_all_commands_and_switches_users(self, tmp_path, monkeypatch):
        node = make_node(tmp_path)
        closed = []
        monkeypatch.setattr(ClusterNode, "close", lambda n: closed.append(n.id))
        runner = Runner()
        self.run(tmp_path, node, runner)

        assert len(runner.calls) == len(bs.setup_commands(PUB))
        first = runner.calls[0]
        assert first[0] == "ssh"
        assert first[first.index("-i") + 1] == node.bootstrap_key_path
        assert "onecloud-user@10.1.0.5" in first
        assert "BatchMode=yes" in first
        assert node.username == "cephuser" and node.root_username == "root"
        assert closed == ["node1"]

    def test_unknown_host_keys_go_to_run_dir_file(self, tmp_path):
        runner = Runner()
        self.run(tmp_path, make_node(tmp_path), runner)
        argv = runner.calls[0]
        assert "StrictHostKeyChecking=accept-new" in argv
        assert f"UserKnownHostsFile={tmp_path / 'bootstrap_known_hosts'}" in argv
        assert not any("/dev/null" in a for a in argv[:-1])

    def test_strict_host_key_checking(self, tmp_path):
        runner = Runner()
        self.run(tmp_path, make_node(tmp_path, strict=True), runner)
        argv = runner.calls[0]
        assert "StrictHostKeyChecking=yes" in argv
        assert not any(a.startswith("UserKnownHostsFile") for a in argv)

    def test_first_command_is_retried(self, tmp_path):
        runner = Runner([255, subprocess.TimeoutExpired("ssh", 1), 0])
        sleeps = self.run(tmp_path, make_node(tmp_path), runner)
        assert sleeps == [bs.RETRY_INTERVAL, bs.RETRY_INTERVAL]
        assert len(runner.calls) == len(bs.setup_commands(PUB)) + 2

    def test_first_command_gives_up(self, tmp_path):
        node = make_node(tmp_path)
        runner = Runner([255] * bs.FIRST_COMMAND_ATTEMPTS)
        with pytest.raises(SSHError, match="bootstrap login of node node1"):
            self.run(tmp_path, node, runner)
        assert node.username == "onecloud-user"
        assert len(runner.calls) == bs.FIRST_COMMAND_ATTEMPTS

    def test_later_command_failure_is_not_retried(self, tmp_path):
        runner = Runner([0, 1])
        with pytest.raises(SSHError):
            self.run(tmp_path, make_node(tmp_path), runner)
        assert len(runner.calls) == 2

    def test_passphrase_goes_through_askpass_env_only(self, tmp_path):
        runner = Runner()
        self.run(tmp_path, make_node(tmp_path, SECRET), runner)

        assert all(SECRET not in " ".join(c) for c in runner.calls)
        assert "BatchMode=no" in runner.calls[0]
        env = runner.envs[0]
        assert env[bs.PASSPHRASE_ENV_VAR] == SECRET
        assert env["SSH_ASKPASS_REQUIRE"] == "force"
        path, existed = runner.askpass_seen[0]
        assert existed
        assert not os.path.exists(path)  # removed afterwards
        assert list(tmp_path.glob(".askpass-*")) == []

    def test_askpass_script_does_not_contain_passphrase(self, tmp_path):
        contents = []

        def runner(argv, **kwargs):
            contents.append(open(kwargs["env"]["SSH_ASKPASS"]).read())
            return subprocess.CompletedProcess(argv, 0, "", "")

        bs.bootstrap_node(
            make_node(tmp_path, SECRET),
            tmp_path,
            runner=runner,
            sleep_fn=lambda s: None,
        )
        assert SECRET not in contents[0]
        assert bs.PASSPHRASE_ENV_VAR in contents[0]

    def test_askpass_removed_on_failure(self, tmp_path):
        runner = Runner([1])
        node = make_node(tmp_path, SECRET)
        # fail on a later command so the single attempt path is used
        runner.results = [0, 1]
        with pytest.raises(SSHError):
            self.run(tmp_path, node, runner)
        assert list(tmp_path.glob(".askpass-*")) == []

    def test_no_env_without_passphrase(self, tmp_path):
        runner = Runner()
        self.run(tmp_path, make_node(tmp_path), runner)
        assert runner.envs[0] is None

    def test_unsafe_user_name_rejected(self, tmp_path):
        node = make_node(tmp_path, root="bad user;x")
        with pytest.raises(SSHError, match="user name"):
            self.run(tmp_path, node, Runner())

    def test_error_messages_hold_no_secrets(self, tmp_path):
        node = make_node(tmp_path, SECRET)
        with pytest.raises(SSHError) as exc:
            self.run(tmp_path, node, Runner([0, 1]))
        assert SECRET not in str(exc.value)
