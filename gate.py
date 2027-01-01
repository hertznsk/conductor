#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
# ─── How to run ───
# python3 -IB gate.py kind|docker (D from run.sh)
# python3 -IB gate.py verify FILE SHA256 (downloaded kind XML)
from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Final

KIND: Final = (
    "test_stream_identity",
    "test_stream_bulk_then_early",
    *(f"test_stream_literal_status[{v}]" for v in (0, 42, 125, 126, 127, -15)),
    *(f"test_stream_refusal[{v}]" for v in ("cwd", "env", "missing", "interpreter", "version")),
    "test_stream_unusable_install[mode]",
    "test_stream_unusable_install[uid]",
    "test_stream_interruption",
    "test_backend_protocol_completed",
    "test_backend_protocol_disconnect",
    "test_backend_protocol_bad_init",
    "test_cancel_uid_external",
    "test_cancel_uid_timeout",
    "test_placement_rwo",
    "test_placement_rwx",
    "test_rbac_denied[no_pvc_create]",
    "test_rbac_denied[no_exec]",
    *(f"test_retain_marker[{v}]" for v in ("lost", "replaced", "active", "consumer")),
    "test_cli_shared",
    "test_cli_resume",
    "test_cli_refuse",
)
DOCKER: Final = (
    "test_spike2_non_root_writability_matrix_and_staging_mode",
    "test_e2e_staging_image_without_command_defaults",
    "test_oci_docker_step_uses_working_dir_created_by_setup",
)


def require(ok: bool, reason: str) -> None:
    if not ok:
        print(f"::error::JUnit rejected: {reason}")
        raise SystemExit(1)


def duration(node: ET.Element) -> str:
    value = node.get("time", "")
    require(bool(re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,6})?", value)), "duration")
    return f"{float(value):.3f}"


def sanitize(raw: bytes, lane: str) -> bytes:
    """Rebuild from the exact ID set; never copy arbitrary attributes or output."""
    text = raw.decode("utf-8-sig")
    require(bool(text.strip()) and "\0" not in text and "<!" not in text, "encoding or DTD")
    enc = re.match(r"""<\?xml\s[^?]*encoding\s*=\s*['"]([^'"]+)""", text)
    require(enc is None or enc[1].lower() == "utf-8", "encoding")
    root = ET.fromstring(text)
    require(root.tag == "testsuites" and len(root) == 1 and root[0].tag == "testsuite", "suite")
    suite = root[0]
    names = KIND if lane == "kind" else DOCKER
    backend = "kubernetes" if lane == "kind" else "docker"
    module = f"tests.test_execution.test_{backend}_integration"
    counts = {"tests": str(len(names)), "failures": "0", "errors": "0", "skipped": "0"}
    for key, expected in counts.items():
        require(suite.get(key) == expected and root.get(key, expected) == expected, key)
    require(len(suite) == len(names), "case count")
    clean = ET.Element("testsuites")
    passed = ET.SubElement(clean, "testsuite", counts, time=duration(suite))
    remaining = set(names)
    for case in suite:
        name = case.get("name", "")
        require(case.tag == "testcase" and len(case) == 0, "outcome or output")
        require(not (case.text or "").strip(), "case text")
        require(case.get("classname") == module and name in remaining, "unknown or duplicate ID")
        remaining.remove(name)
        ET.SubElement(passed, "testcase", classname=module, name=name, time=duration(case))
    require(not remaining, "missing ID")
    return ET.tostring(clean, encoding="utf-8", xml_declaration=True)


def main() -> None:
    lane = sys.argv[1]
    verify = lane == "verify"
    if verify:
        path = Path(sys.argv[2])
        lane = "kind"
    else:
        require(lane in ("kind", "docker"), "lane")
        path = Path(os.environ["D"]) / f"{lane}.xml"
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 1048576, "file")
    if not verify:
        require(info.st_mtime_ns >= path.with_name("started").stat().st_mtime_ns, "stale")
    raw = path.read_bytes()
    safe = sanitize(raw, lane)
    digest = hashlib.sha256(safe).hexdigest()
    if verify:
        require(raw == safe and sys.argv[3] == digest, "integrity")
    else:
        require(sanitize(safe, lane) == safe, "round trip")
        with path.with_name("verified.xml").open("xb") as output:
            output.write(safe)
    print(f"{lane} passed={len(KIND if lane == 'kind' else DOCKER)} sha256={digest}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, UnicodeError, ET.ParseError, LookupError):
        require(False, "missing or malformed report")
