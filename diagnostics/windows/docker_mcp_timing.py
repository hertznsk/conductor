# /// script
# requires-python = ">=3.13"
# ///
# How to run: use the product test environment and pass pytest arguments.
"""Measure Docker MCP phase boundaries without replacing their behavior."""

import functools
import json
import sys
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterator

import pytest

from conductor.execution.docker import DockerRunnerBackend
from conductor.mcp.manager import MCPManager


class PhaseTiming:
    @pytest.fixture(autouse=True)
    def timing(
        self, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
    ) -> Iterator[None]:
        readings: dict[str, list[float]] = defaultdict(list)

        def timed[**P, R](
            name: str, original: Callable[P, Awaitable[R]]
        ) -> Callable[P, Awaitable[R]]:
            @functools.wraps(original)
            async def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
                start = time.perf_counter()
                try:
                    return await original(*args, **kwargs)
                finally:
                    readings[name].append(round(time.perf_counter() - start, 6))

            return wrapped

        for owner, name in (
            (DockerRunnerBackend, "prepare_run"),
            (DockerRunnerBackend, "open_mcp_stdio"),
            (MCPManager, "connect_server"),
            (MCPManager, "call_tool_structured"),
            (MCPManager, "close"),
            (DockerRunnerBackend, "_cleanup_container"),
            (DockerRunnerBackend, "finalize_run"),
        ):
            monkeypatch.setattr(owner, name, timed(name, getattr(owner, name)))
        yield
        print("DOCKER_MCP_PHASES", request.node.nodeid, json.dumps(readings, sort_keys=True))


if __name__ == "__main__":
    raise SystemExit(pytest.main(sys.argv[1:], plugins=[PhaseTiming()]))
