"""Stream phase totals from the xdist controller, even on a partial run."""

import json
import sys
import time
from collections import defaultdict
from collections.abc import Generator
from typing import Final, Protocol

import pytest

INTERVAL: Final = 20.0
MAX_FILES_PER_LINE: Final = 16


class Gateway(Protocol):
    id: str


class Worker(Protocol):
    gateway: Gateway


class Profile:
    """Track only received reports, without changing worker setup or scheduling."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.next_flush = self.started + INTERVAL
        self.pending: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
        self.phases = {"setup": 0, "call": 1, "teardown": 2}
        self.output_closed = False

    def emit(self, event: str, *fields: str | int | list[list[str | float]]) -> None:
        if self.output_closed:
            return
        try:
            print(
                "\nWINDOWS_PYTEST_PROFILE "
                + json.dumps([event, round(time.monotonic() - self.started, 3), *fields]),
                flush=True,
                file=sys.__stdout__,
            )
        except (OSError, ValueError):
            # Missing pytest-return means incomplete evidence; don't change the suite exit.
            self.output_closed = True

    def flush(self) -> None:
        batch = [
            [worker, path, *[round(value, 6) for value in totals]]
            for (worker, path), totals in sorted(self.pending.items())
        ]
        for offset in range(0, len(batch), MAX_FILES_PER_LINE):
            self.emit("phases", batch[offset : offset + MAX_FILES_PER_LINE])
        self.pending.clear()
        self.next_flush = time.monotonic() + INTERVAL

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        # xdist's worker includes worker_id in the serialized report.
        worker = getattr(report, "worker_id", None)
        if not isinstance(worker, str) or report.when not in self.phases:
            return
        path = report.nodeid.partition("::")[0]
        row = self.pending[worker, path]
        row[self.phases[report.when]] += report.duration
        row[3] += report.when == "teardown"
        if time.monotonic() >= self.next_flush:
            self.flush()

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodeready(self, node: Worker) -> None:
        self.emit("node-ready", node.gateway.id)

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node: Worker, ids: list[str]) -> None:
        self.emit("collected", node.gateway.id, len(ids))

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: Worker) -> None:
        self.flush()
        self.emit("node-down-event", node.gateway.id)

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_sessionfinish(self, exitstatus: int) -> Generator[None, list[None], list[None]]:
        self.flush()
        self.emit("sessionfinish-start", int(exitstatus))
        outcome = yield
        self.emit("sessionfinish-end", int(exitstatus))
        return outcome


if __name__ == "__main__":
    profile = Profile()
    profile.emit("start")
    status = pytest.main(sys.argv[1:], plugins=[profile])
    profile.emit("pytest-return", int(status))
    sys.exit(status)
