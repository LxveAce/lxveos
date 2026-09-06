#!/usr/bin/env python3
"""Build and verify an offline, board-exact LxveOS firmware bundle.

``FirmwareArtifact@1`` deliberately has no Git or network dependency.  CI passes
source/build identity explicitly, and the resulting directory contains every byte
needed to select and verify one of the six M0 merged images while offline.

Create a bundle from an already-populated build root::

    python scripts/firmware_artifacts.py create \
      --source-commit 0123456789abcdef0123456789abcdef01234567 \
      --source-ref refs/heads/main --build-id github-run-123 \
      --version 0.1.0-m0 --built-at 2026-09-06T12:34:56Z \
      --build-root build --output dist/lxveos-01234567

Each ``<build-root>/<board-id>/`` must contain ``<board-id>-merged.bin``,
``flasher_args.json``, and ``dependencies.lock``.  Only the merged image is an
operative flash segment, always at offset zero.  ``flasher_args.json`` is retained
and hashed as build provenance, but v1 never follows its split-image references.

Verify a copied or cached bundle without Git, ESP-IDF, or a network::

    python scripts/firmware_artifacts.py verify dist/lxveos-01234567

Creation happens in a sibling staging directory and refuses to replace an existing
output.  The manifest is canonical JSON (sorted keys, two-space indent, LF, final
newline), so identical explicit inputs and identical input bytes produce identical
bundle contents.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import stat
import sys
import tempfile
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "FirmwareArtifact@1"
PROFILE_ID = "lxveos"
SOURCE_REPOSITORY = "https://github.com/LxveAce/lxveos"
TOOLCHAIN = "esp-idf-v6.0.2"
MANIFEST_NAME = "manifest.json"
IMAGE_MODEL = "merged-single-bin"
BACKEND = "esptool"
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_METADATA_BYTES = 4 * 1024 * 1024
MAX_FIRMWARE_BYTES = 16 * 1024 * 1024
MAX_JSON_NESTING = 64

# FirmwareArtifact@1 is the complete M0 fleet contract, not an open-ended subset.
REQUIRED_BOARDS = (
    "bare_esp32_headless",
    "cyd_2432S028_classic",
    "cyd_3248S035_r",
    "jc3248w535_s3_qspi",
    "m5cardputer_v1",
    "m5stickc_plus2",
)

NOTICE_SPECS = (
    ("license", "LICENSE", "metadata/LICENSE"),
    ("credits", "CREDITS.md", "metadata/CREDITS.md"),
    ("third_party", "THIRD-PARTY-LICENSES.md", "metadata/THIRD-PARTY-LICENSES.md"),
    ("responsible_use", "RESPONSIBLE-USE.md", "metadata/RESPONSIBLE-USE.md"),
)
NOTICE_KINDS = frozenset(kind for kind, _source, _dest in NOTICE_SPECS)
EVIDENCE_KEYS = frozenset(("built", "flashed", "booted", "tested"))
EVIDENCE_STATUSES = frozenset(("passed", "failed", "not_run"))

_COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z")
_INPUT_COMMIT_RE = re.compile(r"[0-9a-fA-F]{40}\Z")
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_UTC_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\Z")
_SIZE_RE = re.compile(r"([1-9][0-9]*)(KB|MB|GB)\Z")

_TOP_KEYS = frozenset(
    (
        "schema",
        "product",
        "source",
        "build",
        "board_manifest",
        "notices",
        "required_boards",
        "boards",
    )
)
_BOARD_KEYS = frozenset(
    (
        "board_id",
        "chip",
        "flash_size_bytes",
        "psram_size_bytes",
        "partition",
        "image_model",
        "backend",
        "segments",
        "build_metadata",
        "evidence",
    )
)
_FILE_KEYS = frozenset(("path", "size", "sha256"))


class ArtifactError(ValueError):
    """A bundle or a build input violates the FirmwareArtifact@1 contract."""


def _exact_keys(value: Any, expected: frozenset[str], label: str) -> dict[str, Any]:
    if type(value) is not dict:
        raise ArtifactError(f"{label} must be an object")
    got = frozenset(value)
    if got != expected:
        missing = sorted(expected - got)
        extra = sorted(got - expected)
        raise ArtifactError(f"{label} keys differ (missing={missing}, extra={extra})")
    return value


def _text(value: Any, label: str) -> str:
    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or any(ord(ch) < 0x20 for ch in value)
    ):
        raise ArtifactError(
            f"{label} must be a non-empty, trimmed string without control characters"
        )
    return value


def _utc_timestamp(value: Any, label: str = "build.built_at") -> str:
    value = _text(value, label)
    if not _UTC_RE.fullmatch(value):
        raise ArtifactError(f"{label} must be an RFC3339 UTC timestamp ending in Z")
    # Validate calendar/time ranges without changing the caller-supplied canonical value.
    from datetime import datetime

    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ArtifactError(f"{label} is not a valid timestamp: {value!r}") from exc
    return value


def _relative_path(value: Any, label: str) -> str:
    """Return a canonical POSIX relative path, rejecting Windows and traversal forms."""
    value = _text(value, label)
    windows_path = PureWindowsPath(value)
    if (
        "\\" in value
        or ":" in value
        or value.startswith("/")
        or windows_path.drive
        or windows_path.is_absolute()
    ):
        raise ArtifactError(f"{label} must be a POSIX relative path: {value!r}")
    raw_parts = value.split("/")
    if any(part in ("", ".", "..") for part in raw_parts):
        raise ArtifactError(
            f"{label} contains an empty/current/parent path segment: {value!r}"
        )
    path = PurePosixPath(value)
    if path.is_absolute() or str(path) != value:
        raise ArtifactError(
            f"{label} is not a canonical POSIX relative path: {value!r}"
        )
    return value


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_reparse(stat_result: os.stat_result) -> bool:
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    attrs = getattr(stat_result, "st_file_attributes", 0)
    return bool(flag and attrs & flag)


def _require_regular_input(path: Path, root: Path, label: str) -> os.stat_result:
    """Require a real regular file below root, with no symlink/reparse component."""
    root_abs = Path(os.path.abspath(root))
    path_abs = Path(os.path.abspath(path))
    try:
        rel = path_abs.relative_to(root_abs)
    except ValueError as exc:
        raise ArtifactError(f"{label} escapes its input root: {path}") from exc

    current = root_abs
    for part in ((), *[(piece,) for piece in rel.parts]):
        if part:
            current = current / part[0]
        try:
            info = os.lstat(current)
        except OSError as exc:
            raise ArtifactError(f"required {label} is missing: {path}") from exc
        if stat.S_ISLNK(info.st_mode) or _is_reparse(info):
            raise ArtifactError(f"{label} contains a symlink/reparse point: {current}")
    if not stat.S_ISREG(os.lstat(path_abs).st_mode):
        raise ArtifactError(f"{label} is not a regular file: {path}")
    return os.lstat(path_abs)


def _copy_input(
    source: Path,
    input_root: Path,
    stage: Path,
    relative_dest: str,
    label: str,
    *,
    max_size: int = MAX_METADATA_BYTES,
) -> dict[str, Any]:
    _relative_path(relative_dest, f"{label} destination")
    before = _require_regular_input(source, input_root, label)
    dest = stage.joinpath(*PurePosixPath(relative_dest).parts)
    dest.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(source, flags)
    except OSError as exc:
        raise ArtifactError(
            f"could not open {label} without following links: {source}"
        ) from exc
    try:
        opened = os.fstat(descriptor)
        if (
            not stat.S_ISREG(opened.st_mode)
            or _is_reparse(opened)
            or (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino)
        ):
            raise ArtifactError(
                f"{label} changed between validation and open: {source}"
            )
        if opened.st_size <= 0 or opened.st_size > max_size:
            raise ArtifactError(
                f"{label} size must be in 1..{max_size} bytes, got {opened.st_size}: {source}"
            )
        with os.fdopen(descriptor, "rb", closefd=True) as source_handle:
            descriptor = -1
            with dest.open("xb") as dest_handle:
                copied = 0
                while True:
                    chunk = source_handle.read(min(1024 * 1024, max_size - copied + 1))
                    if not chunk:
                        break
                    copied += len(chunk)
                    if copied > max_size:
                        raise ArtifactError(
                            f"{label} grew beyond the {max_size}-byte limit while copying"
                        )
                    dest_handle.write(chunk)
                after = os.fstat(source_handle.fileno())
                if (
                    copied != opened.st_size
                    or after.st_size != opened.st_size
                    or after.st_mtime_ns != opened.st_mtime_ns
                ):
                    raise ArtifactError(
                        f"{label} changed while it was being copied: {source}"
                    )
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    size = dest.stat().st_size
    if size <= 0 or size > max_size:
        raise ArtifactError(
            f"{label} copied size is outside 1..{max_size} bytes: {source}"
        )
    return {"path": relative_dest, "size": size, "sha256": _sha256_file(dest)}


def _parse_size(value: Any, label: str) -> int:
    if type(value) is not str:
        raise ArtifactError(f"{label} must be a size string such as '4MB'")
    match = _SIZE_RE.fullmatch(value)
    if not match:
        raise ArtifactError(f"{label} is not a supported binary size: {value!r}")
    unit = {"KB": 1024, "MB": 1024**2, "GB": 1024**3}[match.group(2)]
    try:
        return int(match.group(1)) * unit
    except ValueError as exc:
        raise ArtifactError(f"{label} contains an unreasonable numeric size") from exc


def _object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ArtifactError(f"duplicate JSON object key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_json(value: str) -> Any:
    raise ArtifactError(f"non-finite JSON number is forbidden: {value}")


def _check_json_nesting(value: str, label: str) -> None:
    """Bound structural nesting before handing untrusted text to ``json.loads``."""
    depth = 0
    in_string = False
    escaped = False
    for character in value:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > MAX_JSON_NESTING:
                raise ArtifactError(
                    f"{label} exceeds the maximum JSON nesting depth of {MAX_JSON_NESTING}"
                )
        elif character in "]}":
            depth -= 1


def _load_json_bytes(raw: bytes, label: str) -> Any:
    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise ArtifactError(f"cannot decode {label} as strict UTF-8 JSON") from exc
    _check_json_nesting(text, label)
    try:
        return json.loads(
            text,
            object_pairs_hook=_object_without_duplicate_keys,
            parse_constant=_reject_nonfinite_json,
        )
    except ArtifactError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ArtifactError(f"cannot decode {label} as strict UTF-8 JSON") from exc


def _load_json_file(path: Path, label: str) -> Any:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ArtifactError(f"cannot read {label}: {path}") from exc
    return _load_json_bytes(raw, label)


def _canonical_json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _validate_source_board_manifest(data: Any) -> dict[str, dict[str, Any]]:
    manifest = _exact_keys(
        data, frozenset(("_schema", "_version", "boards")), "board manifest"
    )
    _text(manifest["_schema"], "board manifest _schema")
    if type(manifest["boards"]) is not dict:
        raise ArtifactError("board manifest must contain a boards object")
    version = manifest["_version"]
    _text(version, "board manifest _version")
    boards = manifest["boards"]
    ids = list(boards)
    folded = [board_id.casefold() for board_id in ids if type(board_id) is str]
    if len(folded) != len(set(folded)):
        raise ArtifactError("board manifest contains case-colliding board IDs")
    if set(ids) != set(REQUIRED_BOARDS) or len(ids) != len(REQUIRED_BOARDS):
        raise ArtifactError(
            f"board manifest must contain exactly the FirmwareArtifact@1 boards: {list(REQUIRED_BOARDS)}"
        )
    for board_id in REQUIRED_BOARDS:
        board = boards[board_id]
        if type(board) is not dict:
            raise ArtifactError(f"board manifest entry {board_id!r} must be an object")
        chip = _text(board.get("chip"), f"board manifest {board_id}.chip")
        build = board.get("build")
        if type(build) is not dict:
            raise ArtifactError(f"board manifest {board_id}.build must be an object")
        if build.get("idf_target") != chip:
            raise ArtifactError(f"board manifest {board_id} chip/idf_target mismatch")
        flash_size = _parse_size(
            board.get("flash_size"), f"board manifest {board_id}.flash_size"
        )
        if flash_size > MAX_FIRMWARE_BYTES:
            raise ArtifactError(
                f"board manifest {board_id}.flash_size exceeds the "
                f"{MAX_FIRMWARE_BYTES}-byte firmware limit"
            )
        if type(board.get("psram")) is not bool:
            raise ArtifactError(f"board manifest {board_id}.psram must be a boolean")
        if board["psram"]:
            psram_size = _parse_size(
                board.get("psram_size"), f"board manifest {board_id}.psram_size"
            )
            if psram_size > MAX_FIRMWARE_BYTES:
                raise ArtifactError(
                    f"board manifest {board_id}.psram_size exceeds the "
                    f"{MAX_FIRMWARE_BYTES}-byte compatibility limit"
                )
        elif "psram_size" in board:
            raise ArtifactError(
                f"board manifest {board_id}.psram_size must be absent when psram=false"
            )
        partition = _relative_path(
            build.get("partition_csv"), f"board manifest {board_id}.partition_csv"
        )
        if not partition.startswith("partitions/"):
            raise ArtifactError(
                f"board manifest {board_id}.partition_csv must be below partitions/"
            )
    return boards


def _board_compatibility(
    board_id: str, board: dict[str, Any]
) -> tuple[str, int, int, str]:
    chip = board["chip"]
    flash_bytes = _parse_size(
        board["flash_size"], f"board manifest {board_id}.flash_size"
    )
    psram_bytes = (
        _parse_size(board["psram_size"], f"board manifest {board_id}.psram_size")
        if board["psram"]
        else 0
    )
    source_partition = _relative_path(
        board["build"]["partition_csv"], f"board manifest {board_id}.partition_csv"
    )
    return chip, flash_bytes, psram_bytes, f"metadata/{source_partition}"


def _promote_no_replace(stage: Path, output: Path) -> None:
    """Atomically rename a staged directory without replacing an existing path.

    Windows ``os.rename`` already refuses an existing destination. Linux uses
    renameat2(RENAME_NOREPLACE), and macOS uses renamex_np(RENAME_EXCL). A POSIX
    host without an exclusive primitive fails closed instead of accepting a
    check/rename race that could replace another process's empty directory.
    """
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        renamex_np = getattr(libc, "renamex_np", None)
        if renamex_np is None:
            raise ArtifactError(
                "this macOS host lacks renamex_np; refusing unsafe artifact publication"
            )
        renamex_np.argtypes = (
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_uint,
        )
        renamex_np.restype = ctypes.c_int
        # macOS sys/stdio.h: RENAME_EXCL=0x00000004.
        result = renamex_np(os.fsencode(stage), os.fsencode(output), 0x00000004)
        if result == 0:
            return
        error = ctypes.get_errno()
        if error in (errno.EEXIST, errno.ENOTEMPTY):
            raise ArtifactError(
                f"output already exists; refusing to replace it: {output}"
            )
        raise OSError(error, os.strerror(error), str(output))

    if os.name == "posix":
        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = getattr(libc, "renameat2", None)
        if renameat2 is None:
            raise ArtifactError(
                "this POSIX host lacks atomic no-replace directory promotion; "
                "refusing unsafe artifact publication"
            )
        renameat2.argtypes = (
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        )
        renameat2.restype = ctypes.c_int
        # Linux fcntl.h: AT_FDCWD=-100; linux/fs.h: RENAME_NOREPLACE=1.
        result = renameat2(
            -100,
            os.fsencode(stage),
            -100,
            os.fsencode(output),
            1,
        )
        if result == 0:
            return
        error = ctypes.get_errno()
        if error in (errno.EEXIST, errno.ENOTEMPTY):
            raise ArtifactError(
                f"output already exists; refusing to replace it: {output}"
            )
        raise OSError(error, os.strerror(error), str(output))

    if os.name != "nt":
        raise ArtifactError(
            "this host lacks atomic no-replace directory promotion; "
            "refusing unsafe artifact publication"
        )
    if os.path.lexists(output):
        raise ArtifactError(f"output already exists; refusing to replace it: {output}")
    try:
        os.rename(stage, output)
    except (FileExistsError, PermissionError) as exc:
        if os.path.lexists(output):
            raise ArtifactError(
                f"output already exists; refusing to replace it: {output}"
            ) from exc
        raise


def create_bundle(
    *,
    source_commit: str,
    source_ref: str,
    build_id: str,
    version: str,
    built_at: str,
    build_root: str | os.PathLike[str],
    output: str | os.PathLike[str],
    project_root: str | os.PathLike[str] = ROOT,
) -> Path:
    """Create and self-verify a complete FirmwareArtifact@1 directory.

    The caller supplies all changing identity values.  This function never shells
    out, inspects a Git repository, or accesses a network.
    """
    if type(source_commit) is not str or not _INPUT_COMMIT_RE.fullmatch(source_commit):
        raise ArtifactError("source commit must be exactly 40 hexadecimal characters")
    source_commit = source_commit.lower()
    source_ref = _text(source_ref, "source ref")
    build_id = _text(build_id, "build id")
    version = _text(version, "product version")
    built_at = _utc_timestamp(built_at)

    project = Path(os.path.abspath(project_root))
    builds = Path(os.path.abspath(build_root))
    out = Path(os.path.abspath(output))
    if os.path.lexists(out):
        raise ArtifactError(f"output already exists; refusing to replace it: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)

    stage_path: Path | None = Path(
        tempfile.mkdtemp(prefix=f".{out.name}.staging-", dir=out.parent)
    )
    try:
        board_manifest = _copy_input(
            project / "cyd_boards.json",
            project,
            stage_path,
            "metadata/cyd_boards.json",
            "board manifest",
        )
        staged_board_data = _load_json_file(
            stage_path / board_manifest["path"], "board manifest"
        )
        source_boards = _validate_source_board_manifest(staged_board_data)
        board_manifest["version"] = staged_board_data["_version"]

        notices: list[dict[str, Any]] = []
        for kind, source_name, dest_name in NOTICE_SPECS:
            record = _copy_input(
                project / source_name, project, stage_path, dest_name, f"notice {kind}"
            )
            notices.append({"kind": kind, **record})

        partition_records: dict[str, dict[str, Any]] = {}
        board_records: list[dict[str, Any]] = []
        for board_id in REQUIRED_BOARDS:
            source_board = source_boards[board_id]
            chip, flash_bytes, psram_bytes, partition_dest = _board_compatibility(
                board_id, source_board
            )
            source_partition = source_board["build"]["partition_csv"]
            if partition_dest not in partition_records:
                partition_records[partition_dest] = _copy_input(
                    project.joinpath(*PurePosixPath(source_partition).parts),
                    project,
                    stage_path,
                    partition_dest,
                    f"partition manifest for {board_id}",
                )

            board_build_root = builds / board_id
            merged_name = f"{board_id}-merged.bin"
            merged = _copy_input(
                board_build_root / merged_name,
                builds,
                stage_path,
                f"boards/{board_id}/{merged_name}",
                f"merged image for {board_id}",
                max_size=flash_bytes,
            )
            flasher_args = _copy_input(
                board_build_root / "flasher_args.json",
                builds,
                stage_path,
                f"boards/{board_id}/flasher_args.json",
                f"flasher_args for {board_id}",
            )
            dependencies_lock = _copy_input(
                board_build_root / "dependencies.lock",
                builds,
                stage_path,
                f"boards/{board_id}/dependencies.lock",
                f"dependencies.lock for {board_id}",
            )

            board_records.append(
                {
                    "board_id": board_id,
                    "chip": chip,
                    "flash_size_bytes": flash_bytes,
                    "psram_size_bytes": psram_bytes,
                    "partition": dict(partition_records[partition_dest]),
                    "image_model": IMAGE_MODEL,
                    "backend": BACKEND,
                    "segments": [{"role": "merged", "offset": 0, **merged}],
                    "build_metadata": {
                        "flasher_args": {**flasher_args, "operative": False},
                        "dependencies_lock": dependencies_lock,
                    },
                    "evidence": {
                        "built": {"status": "passed", "record": f"build:{build_id}"},
                        "flashed": {"status": "not_run", "record": None},
                        "booted": {"status": "not_run", "record": None},
                        "tested": {"status": "not_run", "record": None},
                    },
                }
            )

        manifest = {
            "schema": SCHEMA,
            "product": {"id": PROFILE_ID, "version": version},
            "source": {
                "repository": SOURCE_REPOSITORY,
                "commit": source_commit,
                "ref": source_ref,
            },
            "build": {"id": build_id, "built_at": built_at, "toolchain": TOOLCHAIN},
            "board_manifest": board_manifest,
            "notices": notices,
            "required_boards": list(REQUIRED_BOARDS),
            "boards": board_records,
        }
        manifest_path = stage_path / MANIFEST_NAME
        with manifest_path.open("wb") as handle:
            handle.write(_canonical_json_bytes(manifest))

        verify_bundle(stage_path)
        if os.path.lexists(out):
            raise ArtifactError(
                f"output appeared during creation; refusing to replace it: {out}"
            )
        _promote_no_replace(stage_path, out)
        stage_path = None
        return out
    finally:
        if stage_path is not None:
            shutil.rmtree(stage_path, ignore_errors=True)


def _bundle_inventory(bundle: Path) -> tuple[dict[str, Path], set[str]]:
    try:
        root_info = os.lstat(bundle)
    except OSError as exc:
        raise ArtifactError(f"bundle does not exist: {bundle}") from exc
    if stat.S_ISLNK(root_info.st_mode) or _is_reparse(root_info):
        raise ArtifactError(
            f"bundle root must not be a symlink/reparse point: {bundle}"
        )
    if not stat.S_ISDIR(root_info.st_mode):
        raise ArtifactError(f"bundle root is not a directory: {bundle}")

    files: dict[str, Path] = {}
    directories: set[str] = set()
    folded: dict[str, str] = {}

    def add_case(relative: str) -> None:
        key = relative.casefold()
        if key in folded and folded[key] != relative:
            raise ArtifactError(
                f"bundle contains case-colliding paths: {folded[key]!r} and {relative!r}"
            )
        folded[key] = relative

    def walk_error(error: OSError) -> None:
        raise ArtifactError(f"cannot inventory bundle: {error}") from error

    for current, dirs, names in os.walk(
        bundle, topdown=True, followlinks=False, onerror=walk_error
    ):
        current_path = Path(current)
        for name in dirs:
            candidate = current_path / name
            rel = candidate.relative_to(bundle).as_posix()
            _relative_path(rel, "bundle directory path")
            info = os.lstat(candidate)
            if stat.S_ISLNK(info.st_mode) or _is_reparse(info):
                raise ArtifactError(
                    f"bundle contains a symlink/reparse point: {candidate}"
                )
            if not stat.S_ISDIR(info.st_mode):
                raise ArtifactError(f"bundle contains a non-directory: {candidate}")
            add_case(rel)
            directories.add(rel)
        for name in names:
            candidate = current_path / name
            info = os.lstat(candidate)
            if stat.S_ISLNK(info.st_mode) or _is_reparse(info):
                raise ArtifactError(
                    f"bundle contains a symlink/reparse point: {candidate}"
                )
            if not stat.S_ISREG(info.st_mode):
                raise ArtifactError(f"bundle contains a non-regular file: {candidate}")
            rel = candidate.relative_to(bundle).as_posix()
            _relative_path(rel, "bundle file path")
            if info.st_size > MAX_FIRMWARE_BYTES:
                raise ArtifactError(
                    f"bundle file exceeds the {MAX_FIRMWARE_BYTES}-byte hard cap: {rel}"
                )
            if rel == MANIFEST_NAME and info.st_size > MAX_MANIFEST_BYTES:
                raise ArtifactError(
                    f"{MANIFEST_NAME} exceeds the {MAX_MANIFEST_BYTES}-byte cap"
                )
            add_case(rel)
            files[rel] = candidate
    return files, directories


def _expected_directories(files: set[str]) -> set[str]:
    directories: set[str] = set()
    for relative in files:
        parent = PurePosixPath(relative).parent
        while parent != PurePosixPath("."):
            directories.add(parent.as_posix())
            parent = parent.parent
    return directories


def _read_bundle_file(
    root: Path,
    relative: str,
    label: str,
    *,
    max_size: int,
    expected_size: int | None = None,
    expected_digest: str | None = None,
    retain: bool,
) -> bytes | None:
    """Read and optionally retain one bundle file through a stable no-follow fd."""
    relative = _relative_path(relative, f"{label}.path")
    path = root.joinpath(*PurePosixPath(relative).parts)
    before = _require_regular_input(path, root, label)
    if before.st_size <= 0 or before.st_size > max_size:
        raise ArtifactError(
            f"{label} size must be in 1..{max_size} bytes, got {before.st_size}"
        )
    if expected_size is not None and before.st_size != expected_size:
        raise ArtifactError(
            f"size mismatch for {relative}: expected {expected_size}, got {before.st_size}"
        )

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise ArtifactError(f"cannot safely open {label}: {relative}") from exc
    try:
        opened = os.fstat(descriptor)
        identity = (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
        if (
            not stat.S_ISREG(opened.st_mode)
            or _is_reparse(opened)
            or identity
            != (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        ):
            raise ArtifactError(
                f"{label} changed between validation and open: {relative}"
            )

        digest = hashlib.sha256()
        chunks: list[bytes] | None = [] if retain else None
        total = 0
        while True:
            chunk = os.read(descriptor, min(1024 * 1024, max_size - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_size:
                raise ArtifactError(
                    f"{label} grew beyond the {max_size}-byte limit while reading"
                )
            digest.update(chunk)
            if chunks is not None:
                chunks.append(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)

    if identity != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise ArtifactError(f"{label} changed while it was being read: {relative}")
    if total != opened.st_size or (
        expected_size is not None and total != expected_size
    ):
        required_size = opened.st_size if expected_size is None else expected_size
        raise ArtifactError(
            f"size mismatch for {relative}: expected {required_size}, got {total}"
        )
    actual_digest = digest.hexdigest()
    if expected_digest is not None and actual_digest != expected_digest:
        raise ArtifactError(
            f"SHA-256 mismatch for {relative}: expected {expected_digest}, got {actual_digest}"
        )

    # A held descriptor protects the bytes just checked. Revalidate that the path
    # still names that same file so callers do not return success for a raced swap.
    final = _require_regular_input(path, root, label)
    if identity != (final.st_dev, final.st_ino, final.st_size, final.st_mtime_ns):
        raise ArtifactError(f"{label} changed after it was read: {relative}")
    return b"".join(chunks) if chunks is not None else None


def _file_record(
    value: Any,
    label: str,
    *,
    exact_keys: frozenset[str] = _FILE_KEYS,
    expected_path: str | None = None,
    max_size: int = MAX_METADATA_BYTES,
) -> tuple[str, int, str]:
    record = _exact_keys(value, exact_keys, label)
    path = _relative_path(record["path"], f"{label}.path")
    if expected_path is not None and path != expected_path:
        raise ArtifactError(f"{label}.path must be {expected_path!r}, got {path!r}")
    size = record["size"]
    if type(size) is not int or size <= 0:
        raise ArtifactError(f"{label}.size must be a positive integer")
    if size > max_size:
        raise ArtifactError(f"{label}.size exceeds the {max_size}-byte limit")
    digest = record["sha256"]
    if type(digest) is not str or not _SHA256_RE.fullmatch(digest):
        raise ArtifactError(f"{label}.sha256 must be canonical lowercase SHA-256")
    return path, size, digest


def _add_reference(
    references: dict[str, tuple[int, str]],
    folded: dict[str, str],
    path: str,
    size: int,
    digest: str,
    label: str,
) -> None:
    if path == MANIFEST_NAME:
        raise ArtifactError(f"{label} may not reference {MANIFEST_NAME}")
    key = path.casefold()
    prior_case = folded.get(key)
    if prior_case is not None and prior_case != path:
        raise ArtifactError(
            f"manifest contains case-colliding paths: {prior_case!r} and {path!r}"
        )
    folded[key] = path
    prior = references.get(path)
    if prior is not None and prior != (size, digest):
        raise ArtifactError(f"manifest gives conflicting records for {path!r}")
    references[path] = (size, digest)


def _validate_evidence(value: Any, board_id: str) -> None:
    evidence = _exact_keys(value, EVIDENCE_KEYS, f"board {board_id}.evidence")
    entry_keys = frozenset(("status", "record"))
    for key in sorted(EVIDENCE_KEYS):
        entry = _exact_keys(
            evidence[key], entry_keys, f"board {board_id}.evidence.{key}"
        )
        status_value = entry["status"]
        if type(status_value) is not str or status_value not in EVIDENCE_STATUSES:
            raise ArtifactError(
                f"board {board_id}.evidence.{key}.status must be one of {sorted(EVIDENCE_STATUSES)}"
            )
        record = entry["record"]
        if status_value == "not_run":
            if record is not None:
                raise ArtifactError(
                    f"board {board_id}.evidence.{key} not_run requires record=null"
                )
        elif (
            type(record) is not str
            or not record
            or record != record.strip()
            or any(ord(ch) < 0x20 for ch in record)
        ):
            raise ArtifactError(
                f"board {board_id}.evidence.{key} {status_value} requires a non-empty, trimmed record string"
            )


def verify_bundle(bundle: str | os.PathLike[str]) -> dict[str, Any]:
    """Strictly verify a FirmwareArtifact@1 directory using only local bytes."""
    root = Path(os.path.abspath(bundle))
    actual, actual_directories = _bundle_inventory(root)
    if MANIFEST_NAME not in actual:
        raise ArtifactError(f"bundle is missing {MANIFEST_NAME}")
    manifest_raw = _read_bundle_file(
        root,
        MANIFEST_NAME,
        MANIFEST_NAME,
        max_size=MAX_MANIFEST_BYTES,
        retain=True,
    )
    if manifest_raw is None:  # pragma: no cover - retain=True guarantees bytes.
        raise ArtifactError(f"could not retain {MANIFEST_NAME}")
    manifest = _load_json_bytes(manifest_raw, MANIFEST_NAME)
    top = _exact_keys(manifest, _TOP_KEYS, "manifest")
    if top["schema"] != SCHEMA:
        raise ArtifactError(f"unsupported schema: {top['schema']!r}")

    product = _exact_keys(top["product"], frozenset(("id", "version")), "product")
    if product["id"] != PROFILE_ID:
        raise ArtifactError(f"product.id must be {PROFILE_ID!r}")
    _text(product["version"], "product.version")

    source = _exact_keys(
        top["source"], frozenset(("repository", "commit", "ref")), "source"
    )
    if source["repository"] != SOURCE_REPOSITORY:
        raise ArtifactError(f"source.repository must be {SOURCE_REPOSITORY!r}")
    if type(source["commit"]) is not str or not _COMMIT_RE.fullmatch(source["commit"]):
        raise ArtifactError("source.commit must be canonical lowercase 40-hex")
    _text(source["ref"], "source.ref")

    build = _exact_keys(
        top["build"], frozenset(("id", "built_at", "toolchain")), "build"
    )
    _text(build["id"], "build.id")
    _utc_timestamp(build["built_at"])
    if build["toolchain"] != TOOLCHAIN:
        raise ArtifactError(f"build.toolchain must be {TOOLCHAIN!r}")

    references: dict[str, tuple[int, str]] = {}
    folded_paths: dict[str, str] = {}
    board_manifest_keys = frozenset(("path", "size", "sha256", "version"))
    bm_path, bm_size, bm_digest = _file_record(
        top["board_manifest"],
        "board_manifest",
        exact_keys=board_manifest_keys,
        expected_path="metadata/cyd_boards.json",
    )
    _text(top["board_manifest"]["version"], "board_manifest.version")
    _add_reference(
        references, folded_paths, bm_path, bm_size, bm_digest, "board_manifest"
    )

    notices = top["notices"]
    if type(notices) is not list or len(notices) != len(NOTICE_SPECS):
        raise ArtifactError("notices must contain exactly four entries")
    notice_by_kind: dict[str, dict[str, Any]] = {}
    notice_keys = frozenset(("kind", "path", "size", "sha256"))
    expected_notice_paths = {kind: dest for kind, _source, dest in NOTICE_SPECS}
    for index, notice in enumerate(notices):
        item = _exact_keys(notice, notice_keys, f"notices[{index}]")
        kind = item["kind"]
        if type(kind) is not str or kind not in NOTICE_KINDS or kind in notice_by_kind:
            raise ArtifactError(
                "notice kinds must be license|credits|third_party|responsible_use exactly once"
            )
        path, size, digest = _file_record(
            item,
            f"notice {kind}",
            exact_keys=notice_keys,
            expected_path=expected_notice_paths[kind],
        )
        notice_by_kind[kind] = item
        _add_reference(references, folded_paths, path, size, digest, f"notice {kind}")
    if frozenset(notice_by_kind) != NOTICE_KINDS:
        raise ArtifactError("notice kinds are incomplete")

    required = top["required_boards"]
    if type(required) is not list or any(type(item) is not str for item in required):
        raise ArtifactError("required_boards must be a string array")
    if required != list(REQUIRED_BOARDS):
        raise ArtifactError(
            f"required_boards must be the sorted exact v1 board list: {list(REQUIRED_BOARDS)}"
        )

    boards_value = top["boards"]
    if type(boards_value) is not list:
        raise ArtifactError("boards must be an array")
    board_ids: list[str] = []
    folded_boards: dict[str, str] = {}
    board_objects: dict[str, dict[str, Any]] = {}
    ordered_board_objects: list[dict[str, Any]] = []
    # Classify the board set before touching any board-controlled paths.  Besides
    # producing the clearest partial/extra error, this prevents an unexpected row
    # from steering validation toward a path of its choosing.
    for index, value in enumerate(boards_value):
        board = _exact_keys(value, _BOARD_KEYS, f"boards[{index}]")
        board_id = _text(board["board_id"], f"boards[{index}].board_id")
        folded_id = board_id.casefold()
        if folded_id in folded_boards:
            raise ArtifactError(
                f"boards contains duplicate/case-colliding IDs: {folded_boards[folded_id]!r} and {board_id!r}"
            )
        folded_boards[folded_id] = board_id
        board_ids.append(board_id)
        board_objects[board_id] = board
        ordered_board_objects.append(board)
    if board_ids != list(REQUIRED_BOARDS):
        raise ArtifactError(
            f"boards must be sorted and exactly complete: {list(REQUIRED_BOARDS)}"
        )
    if len(board_objects) != len(REQUIRED_BOARDS):
        raise ArtifactError("boards must contain each required board exactly once")

    partition_keys = _FILE_KEYS
    segment_keys = frozenset(("role", "offset", "path", "size", "sha256"))
    flasher_keys = frozenset(("path", "size", "sha256", "operative"))
    build_metadata_keys = frozenset(("flasher_args", "dependencies_lock"))

    for board in ordered_board_objects:
        board_id = board["board_id"]
        declared_flash = board["flash_size_bytes"]
        if (
            type(declared_flash) is not int
            or declared_flash <= 0
            or declared_flash > MAX_FIRMWARE_BYTES
        ):
            raise ArtifactError(
                f"board {board_id}.flash_size_bytes must be in 1..{MAX_FIRMWARE_BYTES}"
            )
        declared_psram = board["psram_size_bytes"]
        if (
            type(declared_psram) is not int
            or declared_psram < 0
            or declared_psram > MAX_FIRMWARE_BYTES
        ):
            raise ArtifactError(
                f"board {board_id}.psram_size_bytes must be in 0..{MAX_FIRMWARE_BYTES}"
            )

        partition_path, partition_size, partition_digest = _file_record(
            board["partition"],
            f"board {board_id}.partition",
            exact_keys=partition_keys,
        )
        _add_reference(
            references,
            folded_paths,
            partition_path,
            partition_size,
            partition_digest,
            f"board {board_id}.partition",
        )

        if board["image_model"] != IMAGE_MODEL:
            raise ArtifactError(f"board {board_id}.image_model must be {IMAGE_MODEL!r}")
        if board["backend"] != BACKEND:
            raise ArtifactError(f"board {board_id}.backend must be {BACKEND!r}")
        segments = board["segments"]
        if type(segments) is not list or len(segments) != 1:
            raise ArtifactError(
                f"board {board_id}.segments must contain exactly one merged segment"
            )
        segment = _exact_keys(
            segments[0], segment_keys, f"board {board_id}.segments[0]"
        )
        expected_image = f"boards/{board_id}/{board_id}-merged.bin"
        segment_path, segment_size, segment_digest = _file_record(
            segment,
            f"board {board_id}.segments[0]",
            exact_keys=segment_keys,
            expected_path=expected_image,
            max_size=declared_flash,
        )
        if (
            segment["role"] != "merged"
            or type(segment["offset"]) is not int
            or segment["offset"] != 0
        ):
            raise ArtifactError(
                f"board {board_id} must have one role=merged segment at integer offset 0"
            )
        _add_reference(
            references,
            folded_paths,
            segment_path,
            segment_size,
            segment_digest,
            f"board {board_id}.segments[0]",
        )

        metadata = _exact_keys(
            board["build_metadata"],
            build_metadata_keys,
            f"board {board_id}.build_metadata",
        )
        flasher = _exact_keys(
            metadata["flasher_args"], flasher_keys, f"board {board_id}.flasher_args"
        )
        expected_flasher = f"boards/{board_id}/flasher_args.json"
        flasher_path, flasher_size, flasher_digest = _file_record(
            flasher,
            f"board {board_id}.flasher_args",
            exact_keys=flasher_keys,
            expected_path=expected_flasher,
        )
        if flasher["operative"] is not False:
            raise ArtifactError(
                f"board {board_id}.flasher_args must be provenance-only (operative=false)"
            )
        _add_reference(
            references,
            folded_paths,
            flasher_path,
            flasher_size,
            flasher_digest,
            f"board {board_id}.flasher_args",
        )
        expected_lock = f"boards/{board_id}/dependencies.lock"
        lock_path, lock_size, lock_digest = _file_record(
            metadata["dependencies_lock"],
            f"board {board_id}.dependencies_lock",
            expected_path=expected_lock,
        )
        _add_reference(
            references,
            folded_paths,
            lock_path,
            lock_size,
            lock_digest,
            f"board {board_id}.dependencies_lock",
        )
        _validate_evidence(board["evidence"], board_id)

    expected_files = {MANIFEST_NAME, *references}
    actual_files = set(actual)
    if actual_files != expected_files:
        raise ArtifactError(
            f"bundle file set differs (missing={sorted(expected_files - actual_files)}, "
            f"extra={sorted(actual_files - expected_files)})"
        )
    expected_directories = _expected_directories(expected_files)
    if actual_directories != expected_directories:
        raise ArtifactError(
            "bundle directory set differs "
            f"(missing={sorted(expected_directories - actual_directories)}, "
            f"extra={sorted(actual_directories - expected_directories)})"
        )

    board_snapshot_raw: bytes | None = None
    for path, (expected_size, expected_digest) in references.items():
        retained = _read_bundle_file(
            root,
            path,
            f"bundle file {path}",
            max_size=(
                MAX_FIRMWARE_BYTES
                if path.endswith("-merged.bin")
                else MAX_METADATA_BYTES
            ),
            expected_size=expected_size,
            expected_digest=expected_digest,
            retain=path == bm_path,
        )
        if path == bm_path:
            board_snapshot_raw = retained

    if board_snapshot_raw is None:
        raise ArtifactError("packaged board manifest was not retained")
    board_snapshot = _load_json_bytes(board_snapshot_raw, "packaged board manifest")
    source_boards = _validate_source_board_manifest(board_snapshot)
    if top["board_manifest"]["version"] != board_snapshot["_version"]:
        raise ArtifactError(
            "board_manifest.version does not match the packaged snapshot"
        )

    for board_id in REQUIRED_BOARDS:
        board = board_objects[board_id]
        chip, flash_bytes, psram_bytes, partition_path = _board_compatibility(
            board_id, source_boards[board_id]
        )
        if board["chip"] != chip:
            raise ArtifactError(
                f"board {board_id}.chip does not match the packaged board manifest"
            )
        if (
            type(board["flash_size_bytes"]) is not int
            or board["flash_size_bytes"] != flash_bytes
        ):
            raise ArtifactError(
                f"board {board_id}.flash_size_bytes does not match the packaged board manifest"
            )
        if (
            type(board["psram_size_bytes"]) is not int
            or board["psram_size_bytes"] != psram_bytes
        ):
            raise ArtifactError(
                f"board {board_id}.psram_size_bytes does not match the packaged board manifest"
            )
        if board["partition"]["path"] != partition_path:
            raise ArtifactError(
                f"board {board_id}.partition.path does not match the packaged board manifest"
            )

    return manifest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create or offline-verify a complete LxveOS firmware bundle"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser(
        "create", help="create a complete FirmwareArtifact@1 bundle"
    )
    create.add_argument("--source-commit", required=True)
    create.add_argument("--source-ref", required=True)
    create.add_argument("--build-id", required=True)
    create.add_argument("--version", required=True)
    create.add_argument("--built-at", required=True)
    create.add_argument("--build-root", required=True)
    create.add_argument("--output", required=True)
    verify = sub.add_parser(
        "verify", help="strictly verify a local FirmwareArtifact@1 bundle"
    )
    verify.add_argument("bundle")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "create":
            output = create_bundle(
                source_commit=args.source_commit,
                source_ref=args.source_ref,
                build_id=args.build_id,
                version=args.version,
                built_at=args.built_at,
                build_root=args.build_root,
                output=args.output,
            )
            print(f"[artifact:OK] created and verified {output}")
        else:
            manifest = verify_bundle(args.bundle)
            print(
                f"[artifact:OK] verified {len(manifest['boards'])} boards, "
                f"source={manifest['source']['commit']}"
            )
        return 0
    except (ArtifactError, OSError) as exc:
        print(f"[artifact:ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
