"""The host C runner lists its sources by hand. A missing test can leave CI green.

Check that run.sh names every test_*.c and that its source paths still exist.
These checks need Python only.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOSTC = ROOT / "tests/host_c"
RUN_SH = (HOSTC / "run.sh").read_text(encoding="utf-8")


def test_every_hostc_test_is_wired_into_run_sh() -> None:
    """A missing runner entry would let CI pass without executing the test."""
    test_files = sorted(p.name for p in HOSTC.glob("test_*.c"))
    assert test_files, "no host_c test files found -- the glob or path is wrong"
    missing = [name for name in test_files if name not in RUN_SH]
    assert not missing, (
        "host_c test file(s) not compiled by run.sh (they would silently never run): " + ", ".join(missing)
    )


def test_run_sh_source_paths_exist() -> None:
    """A renamed source can leave a stale path in the shell script."""
    # Only quoted .c arguments name sources. Ignore include directories.
    refs = re.findall(r'"\$(here|root)/([^"]+\.c)"', RUN_SH)
    assert refs, "no compiled .c source paths parsed from run.sh -- the pattern or run.sh format changed"
    base = {"here": HOSTC, "root": ROOT}
    missing = sorted({f"${k}/{rel}" for k, rel in refs if not (base[k] / rel).is_file()})
    assert not missing, "run.sh references source file(s) that do not exist: " + ", ".join(missing)
