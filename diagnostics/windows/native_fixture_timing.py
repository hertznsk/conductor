"""Measure the unmodified native Windows fixture, without changing its assertions."""

import hashlib
import json
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Generator
from time import perf_counter_ns
from typing import Any
from unittest.mock import patch

import pytest


class FixtureTiming:
    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.nanoseconds: Counter[str] = Counter()

    def track[**P, R](self, name: str, func: Callable[P, R]) -> Callable[P, R]:
        def timed(*args: P.args, **kwargs: P.kwargs) -> R:
            start = perf_counter_ns()
            try:
                return func(*args, **kwargs)
            finally:
                self.calls[name] += 1
                self.nanoseconds[name] += perf_counter_ns() - start

        return timed

    @pytest.hookimpl(wrapper=True)
    def pytest_fixture_setup(self, fixturedef: pytest.FixtureDef[Any]) -> Generator[None, Any, Any]:
        module = fixturedef.func.__module__.rsplit(".", 1)[-1]
        if fixturedef.argname != "native" or module != "test_local_windows_launch":
            return (yield)

        with (
            patch.object(shutil, "copyfile", self.track("copy_file", shutil.copyfile)),
            patch.object(hashlib, "file_digest", self.track("hash_file", hashlib.file_digest)),
            patch.object(subprocess, "run", self.track("bootstrap", subprocess.run)),
        ):
            start = perf_counter_ns()
            try:
                return (yield)
            finally:
                self.calls["fixture"] += 1
                self.nanoseconds["fixture"] += perf_counter_ns() - start


if __name__ == "__main__":
    observer = FixtureTiming()
    status = pytest.main(sys.argv[1:], plugins=[observer])
    seconds = {name: ns / 1e9 for name, ns in observer.nanoseconds.items()}
    print("NATIVE_FIXTURE_TIMING", json.dumps([observer.calls, seconds]), flush=True)
    if status == 0 and not observer.calls["fixture"]:
        raise SystemExit("Native fixture was not measured")
    raise SystemExit(status)
