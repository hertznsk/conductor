"""Split the normally selected Windows suite only after collection."""

import json
from pathlib import Path
from typing import Final, Protocol

import pytest

# These directories account for close to half the phase time in three profiles.
SHARD_A: Final = frozenset(
    {
        "test_engine",
        "test_fleet",
        "test_integration",
        "test_mcp",
        "test_plugins",
        "test_telemetry",
    }
)


class Gateway(Protocol):
    id: str


class Worker(Protocol):
    gateway: Gateway


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("Windows suite partition")
    group.addoption("--windows-split", choices=("a", "b", "reference"))
    group.addoption("--windows-evidence", type=Path)


def pytest_configure(config: pytest.Config) -> None:
    if config.rootpath != Path.cwd() or config.inipath != config.rootpath / "pyproject.toml":
        raise pytest.UsageError("Windows partition must use the product checkout's pyproject.toml")
    split = config.getoption("windows_split")
    root = config.getoption("windows_evidence")
    if not isinstance(split, str) or not isinstance(root, Path):
        raise pytest.UsageError(
            "Windows partition requires both --windows-split and --windows-evidence"
        )
    root.mkdir(parents=True, exist_ok=True)
    worker = getattr(config, "workerinput", {}).get("workerid")
    config.pluginmanager.register(Partition(split, root, worker), "windows-suite-evidence")


class Partition:
    """Emit the collection, the xdist assignment and the terminal test reports."""

    def __init__(self, split: str, root: Path, worker: str | None) -> None:
        self.split = split
        self.root = root
        self.worker = worker
        self.skipped_modules: set[str] = set()
        self.completed: list[tuple[str, str | None, str]] = []

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, config: pytest.Config, items: list[pytest.Item]):
        result = yield
        name = f"full.{self.worker or 'main'}.json"
        (self.root / name).write_text(json.dumps([item.nodeid for item in items]), encoding="utf-8")
        if self.split != "reference":
            keep, drop = [], []
            for item in items:
                parts = item.nodeid.partition("::")[0].replace("\\", "/").split("/")
                in_a = len(parts) > 2 and parts[1] in SHARD_A
                (keep if in_a == (self.split == "a") else drop).append(item)
            items[:] = keep
            config.hook.pytest_deselected(items=drop)
        return result

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node: Worker, ids: list[str]) -> None:
        (self.root / f"assigned.{node.gateway.id}.json").write_text(
            json.dumps(ids), encoding="utf-8"
        )

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if self.worker is None and report.skipped:
            self.skipped_modules.add(report.nodeid)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if self.worker is None:
            self.completed.append((report.nodeid, report.when, report.outcome))

    def pytest_sessionfinish(self, exitstatus: int) -> None:
        if self.worker is None:
            (self.root / "collection-skips.json").write_text(
                json.dumps(sorted(self.skipped_modules)), encoding="utf-8"
            )
            (self.root / "execution.json").write_text(
                json.dumps({"exit": int(exitstatus), "phases": self.completed}), encoding="utf-8"
            )
