"""Tests for ceph_deploy.providers.common."""

import time

import pytest

from ceph_deploy.core.exceptions import NodeError
from ceph_deploy.providers.common import (
    generate_node_name,
    retry,
    run_in_batches,
)


class TestGenerateNodeName:
    def test_basic_parts(self):
        name = generate_node_name("ceph", "mytest", "ABC123", "node1", ["mon"])
        assert name == "ceph-mytest-ABC123-node1"

    def test_installer_role_suffix(self):
        name = generate_node_name("ceph", None, "RUN1", "node1", ["installer"])
        assert name.endswith("installer")
        assert "installer" in name

    def test_pool_role_suffix(self):
        name = generate_node_name("ceph", None, "RUN1", "node1", ["pool"])
        assert name.endswith("pool")

    def test_non_installer_non_pool_no_suffix(self):
        name = generate_node_name("ceph", None, "RUN1", "node1", ["mon"])
        # name ends with node key, no extra role suffix
        assert name == "ceph-RUN1-node1"

    def test_no_instances_name(self):
        name = generate_node_name("ceph", None, "ABC123", "node1", ["osd"])
        assert name == "ceph-ABC123-node1"

    def test_instances_name_included(self):
        name = generate_node_name("ceph", "ci", "ABC123", "node1", ["osd"])
        assert "ci" in name
        assert name == "ceph-ci-ABC123-node1"

    def test_deterministic(self):
        a = generate_node_name("ceph", "test", "RUN1", "node1", ["mon"])
        b = generate_node_name("ceph", "test", "RUN1", "node1", ["mon"])
        assert a == b

    def test_unsafe_chars_sanitized(self):
        name = generate_node_name("my_cluster", "test.user", "R1", "node1", ["mon"])
        assert "_" not in name
        assert "." not in name

    def test_long_name_logs_warning(self, caplog):
        import logging

        with caplog.at_level(logging.WARNING, logger="ceph_deploy.providers.common"):
            name = generate_node_name("a" * 20, "b" * 20, "c" * 10, "node1", ["mon"])
        assert len(name) > 48
        assert any(
            "WARNING" in r.message or "exceed" in r.message.lower()
            for r in caplog.records
        )

    def test_empty_instances_name_omitted(self):
        name = generate_node_name("ceph", "", "RUN1", "node1", ["mon"])
        # Empty instances_name is treated as falsy
        assert "RUN1" in name
        # No double hyphen from empty string
        assert "--" not in name

    def test_role_object_without_iter(self):
        """When role has no __iter__, no suffix is added."""
        name = generate_node_name("ceph", None, "R1", "node1", object())
        assert name == "ceph-R1-node1"


class _RetryError(Exception):
    pass


class _OtherError(Exception):
    pass


class TestRetry:
    def test_success_on_first_try(self):
        calls = []

        @retry((_RetryError,), tries=3, delay=0)
        def fn():
            calls.append(1)
            return "ok"

        assert fn() == "ok"
        assert len(calls) == 1

    def test_succeeds_after_one_failure(self):
        calls = []

        @retry((_RetryError,), tries=3, delay=0.001)
        def fn():
            calls.append(1)
            if len(calls) < 2:
                raise _RetryError("transient")
            return "recovered"

        assert fn() == "recovered"
        assert len(calls) == 2

    def test_exhausts_tries_and_re_raises(self):
        @retry((_RetryError,), tries=3, delay=0.001)
        def fn():
            raise _RetryError("persistent")

        with pytest.raises(_RetryError, match="persistent"):
            fn()

    def test_non_listed_exception_not_retried(self):
        calls = []

        @retry((_RetryError,), tries=5, delay=0.001)
        def fn():
            calls.append(1)
            raise _OtherError("not retried")

        with pytest.raises(_OtherError):
            fn()
        assert len(calls) == 1  # only one attempt

    def test_keyboard_interrupt_propagates(self):
        @retry((_RetryError,), tries=5, delay=0.001)
        def fn():
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            fn()

    def test_system_exit_propagates(self):
        @retry((_RetryError,), tries=5, delay=0.001)
        def fn():
            raise SystemExit(1)

        with pytest.raises(SystemExit):
            fn()

    def test_delay_injectable_via_sleep_fn(self):
        """sleep_fn is called with the correct delay between retries."""
        sleep_calls = []

        @retry(
            (_RetryError,), tries=3, delay=10, backoff=2, sleep_fn=sleep_calls.append
        )
        def fn():
            raise _RetryError("boom")

        with pytest.raises(_RetryError):
            fn()

        # tries=3: 2 retries → sleep called twice with 10, then 20
        assert sleep_calls == [10, 20]

    def test_no_sleep_on_last_attempt(self):
        """When only 1 try remains, no sleep before the final call."""
        sleep_calls = []

        @retry((_RetryError,), tries=2, delay=5, sleep_fn=sleep_calls.append)
        def fn():
            raise _RetryError("boom")

        with pytest.raises(_RetryError):
            fn()
        # tries=2: 1 retry → sleep called once with 5
        assert sleep_calls == [5]

    def test_wraps_preserves_name(self):
        @retry((_RetryError,), tries=2, delay=0)
        def my_function():
            pass

        assert my_function.__name__ == "my_function"

    def test_tuple_of_exceptions(self):
        """retry works with a tuple of exception types."""

        class _E1(Exception):
            pass

        class _E2(Exception):
            pass

        calls = []

        @retry((_E1, _E2), tries=3, delay=0.001)
        def fn():
            calls.append(1)
            if len(calls) == 1:
                raise _E1("first")
            if len(calls) == 2:
                raise _E2("second")
            return "ok"

        assert fn() == "ok"
        assert len(calls) == 3


class TestRunInBatches:
    def test_empty_list_returns_empty(self):
        assert run_in_batches([], 4, lambda x: x) == []

    def test_single_batch(self):
        results = run_in_batches([1, 2, 3], 10, lambda x: x * 2)
        assert results == [2, 4, 6]

    def test_multiple_batches(self):
        """Results come back in original order across multiple batches."""
        results = run_in_batches(list(range(10)), 3, lambda x: x * 10)
        assert results == [i * 10 for i in range(10)]

    def test_batch_size_one(self):
        results = run_in_batches([10, 20, 30], 1, lambda x: x + 1)
        assert results == [11, 21, 31]

    def test_batch_size_equals_list_length(self):
        results = run_in_batches([1, 2, 3], 3, lambda x: x)
        assert results == [1, 2, 3]

    def test_invalid_batch_size_zero(self):
        with pytest.raises(ValueError, match="batch_size"):
            run_in_batches([1], 0, lambda x: x)

    def test_invalid_batch_size_negative(self):
        with pytest.raises(ValueError, match="batch_size"):
            run_in_batches([1], -1, lambda x: x)

    def test_invalid_batch_size_float(self):
        with pytest.raises(ValueError, match="batch_size"):
            run_in_batches([1], 1.5, lambda x: x)  # type: ignore[arg-type]

    def test_invalid_batch_size_bool(self):
        # bool is a subclass of int in Python; True == 1 would be valid but
        # passing a bool is confusing; it is rejected.
        with pytest.raises(ValueError, match="batch_size"):
            run_in_batches([1], True, lambda x: x)  # type: ignore[arg-type]

    def test_single_worker_error_raises_node_error(self):
        def boom(x):
            raise RuntimeError("oops")

        with pytest.raises(NodeError, match="oops"):
            run_in_batches([1], 4, boom)

    def test_multiple_errors_aggregated(self):
        def boom(x):
            raise ValueError(f"bad: {x}")

        with pytest.raises(NodeError) as exc_info:
            run_in_batches([1, 2, 3], 10, boom)
        msg = str(exc_info.value)
        # All three failures reported in one NodeError
        assert "3 worker" in msg or "worker" in msg

    def test_errors_across_batches_all_reported(self):
        """Errors in later batches are reported alongside earlier ones."""

        def fail_even(x):
            if x % 2 == 0:
                raise ValueError(f"even: {x}")
            return x

        with pytest.raises(NodeError) as exc_info:
            run_in_batches([1, 2, 3, 4], 2, fail_even)
        msg = str(exc_info.value)
        assert "2" in msg  # error from first batch
        assert "4" in msg  # error from second batch

    def test_ordering_preserved_across_batches(self):
        """Non-failing results come back in original order."""
        order_tracker = []
        lock = __import__("threading").Lock()

        def track(x):
            # Introduce some jitter so tasks don't finish in input order
            if x % 3 == 0:
                time.sleep(0.01)
            with lock:
                order_tracker.append(x)
            return x * 2

        results = run_in_batches(list(range(9)), 3, track)
        assert results == [i * 2 for i in range(9)]

    def test_keyboard_interrupt_propagates(self):
        def raise_ki(x):
            raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            run_in_batches([1], 4, raise_ki)
