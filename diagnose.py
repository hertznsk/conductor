#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
# ─── How to run ───
# python3 -IB diagnose.py (D from run.sh, only after failed kind pytest)
"""Print only fixed diagnostic metadata, never raw pytest output."""

from __future__ import annotations

import os
import re
import runpy
import stat
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Final

ROOT: Final = Path(os.environ["D"])
LIMIT: Final = 1048576
MODULE: Final = "tests.test_execution.test_kubernetes_integration"
FILES: Final = (
    "tests/conftest.py",
    "tests/test_execution/test_kubernetes_integration.py",
    "tests/test_execution/kubernetes_kind.py",
    "tests/test_execution/kubernetes_images.py",
    "tests/test_execution/kubernetes_access.py",
    "tests/test_execution/kubernetes_volumes.py",
    "tests/test_execution/kubernetes_stream_cases.py",
    "tests/test_execution/kubernetes_workspace_cases.py",
    "tests/test_execution/kubernetes_cli.py",
    "src/conductor/engine/kubernetes_api.py",
    "src/conductor/execution/kubernetes.py",
    "src/conductor/execution/kubernetes_stream.py",
)
EXCEPTIONS: Final = (
    "KindSafetyError",
    "AssertionError",
    "TimeoutExpired",
    "TimeoutError",
    "ReadTimeout",
    "ConnectTimeout",
    "ConnectionError",
    "ConnectError",
    "PermissionError",
    "FileNotFoundError",
    "CalledProcessError",
    "ServerError",
    "HTTPStatusError",
    "RuntimeError",
    "ValueError",
    "KeyError",
    "IndexError",
    "ValidationError",
    "ImportError",
    "ModuleNotFoundError",
    "OSError",
    "ExceptionGroup",
    "ReadError",
    "BadZipFile",
    "TypeError",
    "KeyboardInterrupt",
)
HINTS: Final = (
    ("timeout", r"timed out|timeout(?!\s*=)|deadline exceeded"),
    ("permission", r"permission denied|permissionerror|forbidden|access denied"),
    ("network", r"connection refused|connection reset|connecterror|name resolution"),
    ("image-pull", r"imagepullbackoff|errimagepull|failed to pull|manifest unknown"),
    ("docker-build", r"docker['\"]?,?\s+['\"]?build\b|_run\(build,|failed to solve"),
    ("wheel-build", r"uv['\"]?,?\s+['\"]?build\b|candidate wheel"),
    ("image-load", r"load['\"]?,?\s+['\"]?docker-image"),
    ("provisioning", r"create['\"]?,?\s+['\"]?cluster|_create_network"),
    ("api", r"kr8s\.|call_api\(|httpstatuserror|servererror|_kube_api\("),
    ("ownership", r"ownership verification|identity mismatch|native architecture"),
    ("assertion", r"assertionerror|^E\s+assert\b"),
    ("setup", r"failed on setup|error at setup"),
)


def report() -> ET.Element | None:
    """Reject oversized or non-UTF-8 input and declarations before XML parsing."""
    path = ROOT / "kind.xml"
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
        return None
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT or b"<!" in raw or b"\0" in raw:
        return None
    return ET.fromstring(raw.decode("utf-8-sig"))


def describe(text: str) -> str:
    """Map untrusted evidence to a closed vocabulary and bounded source locations."""
    error = next(
        (name for name in EXCEPTIONS if re.search(rf"\b{name}\b", text)), "unknown"
    )
    hints = [
        label
        for label, pattern in HINTS
        if re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    ]
    frames: list[str] = []
    prefix = f"{Path.cwd()}/"
    for line in text.splitlines():
        path, _, rest = line.strip().removeprefix(prefix).partition(":")
        number = rest.partition(":")[0]
        if path in FILES and re.fullmatch(r"[1-9][0-9]{0,3}", number):
            frame = f"{Path(path).name}:{number}"
            if frame not in frames:
                frames.append(frame)
    # Keep fixture callers as well as the shared command runner at the traceback tail.
    callers = [
        frame
        for frame in frames
        if frame.startswith(("kubernetes_kind.py:", "kubernetes_images.py:"))
    ]
    selected = set(callers[:4] + frames[:1] + frames[-2:])
    locations = ",".join(frame for frame in frames if frame in selected)
    return f"exception={error} hints={','.join(hints) or 'unknown'} frames={locations or 'none'}"


def main() -> None:
    """Count distinct trusted nodes and show the first example of each phase."""
    gate: dict[str, tuple[str, ...]] = runpy.run_path(
        str(Path(__file__).with_name("gate.py"))
    )
    trusted = gate["KIND"]
    try:
        root = report()
    except (OSError, UnicodeError, ET.ParseError, LookupError):
        root = None
    failed: set[str] = set()
    examples: dict[str, str] = {}
    if root is not None:
        for case in root.iter("testcase"):
            name = case.get("name", "")
            if case.get("classname") != MODULE or name not in trusted:
                continue
            for outcome in case:
                if outcome.tag not in ("failure", "error"):
                    continue
                message = outcome.get("message", "")
                phase = "call" if outcome.tag == "failure" else "unknown"
                for stage in ("setup", "teardown"):
                    if message.startswith(f"failed on {stage} "):
                        phase = stage
                failed.add(name)
                if phase not in examples:
                    text = f"{message}\n{outcome.text or ''}"
                    examples[phase] = f"node={name} {describe(text)}"
    if failed:
        print(f"kind failed_nodes={len(failed)}")
        for phase, detail in examples.items():
            print(f"kind phase={phase} {detail}")
        return
    print("kind report=unavailable" if root is None else "kind failed_nodes=0")
    with (ROOT / "kind.log").open("rb") as stream:
        _ = stream.seek(max(0, os.fstat(stream.fileno()).st_size - LIMIT))
        tail = stream.read(LIMIT).decode("utf-8", "replace")
        print(f"kind phase=unknown {describe(tail)}")


if __name__ == "__main__":
    main()
