#!/usr/bin/env python3
"""Check the versions ESP-IDF resolved against scripts/expected_deps.txt.

The Component Manager resolves ranges such as ^9 on every build. The generated
dependencies.lock is ignored by Git, so an upstream release can change the build
without a source change. A version change needs a reviewed pin update.

Only registry components (namespace/name) count. Ignore the idf entry and the
lock format version. An unreadable lock fails the check. tests/test_check_deps.py
covers parsing and comparison with a fixture and needs no ESP-IDF installation.

Usage:
  check_deps.py [--lock dependencies.lock] [--expected scripts/expected_deps.txt] [--board <id>]
"""
from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parse_lock_deps(text: str) -> dict[str, str]:
    """Extract {component_name: resolved_version} from a dependencies.lock (ESP-IDF 2.x YAML format).

    Scoped to the top-level `dependencies:` block: a 2-space-indented `name:` key starts a dependency and
    its 4-space-indented `version:` child gives the resolved version. Top-level keys (manifest_hash, target,
    the lock's own `version:`) and nested `source:` fields are ignored. Returns {} on an unrecognisable file
    so the caller can fail loudly instead of silently passing."""
    deps: dict[str, str] = {}
    in_deps = False
    current: str | None = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            in_deps = raw.strip() == "dependencies:"
            current = None
            continue
        if not in_deps:
            continue
        stripped = raw.strip()
        if indent == 2 and stripped.endswith(":") and " " not in stripped[:-1]:
            current = stripped[:-1]
            continue
        # Deeper version fields belong to the source, not the resolved component.
        if current and indent == 4 and stripped.startswith("version:"):
            val = stripped[len("version:"):].strip().strip('"').strip("'")
            if val and current not in deps:
                deps[current] = val
    return deps


def parse_expected(text: str) -> dict[str, str]:
    """Parse scripts/expected_deps.txt: one `namespace/component  exact-version` per line, # comments and
    blank lines skipped."""
    expected: dict[str, str] = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 2:
            raise ValueError(f"malformed expected-deps line (want '<name> <version>'): {line!r}")
        expected[parts[0]] = parts[1]
    return expected


def evaluate(locked: dict[str, str], expected: dict[str, str]) -> tuple[list[tuple[str, str, str]], bool]:
    """Compare resolved lock versions against the expected pins. Returns (rows, ok): rows is a list of
    (name, status, detail) with status in {ok, DRIFT, MISSING, UNEXPECTED}; ok is True iff nothing drifted.

    A pinned dep that is absent from the lock is MISSING; a version mismatch is DRIFT. Any *registry* dep
    (namespace/name) present in the lock but not pinned is UNEXPECTED (a new dependency slipped in). Non-slash
    entries (the `idf` pseudo-dep) are never flagged as unexpected."""
    rows: list[tuple[str, str, str]] = []
    ok = True
    for name in sorted(expected):
        want = expected[name]
        got = locked.get(name)
        if got is None:
            rows.append((name, "MISSING", f"pinned {want}, absent from lock"))
            ok = False
        elif got != want:
            rows.append((name, "DRIFT", f"pinned {want}, resolved {got}"))
            ok = False
        else:
            rows.append((name, "ok", got))
    for name in sorted(locked):
        if "/" in name and name not in expected:
            rows.append((name, "UNEXPECTED", f"resolved {locked[name]}, not in pins"))
            ok = False
    return rows, ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="LxveOS managed-dependency drift gate")
    ap.add_argument("--lock", default=os.path.join(ROOT, "dependencies.lock"))
    ap.add_argument("--expected", default=os.path.join(ROOT, "scripts", "expected_deps.txt"))
    ap.add_argument("--board", default=None, help="label for the report line (matrix board id)")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.lock):
        print(f"[deps:ERROR] lock file not found: {args.lock} (was the board built first?)", file=sys.stderr)
        return 2
    locked = parse_lock_deps(open(args.lock, encoding="utf-8").read())
    if not locked:
        print(f"[deps:ERROR] parsed no dependencies from {args.lock} - lock format may have changed",
              file=sys.stderr)
        return 2
    expected = parse_expected(open(args.expected, encoding="utf-8").read())

    rows, ok = evaluate(locked, expected)
    tag = args.board or "lock"
    for name, status, detail in rows:
        if status != "ok":
            print(f"[deps:{tag}] {status}: {name} - {detail}")
    if ok:
        pins = ", ".join(f"{n}={expected[n]}" for n in sorted(expected))
        print(f"[deps:{tag}] OK - {len(expected)} pins match ({pins})")
        return 0
    print(f"[deps:{tag}] FAIL - managed dependencies drifted from scripts/expected_deps.txt "
          f"(bump the pin in-commit to adopt an upgrade)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
