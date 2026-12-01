"""Fail closed unless Windows partitions reproduce the ordinary test inventory."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from coverage import Coverage, CoverageData


def load(directory: Path, name: str):
    return json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def verify_inventory(root: Path) -> int:
    reference = root / "reference"
    expected = load(reference, "full.main")
    skips = load(reference, "collection-skips")
    require(bool(expected) and len(expected) == len(set(expected)), "Invalid reference inventory")
    require(load(reference, "execution")["exit"] == 0, "Reference collection failed")
    assigned: list[str] = []
    for arm in ("a", "b"):
        directory = root / arm
        for worker in ("gw0", "gw1"):
            require(
                load(directory, f"full.{worker}") == expected,
                f"{arm}/{worker}: full selection differs",
            )
        selected = load(directory, "assigned.gw0")
        require(
            bool(selected) and load(directory, "assigned.gw1") == selected,
            f"{arm}: xdist disagreement",
        )
        require(load(directory, "collection-skips") == skips, f"{arm}: collection skips differ")
        run = load(directory, "execution")
        require(run["exit"] == 0, f"{arm}: pytest did not finish successfully")
        reports: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
        for node, phase, outcome in run["phases"]:
            reports[node][phase, outcome] += 1
        require(set(reports) == set(selected), f"{arm}: outcomes do not cover the assignment")
        for node, phases in reports.items():
            good = (
                Counter({("setup", "passed"): 1, ("call", "passed"): 1, ("teardown", "passed"): 1}),
                Counter(
                    {("setup", "passed"): 1, ("call", "skipped"): 1, ("teardown", "passed"): 1}
                ),
                Counter({("setup", "skipped"): 1, ("teardown", "passed"): 1}),
            )
            require(phases in good, f"{arm}: incomplete or duplicate outcome for {node}")
        assigned.extend(selected)
        print(f"Verified shard {arm}: {len(selected)} items")
    require(Counter(assigned) == Counter(expected), "Shard assignments overlap or omit items")
    print(f"Verified exact inventory: {len(expected)} items and {len(skips)} collection skips")
    return len(expected)


def source_root(file: Path, canonical: Path) -> Path:
    for parent in file.parents:
        if parent.name == "conductor" and parent.parent.name == "src":
            require(
                (canonical / file.relative_to(parent)).is_file(),
                f"Measured source not found in this checkout: {file}",
            )
            return parent
    raise SystemExit(f"Measured source does not belong to src/conductor: {file}")


def combine(root: Path) -> None:
    canonical = (Path.cwd() / "src" / "conductor").resolve()
    files = [root / arm / "coverage.data" for arm in ("a", "b")]
    roots: set[str] = set()
    for path in files:
        require(path.is_file() and path.stat().st_size > 0, f"Missing coverage: {path}")
        data = CoverageData(basename=str(path))
        data.read()
        measured = data.measured_files()
        require(bool(measured), f"Empty coverage database: {path}")
        roots.update(str(source_root(Path(file), canonical)) for file in measured)
    coverage = Coverage(data_file=str(root / "coverage.data"), source=[str(canonical)])
    coverage.set_option("paths", {"conductor": [str(canonical), *sorted(roots - {str(canonical)})]})
    coverage.combine(data_paths=[str(path) for path in files], strict=True, keep=True)
    expected_files = coverage.get_data().measured_files()
    require(bool(expected_files), "Merged coverage is empty")
    for file in expected_files:
        require(Path(file).resolve().is_relative_to(canonical), f"Unmapped coverage file: {file}")
    coverage.save()
    coverage.xml_report(outfile=str(root / "coverage.xml"))
    coverage.report(show_missing=True)


if __name__ == "__main__":
    evidence = Path(sys.argv[1]).resolve()
    verify_inventory(evidence)
    combine(evidence)
