"""Report stack locations and allowlisted sandbox markers on pytest interruption."""

import os
import re
import sys
from pathlib import Path


def pytest_configure(config):
    # Do not expose the observer's bootstrap environment to installer children.
    path = os.environ.pop("INSTALL_OBSERVER_PATH", None)
    if path in sys.path:
        sys.path.remove(path)
    for key, prefix, separator in (
        ("PYTHONPATH", path, os.pathsep),
        ("PYTEST_PLUGINS", __name__, ","),
    ):
        first, _, remainder = os.environ.get(key, "").partition(separator)
        if first == prefix:
            if remainder:
                os.environ[key] = remainder
            else:
                os.environ.pop(key, None)


def _read_prefix(path, limit):
    if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
        return b""
    with path.open("rb") as file:
        return file.read(limit)


def _sandbox_markers(sandbox):
    counter = _read_prefix(sandbox / "uv-shim" / "state", 6).strip()
    yield "uv-shim attempts: " + (
        counter.decode("ascii") if re.fullmatch(rb"[0-9]{1,4}", counter) else "unavailable"
    )
    log = _read_prefix(sandbox / "task-state" / "ops.log", 16385)
    ops = []
    for line in log.splitlines():
        if match := re.match(
            rb"(cli|installer) (interpreter|instances|/Query|/Change|/End|/Run|/Create)(?: |$)",
            line,
        ):
            origin, operation = match.groups()
            label = (origin + b" " + operation).decode("ascii")
            if operation == b"/Change" and (verb := re.search(rb" (/ENABLE|/DISABLE)$", line)):
                label += " " + verb[1].decode("ascii")
            ops.append(label)
    yield "task-state ops: " + (", ".join(ops[-32:]) or "unavailable")
    if len(log) > 16384 or len(ops) > 32:
        yield "task-state ops truncated"


def pytest_keyboard_interrupt(excinfo):
    try:
        lines = ["interruption stack (locations only):"]
        sandbox = None
        tb = excinfo.value.__traceback__
        while tb is not None:
            frame = tb.tb_frame
            code = frame.f_code
            basename = Path(code.co_filename).name
            lines.append(f"{basename}:{tb.tb_lineno} {code.co_name}")
            if basename in {"test_install_scripts.py", "install_scripts_helpers.py"}:
                root = getattr(frame.f_locals.get("sandbox"), "root", None)
                if isinstance(root, Path) and not root.is_symlink():
                    sandbox = root
            tb = tb.tb_next
        if sandbox is not None:
            lines.extend(_sandbox_markers(sandbox))
        else:
            lines.append("install sandbox not found on interrupted stack")
        print("\n".join(f"INSTALL_OBSERVER {line}" for line in lines), file=sys.__stderr__, flush=True)
    except Exception:
        try:
            print("INSTALL_OBSERVER incomplete evidence", file=sys.__stderr__, flush=True)
        except Exception:
            pass
