"""Host-side tests for the managed-dependency drift gate.

The committed policy is compared bidirectionally with every tracked component manifest, while the expected
transitive set stays explicit. No ESP-IDF installation or dependency resolution is required.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_deps as c  # noqa: E402


TRANSITIVE_EXPECTATIONS = {
    "espressif/cmake_utilities": "0.5.3",
    "espressif/esp_lcd_touch": "1.2.1",
}
_MANIFEST_DEP = re.compile(
    r"^  (?P<name>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+):\s*"
    r"(?P<quote>['\"]?)(?P<version>[^'\"#\s]+)(?P=quote)\s*(?:#.*)?$"
)
_EXACT_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:~[0-9]+)?\Z")


def _tracked_manifests(root: Path = ROOT) -> tuple[Path, ...]:
    """Return every tracked component manifest in deterministic repository-relative order."""
    root = root.resolve()
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", "*idf_component.yml"],
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    relative_paths = sorted(path for path in result.stdout.split("\0") if path)
    assert relative_paths, f"{root}: no tracked idf_component.yml files found"
    manifests = tuple(root / path for path in relative_paths)
    assert all(path.is_file() for path in manifests), (
        f"{root}: tracked component manifest is not a regular file"
    )
    return manifests


def _read_exact_manifest_deps(path: Path) -> dict[str, str]:
    """Read this project's simple registry-dependency manifest form and reject ranges/duplicates."""
    dependencies: dict[str, str] = {}
    in_dependencies = False
    saw_dependencies = False
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent == 0:
            in_dependencies = stripped == "dependencies:"
            saw_dependencies |= in_dependencies
            continue
        if not in_dependencies:
            continue
        match = _MANIFEST_DEP.fullmatch(raw)
        assert match, f"{path}:{line_number}: expected a simple registry dependency"
        name, version = match.group("name"), match.group("version")
        assert _EXACT_VERSION.fullmatch(version), (
            f"{path}:{line_number}: direct dependency {name!r} must use an exact version, got {version!r}"
        )
        assert name not in dependencies, (
            f"{path}:{line_number}: duplicate dependency {name!r}"
        )
        dependencies[name] = version
    assert saw_dependencies, f"{path}: missing dependencies block"
    return dependencies


def _assert_manifest_policy(
    expected: dict[str, str],
    manifests: tuple[Path, ...],
    transitive_expectations: dict[str, str],
) -> dict[str, str]:
    """Assert that all tracked manifests and the direct/transitive policy agree both ways."""
    declared: dict[str, str] = {}
    for manifest in manifests:
        manifest_deps = _read_exact_manifest_deps(manifest)
        assert not (set(declared) & set(manifest_deps)), (
            f"direct dependency repeated across manifests: {manifest}"
        )
        declared.update(manifest_deps)

    direct_policy = {
        name: version
        for name, version in expected.items()
        if name not in transitive_expectations
    }
    assert declared == direct_policy, (
        "tracked manifest direct dependencies differ from policy: "
        f"declared={declared!r}, policy={direct_policy!r}"
    )
    assert expected == declared | transitive_expectations, (
        "expected-deps policy differs from tracked manifests plus explicit transitives"
    )
    return declared


# A realistic ESP-IDF 2.x dependencies.lock: the registry deps LxveOS expects to resolve (including the
# transitive `espressif/cmake_utilities` and `espressif/esp_lcd_touch` components), the `idf`
# pseudo-dependency, a nested source: block (whose fields must NOT be read as versions), and the lock's own
# top-level `version:` field (must NOT be read as a dependency version).
LOCK = """\
dependencies:
  atanisoft/esp_lcd_touch_xpt2046:
    component_hash: deadc0de
    source:
      type: service
    version: 1.0.6
  espressif/cmake_utilities:
    component_hash: 1122aabb
    source:
      type: service
    version: 0.5.3
  espressif/esp_lcd_ili9341:
    component_hash: 4f2a1c0deadbeef
    dependencies: []
    source:
      registry_url: https://components.espressif.com/
      type: service
    version: 2.0.2
  espressif/esp_lcd_st7796:
    component_hash: 5577eeccbb00
    source:
      type: service
    version: 1.4.0
  espressif/esp_lcd_touch:
    component_hash: beef4444
    source:
      type: service
    version: 1.2.1
  espressif/esp_lvgl_port:
    component_hash: aa11bb22
    source:
      type: service
    version: 2.9.0
  idf:
    source:
      type: idf
    version: 6.0.2
  lvgl/lvgl:
    component_hash: 99ffee
    source:
      type: service
    version: 9.5.0
direct_dependencies:
- atanisoft/esp_lcd_touch_xpt2046
- espressif/esp_lcd_ili9341
- espressif/esp_lcd_st7796
- espressif/esp_lvgl_port
- lvgl/lvgl
manifest_hash: c0ffee1234
target: esp32
version: 2.0.0
"""


def test_parse_lock_deps():
    got = c.parse_lock_deps(LOCK)
    assert got == {
        "atanisoft/esp_lcd_touch_xpt2046": "1.0.6",
        "espressif/cmake_utilities": "0.5.3",
        "espressif/esp_lcd_ili9341": "2.0.2",
        "espressif/esp_lcd_st7796": "1.4.0",
        "espressif/esp_lcd_touch": "1.2.1",
        "espressif/esp_lvgl_port": "2.9.0",
        "idf": "6.0.2",
        "lvgl/lvgl": "9.5.0",
    }
    # The lock's own top-level format version (2.0.0) is never mistaken for a dependency version.
    assert "2.0.0" not in got.values()


def test_parse_lock_deps_unrecognisable_is_empty():
    # A file we can't parse yields {} so main() can fail loudly rather than silently pass.
    assert c.parse_lock_deps("") == {}
    assert c.parse_lock_deps("just some junk\nno yaml here\n") == {}


def test_parse_expected():
    exp = c.parse_expected(
        "# comment\nespressif/esp_lvgl_port 2.8.0~1\n\nlvgl/lvgl 9.5.0  # inline\n"
    )
    assert exp == {"espressif/esp_lvgl_port": "2.8.0~1", "lvgl/lvgl": "9.5.0"}


def test_parse_expected_rejects_duplicate_name():
    with pytest.raises(ValueError, match="duplicate expected dependency"):
        c.parse_expected("lvgl/lvgl 9.5.0\nlvgl/lvgl 9.5.0\n")


def test_evaluate_all_match():
    locked = c.parse_lock_deps(LOCK)
    expected = {
        "atanisoft/esp_lcd_touch_xpt2046": "1.0.6",
        "espressif/cmake_utilities": "0.5.3",
        "espressif/esp_lcd_ili9341": "2.0.2",
        "espressif/esp_lcd_st7796": "1.4.0",
        "espressif/esp_lcd_touch": "1.2.1",
        "espressif/esp_lvgl_port": "2.9.0",
        "lvgl/lvgl": "9.5.0",
    }
    rows, ok = c.evaluate(locked, expected)
    assert ok is True
    assert all(status == "ok" for _n, status, _d in rows)
    # The `idf` pseudo-dep (no slash) present in the lock but not pinned is NOT flagged unexpected.
    assert not any(name == "idf" for name, _s, _d in rows)


def test_evaluate_drift_missing_unexpected():
    locked = {
        "espressif/esp_lcd_ili9341": "2.0.3",  # drifted
        "lvgl/lvgl": "9.5.0",  # matches
        "espressif/esp_new_thing": "1.0.0",  # a registry dep that slipped in
        "idf": "6.0.2",  # non-slash pseudo-dep, must be ignored
    }
    expected = {
        "espressif/esp_lcd_ili9341": "2.0.2",
        "espressif/esp_lvgl_port": "2.8.0~1",  # pinned but absent -> MISSING
        "lvgl/lvgl": "9.5.0",
    }
    rows, ok = c.evaluate(locked, expected)
    assert ok is False
    status = {name: st for name, st, _d in rows}
    assert status["espressif/esp_lcd_ili9341"] == "DRIFT"
    assert status["espressif/esp_lvgl_port"] == "MISSING"
    assert status["lvgl/lvgl"] == "ok"
    assert status["espressif/esp_new_thing"] == "UNEXPECTED"
    assert "idf" not in status


def test_committed_policy_matches_all_tracked_manifests_and_explicit_transitives():
    expected = c.parse_expected(
        (ROOT / "scripts" / "expected_deps.txt").read_text(encoding="utf-8")
    )
    manifests = _tracked_manifests()

    # Bidirectional equality catches an unpinned addition in any current or future tracked manifest, a stale
    # policy-only direct pin, and an exact-version mismatch. Transitives remain deliberately separate because
    # they do not appear in project manifests; they are constraints introduced by the reviewed direct packages.
    _assert_manifest_policy(expected, manifests, TRANSITIVE_EXPECTATIONS)

    # A clean lock matching the pins passes the gate end-to-end.
    rows, ok = c.evaluate(c.parse_lock_deps(LOCK), expected)
    assert ok is True and rows


def test_unreviewed_dependency_in_third_tracked_manifest_fails(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    manifest_text = {
        "components/alpha/idf_component.yml": 'dependencies:\n  vendor/alpha: "1.0.0"\n',
        "components/bravo/idf_component.yml": 'dependencies:\n  vendor/bravo: "2.0.0"\n',
        "components/charlie/idf_component.yml": 'dependencies:\n  vendor/charlie: "3.0.0"\n',
    }
    for relative_path, contents in manifest_text.items():
        path = repo / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")

    subprocess.run(
        ["git", "-C", str(repo), "init", "--quiet"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "add", "--", *manifest_text],
        check=True,
        capture_output=True,
    )

    manifests = _tracked_manifests(repo)
    assert [path.relative_to(repo).as_posix() for path in manifests] == sorted(
        manifest_text
    )
    reviewed_policy = {"vendor/alpha": "1.0.0", "vendor/bravo": "2.0.0"}
    with pytest.raises(
        AssertionError, match="tracked manifest direct dependencies differ"
    ) as exc:
        _assert_manifest_policy(reviewed_policy, manifests, {})
    assert "vendor/charlie" in str(exc.value)
