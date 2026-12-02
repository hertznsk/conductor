"""Reproduce a busy pytest worker temp directory in the picker benchmark."""

from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def _seed_worker_temp(tmp_path_factory: pytest.TempPathFactory) -> None:
    root = tmp_path_factory.getbasetemp()
    for index in range(1500):
        (root / f"prior-test-{index:04}").mkdir()


@pytest.fixture(autouse=True)
def _seed_before_picker(
    _seed_worker_temp: None, tmp_path_factory: pytest.TempPathFactory, tmp_path: Path
) -> None:
    # The unisolated picker reads precisely the seeded parent, not another temp root.
    assert tmp_path.parent == tmp_path_factory.getbasetemp()
