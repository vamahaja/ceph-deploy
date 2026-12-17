"""Tests for ceph_deploy.cli."""

import stat
from pathlib import Path

import pytest
import yaml

from ceph_deploy import cli
from ceph_deploy import logger as log
from ceph_deploy.exceptions import NodeError, ValidationError

CLUSTER_CONF = {
    "globals": [{"ceph-cluster": {"name": "ceph", "node1": {"role": ["mon"]}}}]
}
VM_CONF = {"instance": {"create": {"image-name": "img"}}}


class FakeRunner:
    """Replaces Provisioner in cli.main()."""

    result = 0
    error = None
    instances = []

    def __init__(self, inputs, prepared, run_dir, logger, run_id=None):
        self.inputs, self.prepared, self.run_dir = inputs, prepared, run_dir
        self.logger, self.run_id = logger, run_id
        FakeRunner.instances.append(self)

    def run(self):
        if FakeRunner.error:
            raise FakeRunner.error
        return FakeRunner.result


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    """Use a temporary namespace directory and a fake provisioner."""
    ns_dir = tmp_path / "ocpvirt"
    ns_dir.mkdir()
    (ns_dir / "ns-one.yaml").write_text("{}")
    monkeypatch.setattr(cli, "OCPVIRT_CONF_DIR", ns_dir)
    FakeRunner.result, FakeRunner.error, FakeRunner.instances = 0, None, []
    monkeypatch.setattr(cli, "Provisioner", FakeRunner)
    yield
    log.close_handlers()


@pytest.fixture
def files(tmp_path):
    paths = {
        "conf": tmp_path / "conf.yaml",
        "vm_conf": tmp_path / "vm-conf.yaml",
        "cred": tmp_path / "cred.yaml",
    }
    paths["conf"].write_text(yaml.safe_dump(CLUSTER_CONF))
    paths["vm_conf"].write_text(yaml.safe_dump(VM_CONF))
    paths["cred"].write_text("{}")
    return paths


def _argv(tmp_path, files, *extra, namespace=True):
    argv = [
        "--cluster-conf",
        str(files["conf"]),
        "--cloud",
        "ocpvirt",
        "--vm-conf",
        str(files["vm_conf"]),
        "--instances-name",
        "my.vms",
        "--cloud-cred",
        str(files["cred"]),
        "--log-dir",
        str(tmp_path / "logs"),
        "--disable-console-log",
    ]
    if namespace:
        argv += ["-c", "ocpvirt_namespace=ns-one"]
    return argv + list(extra)


def _replace(argv, option, value):
    argv[argv.index(option) + 1] = value
    return argv


class TestParser:
    def test_accepts_full_contract(self, tmp_path, files):
        args = cli.build_parser().parse_args(
            _argv(tmp_path, files, "-c", "a=1", "--log-level", "debug")
        )
        assert args.cloud == "ocpvirt"
        assert args.custom_config == ["ocpvirt_namespace=ns-one", "a=1"]
        assert args.log_level == "debug"
        assert args.disable_console_log is True

    def test_defaults(self, tmp_path, files):
        argv = _argv(tmp_path, files)
        argv.remove("--disable-console-log")
        args = cli.build_parser().parse_args(argv)
        assert args.log_level == "info"
        assert args.disable_console_log is False

    @pytest.mark.parametrize(
        "option",
        [
            "--cluster-conf",
            "--cloud",
            "--vm-conf",
            "--instances-name",
            "--cloud-cred",
        ],
    )
    def test_required_options(self, tmp_path, files, option, capsys):
        argv = _argv(tmp_path, files)
        index = argv.index(option)
        del argv[index : index + 2]
        with pytest.raises(SystemExit) as exit_info:
            cli.build_parser().parse_args(argv)
        assert exit_info.value.code == 2
        assert option in capsys.readouterr().err

    @pytest.mark.parametrize("cloud", ["aws", "onecloud", "unknown"])
    def test_unsupported_clouds_rejected(self, tmp_path, files, cloud):
        argv = _replace(_argv(tmp_path, files), "--cloud", cloud)
        with pytest.raises(SystemExit) as exit_info:
            cli.build_parser().parse_args(argv)
        assert exit_info.value.code == 2

    @pytest.mark.parametrize("value", ["novalue", "=x", "bad key=1"])
    def test_custom_config_format_checked_without_echo(
        self, tmp_path, files, value, capsys
    ):
        with pytest.raises(SystemExit) as exit_info:
            cli.build_parser().parse_args(
                _argv(tmp_path, files, "--custom-config", value)
            )
        assert exit_info.value.code == 2
        err = capsys.readouterr().err
        assert "KEY=VALUE" in err
        assert value not in err.split("error:")[1]

    def test_bad_log_level(self, tmp_path, files):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(
                _argv(tmp_path, files, "--log-level", "trace")
            )


class TestValidateInputs:
    @staticmethod
    def validate(tmp_path, files, *extra, **kwargs):
        argv = _argv(tmp_path, files, *extra, **kwargs)
        return cli.validate_inputs(cli.build_parser().parse_args(argv))

    def test_valid_inputs(self, tmp_path, files):
        inputs = self.validate(tmp_path, files, "-c", "use_ipv6=true")

        assert inputs.cloud == "ocpvirt"
        assert inputs.instances_name == "my-vms"
        assert inputs.cluster_conf == files["conf"]
        assert inputs.vm_conf == files["vm_conf"]
        assert inputs.cloud_cred == files["cred"]
        assert inputs.custom_config == {
            "ocpvirt_namespace": "ns-one",
            "use_ipv6": "true",
        }

    @pytest.mark.parametrize("option", ["--cluster-conf", "--vm-conf", "--cloud-cred"])
    def test_missing_input_file(self, tmp_path, files, option):
        argv = _replace(_argv(tmp_path, files), option, str(tmp_path / "none.yaml"))
        with pytest.raises(ValidationError, match=option):
            cli.validate_inputs(cli.build_parser().parse_args(argv))

    @pytest.mark.parametrize("name", ["", ".", "_x", "a b", "a/b", "x" * 64])
    def test_instances_name_rejected(self, tmp_path, files, name):
        argv = _replace(_argv(tmp_path, files), "--instances-name", name)
        with pytest.raises(ValidationError, match="--instances-name"):
            cli.validate_inputs(cli.build_parser().parse_args(argv))

    def test_ocpvirt_requires_namespace(self, tmp_path, files):
        with pytest.raises(ValidationError, match="ocpvirt_namespace"):
            self.validate(tmp_path, files, namespace=False)

    def test_ocpvirt_namespace_file_must_exist(self, tmp_path, files):
        with pytest.raises(ValidationError, match="not found"):
            self.validate(tmp_path, files, "-c", "ocpvirt_namespace=missing")

    @pytest.mark.parametrize(
        "namespace",
        ["../ns-one", "..", "a/b", "/etc/passwd", ".hidden", "ns one", "x" * 64],
    )
    def test_ocpvirt_namespace_traversal_rejected(self, tmp_path, files, namespace):
        outside = tmp_path / "ns-one.yaml"
        outside.write_text("{}")  # would be found by a naive os.path.join
        with pytest.raises(ValidationError, match="ocpvirt_namespace may only contain"):
            self.validate(
                tmp_path, files, "-c", f"ocpvirt_namespace={namespace}", namespace=False
            )


class TestSshOptions:
    PUB_KEY = "ssh-ed25519 AAAAplaceholder test@example.invalid"

    @staticmethod
    def key_pair(tmp_path):
        private = tmp_path / "id_test"
        private.write_text("private")
        Path(f"{private}.pub").write_text(TestSshOptions.PUB_KEY)
        return private

    def test_defaults(self, tmp_path, files):
        args = cli.build_parser().parse_args(_argv(tmp_path, files))
        assert args.ssh_private_key is None and args.ssh_pub_key is None
        assert args.strict_host_key_checking is False
        inputs = cli.validate_inputs(args)
        assert inputs.ssh_private_key is None and inputs.ssh_pub_key is None
        assert inputs.strict_host_key_checking is False

    def test_private_key_selects_the_public_key_next_to_it(self, tmp_path, files):
        private = self.key_pair(tmp_path)
        argv = _argv(
            tmp_path,
            files,
            "--ssh-private-key",
            str(private),
            "--strict-host-key-checking",
        )
        inputs = cli.validate_inputs(cli.build_parser().parse_args(argv))
        assert inputs.ssh_private_key == private
        assert inputs.ssh_pub_key == Path(f"{private}.pub")
        assert inputs.strict_host_key_checking is True

    def test_missing_private_key(self, tmp_path, files):
        argv = _argv(tmp_path, files, "--ssh-private-key", str(tmp_path / "none"))
        with pytest.raises(ValidationError, match="--ssh-private-key"):
            cli.validate_inputs(cli.build_parser().parse_args(argv))

    def test_missing_public_key(self, tmp_path, files):
        private = tmp_path / "id_test"
        private.write_text("private")
        argv = _argv(tmp_path, files, "--ssh-private-key", str(private))
        with pytest.raises(ValidationError, match="public key"):
            cli.validate_inputs(cli.build_parser().parse_args(argv))

    def test_public_key_is_authorized_in_the_vm_conf(self, tmp_path, files):
        private = self.key_pair(tmp_path)
        argv = _argv(tmp_path, files, "--ssh-private-key", str(private))
        assert cli.main(argv) == cli.EXIT_OK
        prepared = FakeRunner.instances[0].prepared
        assert prepared.ssh_pub_key == self.PUB_KEY
        setup = yaml.safe_load(prepared.vm_conf["instance"]["setup"])
        users = {user["name"]: user for user in setup["users"]}
        assert self.PUB_KEY in users["cephuser"]["ssh-authorized-keys"]
        assert self.PUB_KEY in users["root"]["ssh-authorized-keys"]

    def test_vm_conf_is_untouched_without_ssh_options(self, tmp_path, files):
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_OK
        prepared = FakeRunner.instances[0].prepared
        assert prepared.ssh_pub_key is None
        assert prepared.vm_conf == VM_CONF

    def test_cluster_vm_conf_copy_is_written_to_the_run_dir(self, tmp_path, files):
        private = self.key_pair(tmp_path)
        cluster_vm_conf = tmp_path / "cluster-vm.yaml"
        cluster_vm_conf.write_text(yaml.safe_dump(VM_CONF))
        conf = yaml.safe_load(files["conf"].read_text())
        conf["globals"][0]["ceph-cluster"]["vm-conf"] = str(cluster_vm_conf)
        files["conf"].write_text(yaml.safe_dump(conf))
        argv = _argv(tmp_path, files, "--ssh-private-key", str(private))
        assert cli.main(argv) == cli.EXIT_OK
        copy = FakeRunner.instances[0].prepared.conf["globals"][0]["ceph-cluster"][
            "vm-conf"
        ]
        assert Path(copy).parent == tmp_path / "logs"
        assert stat.S_IMODE(Path(copy).stat().st_mode) == 0o600
        assert self.PUB_KEY in Path(copy).read_text()
        assert self.PUB_KEY not in cluster_vm_conf.read_text()


class TestMain:
    def test_runs_provisioner_with_prepared_data(self, tmp_path, files):
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_OK

        runner = FakeRunner.instances[0]
        assert runner.inputs.cloud == "ocpvirt"
        assert runner.prepared.conf["globals"][0]["ceph-cluster"]["name"] == "ceph"
        assert runner.prepared.vm_conf == VM_CONF
        assert runner.prepared.cloud_cred == {}
        assert runner.run_dir == tmp_path / "logs"
        assert len(runner.run_id) == 6
        log_file = tmp_path / "logs" / log.LOG_FILE_NAME
        assert f"Run id: {runner.run_id}" in log_file.read_text()

    def test_run_dir_and_log_file_are_private(self, tmp_path, files):
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_OK
        logs = tmp_path / "logs"
        assert stat.S_IMODE(logs.stat().st_mode) == 0o700
        assert stat.S_IMODE((logs / log.LOG_FILE_NAME).stat().st_mode) == 0o600

    def test_disable_console_log_keeps_stderr_empty(self, tmp_path, files, capsys):
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_OK
        assert capsys.readouterr().err == ""

    def test_log_level_filters_records(self, tmp_path, files):
        argv = _argv(tmp_path, files, "--log-level", "error")
        assert cli.main(argv) == cli.EXIT_OK
        assert "Run id:" not in (tmp_path / "logs" / log.LOG_FILE_NAME).read_text()

    def test_provisioner_failure_exit_code_is_returned(self, tmp_path, files):
        FakeRunner.result = 1
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_FAILURE

    def test_provisioner_validation_error_returns_2(self, tmp_path, files, capsys):
        FakeRunner.error = ValidationError("Bad credentials.")
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_USAGE
        assert "Bad credentials." in capsys.readouterr().err

    def test_provisioner_ceph_deploy_error_returns_1(self, tmp_path, files):
        FakeRunner.error = NodeError("boom")
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_FAILURE
        assert "boom" in (tmp_path / "logs" / log.LOG_FILE_NAME).read_text()

    def test_unexpected_exception_returns_1_with_generic_message(
        self, tmp_path, files, capsys
    ):
        FakeRunner.error = RuntimeError("token=hunter2-secret leaked")
        argv = _argv(tmp_path, files, "--log-level", "debug")
        assert cli.main(argv) == cli.EXIT_FAILURE

        err = capsys.readouterr().err
        assert "failed unexpectedly" in err and "ceph-deploy.log" in err
        assert "Traceback" not in err
        assert "hunter2-secret" not in err
        log_text = (tmp_path / "logs" / log.LOG_FILE_NAME).read_text()
        assert "RuntimeError" in log_text
        assert "hunter2-secret" not in log_text

    def test_keyboard_interrupt_returns_130(self, tmp_path, files, capsys):
        FakeRunner.error = KeyboardInterrupt()
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_INTERRUPTED
        err = capsys.readouterr().err
        assert "Interrupted" in err and "NOT deleted" in err

    def test_usage_error_returns_2_and_message_on_stderr(self, tmp_path, files, capsys):
        argv = _replace(
            _argv(tmp_path, files), "--cluster-conf", str(tmp_path / "none.yaml")
        )
        assert cli.main(argv) == cli.EXIT_USAGE
        assert "--cluster-conf" in capsys.readouterr().err
        assert not (tmp_path / "logs").exists()

    def test_argparse_error_returns_2(self, capsys):
        assert cli.main(["--cloud", "aws"]) == cli.EXIT_USAGE
        assert "usage:" in capsys.readouterr().err

    def test_help_returns_0(self, capsys):
        assert cli.main(["--help"]) == cli.EXIT_OK
        assert "--cluster-conf" in capsys.readouterr().out

    def test_invalid_cluster_conf_returns_2_and_logs(self, tmp_path, files, capsys):
        files["conf"].write_text("globals: []\n")
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_USAGE
        assert "globals" in capsys.readouterr().err

    def test_invalid_utf8_cluster_conf_is_a_usage_error(self, tmp_path, files, capsys):
        files["conf"].write_bytes(b"globals: \xff\xfe\n")
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_USAGE
        assert "--cluster-conf" in capsys.readouterr().err

    def test_invalid_vm_conf_is_a_usage_error(self, tmp_path, files, capsys):
        files["vm_conf"].write_text("instance: {}\n")
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_USAGE
        assert "create section" in capsys.readouterr().err

    def test_secrets_in_inputs_do_not_reach_output_or_log(
        self, tmp_path, files, capsys
    ):
        files["cred"].write_text("password: [unclosed-secret\n")
        assert cli.main(_argv(tmp_path, files)) == cli.EXIT_USAGE
        assert "unclosed-secret" not in capsys.readouterr().err
        log_text = (tmp_path / "logs" / log.LOG_FILE_NAME).read_text()
        assert "unclosed-secret" not in log_text

    def test_unreadable_log_dir_fails_before_validation(self, tmp_path, files, capsys):
        blocker = tmp_path / "blocker"
        blocker.write_text("")
        argv = _replace(_argv(tmp_path, files), "--log-dir", str(blocker / "logs"))
        assert cli.main(argv) == cli.EXIT_FAILURE
        assert "log directory" in capsys.readouterr().err

    def test_shipped_vm_conf_is_accepted(self, tmp_path, files):
        vm_conf = Path(__file__).resolve().parents[1] / "conf/vm/ocpvirt"
        argv = _replace(
            _argv(tmp_path, files),
            "--vm-conf",
            str(vm_conf / "rhel-9-latest.yaml"),
        )
        assert cli.main(argv) == cli.EXIT_OK
