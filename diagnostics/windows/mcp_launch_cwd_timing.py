# /// script
# requires-python = ">=3.13"
# ///
# How to run: use the product test environment and pass pytest arguments.
"""Time real stdio and detached-launch phases of the MCP cwd tests."""

import functools
import json
import sys
import time
from collections.abc import Awaitable, Callable, Iterator

import pytest


class CwdTiming:
    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_call(self, item: pytest.Item) -> Iterator[None]:
        if not isinstance(item, pytest.Function):
            return (yield)
        readings: dict[str, float] = {}

        def timed[**P, R](
            name: str, original: Callable[P, Awaitable[R]]
        ) -> Callable[P, Awaitable[R]]:
            @functools.wraps(original)
            async def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
                start = time.perf_counter()
                try:
                    return await original(*args, **kwargs)
                finally:
                    readings[name] = round(time.perf_counter() - start, 6)

            return wrapped

        module = item.module
        assert module is not None
        cleanup = module._cleanup_run

        def timed_cleanup(run_id: str) -> None:
            start = time.perf_counter()
            try:
                cleanup(run_id)
            finally:
                readings["cleanup"] = round(time.perf_counter() - start, 6)

        with pytest.MonkeyPatch.context() as patch:
            for owner, attr, label in (
                (module, "_launch_wait_smoke_and_get_run_id", "launch_and_stdio_close"),
                (module, "_wait_for_root_workflow_started", "wait_for_event"),
                (module.ClientSession, "initialize", "initialize"),
                (module.ClientSession, "call_tool", "call_tool"),
            ):
                patch.setattr(owner, attr, timed(label, getattr(owner, attr)))
            patch.setattr(module, "_cleanup_run", timed_cleanup)
            try:
                return (yield)
            finally:
                print("MCP_CWD_PHASES", item.nodeid, json.dumps(readings, sort_keys=True))


if __name__ == "__main__":
    raise SystemExit(pytest.main(sys.argv[1:], plugins=[CwdTiming()]))
