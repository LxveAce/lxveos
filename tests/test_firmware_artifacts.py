"""Synthetic, toolchain-free tests for the FirmwareArtifact@1 bundle contract."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import firmware_artifacts as artifacts  # noqa: E402


SOURCE_COMMIT = "0123456789abcdef0123456789abcdef01234567"
SOURCE_REF = "refs/heads/main"
BUILD_ID = "github-run-123-attempt-1"
VERSION = "0.1.0-m0"
BUILT_AT = "2026-09-06T12:34:56Z"


class FirmwareArtifactTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.tmp = Path(self._temporary.name)
        self.build_root = self.tmp / "build"
        self._bundle_counter = 0
        for index, board_id in enumerate(artifacts.REQUIRED_BOARDS):
            board = self.build_root / board_id
            board.mkdir(parents=True)
            # Distinct, non-empty bytes make cross-board swaps observable.
            (board / f"{board_id}-merged.bin").write_bytes(
                b"ESP-MERGED\x00" + bytes([index]) + board_id.encode("ascii")
            )
            # Deliberately references split images that are not packaged. The contract
            # keeps this file as provenance-only and never follows these paths.
            (board / "flasher_args.json").write_text(
                json.dumps(
                    {"flash_files": {"0x0": "bootloader.bin", "0x10000": "lxveos.bin"}}
                ),
                encoding="utf-8",
            )
            (board / "dependencies.lock").write_text(
                f"dependencies:\n  idf:\n    version: 6.0.2\ntarget: board-{index}\n",
                encoding="utf-8",
            )

    def tearDown(self) -> None:
        self._temporary.cleanup()

    def _create(self, name: str | None = None, **overrides) -> Path:
        if name is None:
            self._bundle_counter += 1
            name = f"bundle-{self._bundle_counter}"
        values = {
            "source_commit": SOURCE_COMMIT,
            "source_ref": SOURCE_REF,
            "build_id": BUILD_ID,
            "version": VERSION,
            "built_at": BUILT_AT,
            "build_root": self.build_root,
            "output": self.tmp / name,
            "project_root": ROOT,
        }
        values.update(overrides)
        return artifacts.create_bundle(**values)

    @staticmethod
    def _manifest(bundle: Path) -> dict:
        return json.loads(
            (bundle / artifacts.MANIFEST_NAME).read_text(encoding="utf-8")
        )

    @staticmethod
    def _write_manifest(bundle: Path, manifest: dict) -> None:
        (bundle / artifacts.MANIFEST_NAME).write_bytes(
            artifacts._canonical_json_bytes(manifest)
        )

    def _mutated_bundle(self, mutation) -> Path:
        bundle = self._create()
        manifest = self._manifest(bundle)
        mutation(manifest)
        self._write_manifest(bundle, manifest)
        return bundle

    def assert_invalid_manifest(self, mutation, contains: str | None = None) -> None:
        bundle = self._mutated_bundle(mutation)
        with self.assertRaises(artifacts.ArtifactError) as caught:
            artifacts.verify_bundle(bundle)
        if contains is not None:
            self.assertIn(contains, str(caught.exception))

    @staticmethod
    def _tree_bytes(root: Path) -> dict[str, bytes]:
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }

    def test_create_emits_complete_exact_contract_and_verifies(self) -> None:
        bundle = self._create()
        manifest_bytes = (bundle / artifacts.MANIFEST_NAME).read_bytes()
        self.assertTrue(manifest_bytes.endswith(b"\n"))
        self.assertNotIn(b"\r\n", manifest_bytes)

        manifest = artifacts.verify_bundle(bundle)
        self.assertEqual(manifest["schema"], "FirmwareArtifact@1")
        self.assertEqual(manifest["product"], {"id": "lxveos", "version": VERSION})
        self.assertEqual(
            manifest["source"],
            {
                "repository": "https://github.com/LxveAce/lxveos",
                "commit": SOURCE_COMMIT,
                "ref": SOURCE_REF,
            },
        )
        self.assertEqual(
            manifest["build"],
            {
                "id": BUILD_ID,
                "built_at": BUILT_AT,
                "toolchain": "esp-idf-v6.0.2",
            },
        )
        self.assertEqual(manifest["required_boards"], list(artifacts.REQUIRED_BOARDS))
        self.assertEqual(
            [row["board_id"] for row in manifest["boards"]],
            list(artifacts.REQUIRED_BOARDS),
        )
        self.assertEqual(
            {notice["kind"] for notice in manifest["notices"]}, artifacts.NOTICE_KINDS
        )

        source_boards = json.loads(
            (ROOT / "cyd_boards.json").read_text(encoding="utf-8")
        )["boards"]
        for row in manifest["boards"]:
            board_id = row["board_id"]
            source = source_boards[board_id]
            self.assertEqual(row["chip"], source["chip"])
            self.assertEqual(row["image_model"], "merged-single-bin")
            self.assertEqual(row["backend"], "esptool")
            self.assertEqual(len(row["segments"]), 1)
            self.assertEqual(row["segments"][0]["role"], "merged")
            self.assertEqual(row["segments"][0]["offset"], 0)
            self.assertFalse(row["build_metadata"]["flasher_args"]["operative"])
            self.assertEqual(
                row["evidence"],
                {
                    "built": {"status": "passed", "record": f"build:{BUILD_ID}"},
                    "flashed": {"status": "not_run", "record": None},
                    "booted": {"status": "not_run", "record": None},
                    "tested": {"status": "not_run", "record": None},
                },
            )

        # 1 manifest + board snapshot + 4 notices + 2 unique partitions +
        # three per-board files (merged, flasher_args, dependency lock).
        self.assertEqual(len(self._tree_bytes(bundle)), 1 + 1 + 4 + 2 + 3 * 6)

    def test_same_explicit_inputs_are_byte_deterministic(self) -> None:
        first = self._create("first")
        second = self._create("second")
        self.assertEqual(self._tree_bytes(first), self._tree_bytes(second))

    def test_uppercase_input_commit_is_canonicalized_and_invalid_commits_fail(
        self,
    ) -> None:
        bundle = self._create("upper", source_commit=SOURCE_COMMIT.upper())
        self.assertEqual(self._manifest(bundle)["source"]["commit"], SOURCE_COMMIT)
        for index, bad in enumerate(("a" * 39, "a" * 41, "g" * 40, "", 123)):
            with self.subTest(bad=bad):
                with self.assertRaises(artifacts.ArtifactError):
                    self._create(f"bad-commit-{index}", source_commit=bad)

    def test_explicit_identity_fields_are_required_and_built_at_is_utc_rfc3339(
        self,
    ) -> None:
        for index, changes in enumerate(
            (
                {"source_ref": ""},
                {"source_ref": " refs/heads/main"},
                {"build_id": ""},
                {"build_id": "build-id "},
                {"version": ""},
                {"version": " 0.1.0"},
                {"built_at": "2026-09-06T12:34:56+00:00"},
                {"built_at": "2026-02-30T12:34:56Z"},
            )
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(artifacts.ArtifactError):
                    self._create(f"bad-identity-{index}", **changes)

    def test_existing_output_is_never_replaced(self) -> None:
        output = self.tmp / "occupied"
        output.mkdir()
        sentinel = output / "keep.txt"
        sentinel.write_text("last-known-good", encoding="utf-8")
        with self.assertRaises(artifacts.ArtifactError):
            self._create("ignored", output=output)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "last-known-good")
        self.assertEqual(list(output.iterdir()), [sentinel])
        self.assertFalse(
            any(
                path.name.startswith(".occupied.staging-")
                for path in self.tmp.iterdir()
            )
        )

    def test_creation_failure_leaves_no_output_or_staging_residue(self) -> None:
        missing = self.build_root / artifacts.REQUIRED_BOARDS[-1] / "dependencies.lock"
        missing.unlink()
        output = self.tmp / "failed-output"
        with self.assertRaises(artifacts.ArtifactError):
            self._create("ignored", output=output)
        self.assertFalse(output.exists())
        self.assertFalse(
            any(
                path.name.startswith(".failed-output.staging-")
                for path in self.tmp.iterdir()
            )
        )

    def test_input_copy_detects_file_replacement_between_check_and_open(self) -> None:
        board_id = artifacts.REQUIRED_BOARDS[0]
        victim = self.build_root / board_id / f"{board_id}-merged.bin"
        replacement = self.tmp / "replacement.bin"
        replacement.write_bytes(b"attacker replacement")
        original_check = artifacts._require_regular_input
        swapped = False

        def check_then_swap(path, root, label):
            nonlocal swapped
            result = original_check(path, root, label)
            if Path(path) == victim and not swapped:
                os.replace(replacement, victim)
                swapped = True
            return result

        output = self.tmp / "toctou-output"
        with mock.patch.object(artifacts, "_require_regular_input", check_then_swap):
            with self.assertRaisesRegex(
                artifacts.ArtifactError, "changed between validation and open"
            ):
                self._create("ignored", output=output)
        self.assertTrue(swapped)
        self.assertFalse(output.exists())

    def test_verifier_detects_manifest_and_payload_replacement_during_open(
        self,
    ) -> None:
        for target_kind in ("manifest", "payload"):
            with self.subTest(target_kind=target_kind):
                bundle = self._create()
                manifest = self._manifest(bundle)
                victim = (
                    bundle / artifacts.MANIFEST_NAME
                    if target_kind == "manifest"
                    else bundle / manifest["boards"][0]["segments"][0]["path"]
                )
                replacement = self.tmp / f"{target_kind}-replacement"
                replacement.write_bytes(victim.read_bytes())
                original_check = artifacts._require_regular_input
                swapped = False

                def check_then_swap(path, root, label):
                    nonlocal swapped
                    result = original_check(path, root, label)
                    if Path(path) == victim and not swapped:
                        os.replace(replacement, victim)
                        swapped = True
                    return result

                with mock.patch.object(
                    artifacts, "_require_regular_input", check_then_swap
                ):
                    with self.assertRaisesRegex(
                        artifacts.ArtifactError, "changed between validation and open"
                    ):
                        artifacts.verify_bundle(bundle)
                self.assertTrue(swapped)

    def test_verifier_rejects_symlink_swap_after_payload_validation(self) -> None:
        bundle = self._create()
        manifest = self._manifest(bundle)
        victim = bundle / manifest["boards"][0]["segments"][0]["path"]
        external = self.tmp / "race-external.bin"
        external.write_bytes(victim.read_bytes())
        replacement = self.tmp / "race-link.bin"
        try:
            replacement.symlink_to(external)
        except OSError as exc:
            self.skipTest(f"symlink creation unavailable: {exc}")
        original_check = artifacts._require_regular_input
        swapped = False

        def check_then_swap(path, root, label):
            nonlocal swapped
            result = original_check(path, root, label)
            if Path(path) == victim and not swapped:
                victim.unlink()
                os.replace(replacement, victim)
                swapped = True
            return result

        with mock.patch.object(artifacts, "_require_regular_input", check_then_swap):
            with self.assertRaisesRegex(
                artifacts.ArtifactError, "cannot safely open|changed"
            ):
                artifacts.verify_bundle(bundle)
        self.assertTrue(swapped)

    def test_raced_in_output_is_not_replaced_at_promotion(self) -> None:
        output = self.tmp / "raced-output"
        original_promote = artifacts._promote_no_replace

        def race(stage, destination):
            destination.mkdir()
            (destination / "owner.txt").write_text("other process", encoding="utf-8")
            return original_promote(stage, destination)

        with mock.patch.object(artifacts, "_promote_no_replace", race):
            with self.assertRaisesRegex(artifacts.ArtifactError, "refusing to replace"):
                self._create("ignored", output=output)
        self.assertEqual(
            (output / "owner.txt").read_text(encoding="utf-8"), "other process"
        )
        self.assertFalse(
            any(
                path.name.startswith(".raced-output.staging-")
                for path in self.tmp.iterdir()
            )
        )

    def test_raced_in_empty_output_directory_is_not_replaced_at_promotion(
        self,
    ) -> None:
        output = self.tmp / "raced-empty-output"
        original_promote = artifacts._promote_no_replace
        raced_stat = None

        def race(stage, destination):
            nonlocal raced_stat
            destination.mkdir()
            raced_stat = destination.stat()
            return original_promote(stage, destination)

        with mock.patch.object(artifacts, "_promote_no_replace", race):
            with self.assertRaisesRegex(artifacts.ArtifactError, "refusing to replace"):
                self._create("ignored", output=output)

        self.assertIsNotNone(raced_stat)
        after = output.stat()
        self.assertTrue(output.is_dir())
        self.assertEqual(list(output.iterdir()), [])
        if raced_stat.st_ino and after.st_ino:
            self.assertTrue(os.path.samestat(raced_stat, after))
        self.assertFalse(
            any(
                path.name.startswith(".raced-empty-output.staging-")
                for path in self.tmp.iterdir()
            )
        )

    def test_generator_rejects_firmware_over_flash_and_oversized_metadata(
        self,
    ) -> None:
        board_id = artifacts.REQUIRED_BOARDS[0]
        image = self.build_root / board_id / f"{board_id}-merged.bin"
        with image.open("wb") as handle:
            handle.truncate(4 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(artifacts.ArtifactError, "size must be"):
            self._create("oversize-firmware")

        image.write_bytes(b"valid merged image")
        lock = self.build_root / board_id / "dependencies.lock"
        with lock.open("wb") as handle:
            handle.truncate(artifacts.MAX_METADATA_BYTES + 1)
        with self.assertRaisesRegex(artifacts.ArtifactError, "size must be"):
            self._create("oversize-metadata")

    def test_generator_rejects_unreasonable_snapshot_memory_sizes_before_copy(
        self,
    ) -> None:
        snapshot = json.loads((ROOT / "cyd_boards.json").read_text(encoding="utf-8"))
        board_id = artifacts.REQUIRED_BOARDS[0]
        snapshot["boards"][board_id]["flash_size"] = "1GB"
        project = self.tmp / "oversize-snapshot-project"
        project.mkdir()
        for _kind, source_name, _dest_name in artifacts.NOTICE_SPECS:
            shutil.copyfile(ROOT / source_name, project / source_name)
        shutil.copytree(ROOT / "partitions", project / "partitions")
        (project / "cyd_boards.json").write_bytes(
            artifacts._canonical_json_bytes(snapshot)
        )
        with self.assertRaisesRegex(artifacts.ArtifactError, "firmware limit"):
            self._create("oversize-snapshot", project_root=project)

    def test_unknown_schema_and_nonexact_top_level_are_rejected(self) -> None:
        self.assert_invalid_manifest(
            lambda m: m.__setitem__("schema", "FirmwareArtifact@2"),
            "unsupported schema",
        )
        self.assert_invalid_manifest(
            lambda m: m.__setitem__("unexpected", True), "keys differ"
        )
        self.assert_invalid_manifest(lambda m: m.pop("build"), "keys differ")

    def test_partial_extra_duplicate_and_case_colliding_boards_are_rejected(
        self,
    ) -> None:
        self.assert_invalid_manifest(lambda m: m["boards"].pop(), "exactly complete")

        def extra(m):
            row = deepcopy(m["boards"][0])
            row["board_id"] = "extra_board"
            m["boards"].append(row)

        self.assert_invalid_manifest(extra, "exactly complete")
        self.assert_invalid_manifest(
            lambda m: m["boards"].append(deepcopy(m["boards"][0])), "duplicate"
        )

        def case_collision(m):
            row = deepcopy(m["boards"][0])
            row["board_id"] = row["board_id"].upper()
            m["boards"].append(row)

        self.assert_invalid_manifest(case_collision, "case-colliding")
        self.assert_invalid_manifest(
            lambda m: m["required_boards"].pop(), "required_boards"
        )
        self.assert_invalid_manifest(
            lambda m: m["required_boards"].reverse(), "required_boards"
        )

    def test_traversal_absolute_windows_and_noncanonical_paths_are_rejected(
        self,
    ) -> None:
        paths = (
            "../escape.bin",
            "/absolute.bin",
            "C:/absolute.bin",
            "C:drive-relative.bin",
            "boards\\evil.bin",
            "metadata/a:b",
            "a//b",
        )
        for value in paths:
            with self.subTest(path=value):
                self.assert_invalid_manifest(
                    lambda m, value=value: m["boards"][0]["segments"][0].__setitem__(
                        "path", value
                    ),
                    "path",
                )

    def test_wrong_flash_contract_and_compatibility_metadata_are_rejected(self) -> None:
        mutations = (
            lambda m: m["boards"][0].__setitem__("image_model", "multi-file-offsets"),
            lambda m: m["boards"][0].__setitem__("backend", "other"),
            lambda m: m["boards"][0]["segments"][0].__setitem__("role", "app"),
            lambda m: m["boards"][0]["segments"][0].__setitem__("offset", 1),
            lambda m: m["boards"][0]["segments"].append(
                deepcopy(m["boards"][0]["segments"][0])
            ),
            lambda m: m["boards"][0].__setitem__("chip", "esp32s3"),
            lambda m: m["boards"][0].__setitem__("flash_size_bytes", 1),
            lambda m: m["boards"][0].__setitem__("psram_size_bytes", 1),
            lambda m: m["boards"][0]["build_metadata"]["flasher_args"].__setitem__(
                "operative", True
            ),
        )
        for index, mutation in enumerate(mutations):
            with self.subTest(index=index):
                self.assert_invalid_manifest(mutation)

        def wrong_partition(m):
            m["boards"][0]["partition"] = deepcopy(m["boards"][3]["partition"])

        self.assert_invalid_manifest(wrong_partition, "partition.path")

    def test_invalid_commit_toolchain_product_and_build_identity_are_rejected(
        self,
    ) -> None:
        mutations = (
            lambda m: m["source"].__setitem__("commit", "A" * 40),
            lambda m: m["source"].__setitem__("commit", "a" * 39),
            lambda m: m["source"].__setitem__(
                "repository", "https://example.invalid/lxveos"
            ),
            lambda m: m["source"].__setitem__("ref", ""),
            lambda m: m["source"].__setitem__("ref", " refs/heads/main"),
            lambda m: m["product"].__setitem__("id", "other"),
            lambda m: m["product"].__setitem__("version", "0.1.0 "),
            lambda m: m["build"].__setitem__("id", " build"),
            lambda m: m["build"].__setitem__("toolchain", "esp-idf-v6.0.3"),
            lambda m: m["build"].__setitem__("built_at", "yesterday"),
        )
        for index, mutation in enumerate(mutations):
            with self.subTest(index=index):
                self.assert_invalid_manifest(mutation)

    def test_evidence_keys_statuses_and_records_are_strict(self) -> None:
        mutations = (
            lambda m: m["boards"][0]["evidence"]["built"].__setitem__(
                "status", "verified"
            ),
            lambda m: m["boards"][0]["evidence"]["built"].__setitem__("record", None),
            lambda m: m["boards"][0]["evidence"]["flashed"].__setitem__(
                "record", "claim"
            ),
            lambda m: m["boards"][0]["evidence"]["built"].__setitem__(
                "record", " build:record"
            ),
            lambda m: m["boards"][0]["evidence"].pop("tested"),
            lambda m: m["boards"][0]["evidence"].__setitem__(
                "radio_tested", {"status": "not_run", "record": None}
            ),
            lambda m: m["boards"][0]["evidence"]["built"].__setitem__("extra", True),
        )
        for index, mutation in enumerate(mutations):
            with self.subTest(index=index):
                self.assert_invalid_manifest(mutation)

    def test_missing_extra_size_and_hash_tamper_are_rejected(self) -> None:
        bundle = self._create()
        segment = self._manifest(bundle)["boards"][0]["segments"][0]
        (bundle / segment["path"]).unlink()
        with self.assertRaisesRegex(artifacts.ArtifactError, "missing"):
            artifacts.verify_bundle(bundle)

        bundle = self._create()
        (bundle / "unexpected.txt").write_text("extra", encoding="utf-8")
        with self.assertRaisesRegex(artifacts.ArtifactError, "extra"):
            artifacts.verify_bundle(bundle)

        bundle = self._create()
        (bundle / "unexpected-empty-directory").mkdir()
        with self.assertRaisesRegex(artifacts.ArtifactError, "directory set differs"):
            artifacts.verify_bundle(bundle)

        bundle = self._create()
        segment = self._manifest(bundle)["boards"][0]["segments"][0]
        with (bundle / segment["path"]).open("ab") as handle:
            handle.write(b"tamper")
        with self.assertRaisesRegex(artifacts.ArtifactError, "size mismatch"):
            artifacts.verify_bundle(bundle)

        bundle = self._create()
        manifest = self._manifest(bundle)
        segment = manifest["boards"][0]["segments"][0]
        segment_path = bundle / segment["path"]
        flash_size = manifest["boards"][0]["flash_size_bytes"]
        with segment_path.open("wb") as handle:
            handle.truncate(flash_size + 1)
        segment["size"] = flash_size + 1
        segment["sha256"] = artifacts._sha256_file(segment_path)
        self._write_manifest(bundle, manifest)
        with self.assertRaisesRegex(artifacts.ArtifactError, "size exceeds"):
            artifacts.verify_bundle(bundle)

        self.assert_invalid_manifest(
            lambda m: m["boards"][0]["segments"][0].__setitem__("sha256", "0" * 64),
            "SHA-256 mismatch",
        )

        bundle = self._create()
        lock = self._manifest(bundle)["boards"][0]["build_metadata"][
            "dependencies_lock"
        ]
        with (bundle / lock["path"]).open("ab") as handle:
            handle.write(b"tamper")
        with self.assertRaisesRegex(artifacts.ArtifactError, "size mismatch"):
            artifacts.verify_bundle(bundle)

    def test_notice_set_and_board_manifest_snapshot_are_verified(self) -> None:
        self.assert_invalid_manifest(
            lambda m: m["notices"][1].__setitem__("kind", m["notices"][0]["kind"]),
            "exactly once",
        )
        self.assert_invalid_manifest(
            lambda m: m["board_manifest"].__setitem__("version", "wrong"),
            "does not match",
        )

        # Even if an attacker recomputes the snapshot's own file record, board
        # compatibility is independently derived from its packaged contents.
        bundle = self._create()
        manifest = self._manifest(bundle)
        snapshot_path = bundle / manifest["board_manifest"]["path"]
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        snapshot["boards"][artifacts.REQUIRED_BOARDS[0]]["flash_size"] = "8MB"
        snapshot_bytes = artifacts._canonical_json_bytes(snapshot)
        snapshot_path.write_bytes(snapshot_bytes)
        manifest["board_manifest"]["size"] = len(snapshot_bytes)
        manifest["board_manifest"]["sha256"] = hashlib.sha256(
            snapshot_bytes
        ).hexdigest()
        self._write_manifest(bundle, manifest)
        with self.assertRaisesRegex(artifacts.ArtifactError, "flash_size_bytes"):
            artifacts.verify_bundle(bundle)

        bundle = self._create()
        manifest = self._manifest(bundle)
        snapshot_path = bundle / manifest["board_manifest"]["path"]
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        snapshot["extra"] = "not part of the snapshot contract"
        snapshot_bytes = artifacts._canonical_json_bytes(snapshot)
        snapshot_path.write_bytes(snapshot_bytes)
        manifest["board_manifest"]["size"] = len(snapshot_bytes)
        manifest["board_manifest"]["sha256"] = hashlib.sha256(
            snapshot_bytes
        ).hexdigest()
        self._write_manifest(bundle, manifest)
        with self.assertRaisesRegex(
            artifacts.ArtifactError, "board manifest keys differ"
        ):
            artifacts.verify_bundle(bundle)

        bundle = self._create()
        manifest = self._manifest(bundle)
        snapshot_path = bundle / manifest["board_manifest"]["path"]
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        snapshot["boards"][artifacts.REQUIRED_BOARDS[0]]["psram_size"] = "2MB"
        snapshot_bytes = artifacts._canonical_json_bytes(snapshot)
        snapshot_path.write_bytes(snapshot_bytes)
        manifest["board_manifest"]["size"] = len(snapshot_bytes)
        manifest["board_manifest"]["sha256"] = hashlib.sha256(
            snapshot_bytes
        ).hexdigest()
        self._write_manifest(bundle, manifest)
        with self.assertRaisesRegex(artifacts.ArtifactError, "must be absent"):
            artifacts.verify_bundle(bundle)

    def test_flasher_args_is_provenance_only_and_split_files_are_extra(self) -> None:
        bundle = self._create()
        row = self._manifest(bundle)["boards"][0]
        self.assertFalse(row["build_metadata"]["flasher_args"]["operative"])
        self.assertEqual(row["segments"][0]["role"], "merged")
        split = bundle / "boards" / row["board_id"] / "bootloader.bin"
        split.write_bytes(b"not-operative")
        with self.assertRaisesRegex(artifacts.ArtifactError, "extra"):
            artifacts.verify_bundle(bundle)

    def test_duplicate_json_keys_are_rejected(self) -> None:
        bundle = self._create()
        manifest_path = bundle / artifacts.MANIFEST_NAME
        text = manifest_path.read_text(encoding="utf-8")
        text = text.replace(
            '  "schema": "FirmwareArtifact@1"',
            '  "schema": "FirmwareArtifact@1",\n  "schema": "FirmwareArtifact@1"',
            1,
        )
        manifest_path.write_text(text, encoding="utf-8", newline="\n")
        with self.assertRaisesRegex(
            artifacts.ArtifactError, "duplicate JSON object key"
        ):
            artifacts.verify_bundle(bundle)

    def test_nonfinite_json_numbers_are_rejected(self) -> None:
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant):
                bundle = self._create()
                manifest_path = bundle / artifacts.MANIFEST_NAME
                text = manifest_path.read_text(encoding="utf-8")
                text, count = re.subn(
                    r'("size": )\d+', rf"\g<1>{constant}", text, count=1
                )
                self.assertEqual(count, 1)
                manifest_path.write_text(text, encoding="utf-8", newline="\n")
                with self.assertRaisesRegex(
                    artifacts.ArtifactError, "non-finite JSON number"
                ):
                    artifacts.verify_bundle(bundle)

    def test_json_nesting_and_huge_integer_failures_are_normalized(self) -> None:
        malformed_documents = (
            b"[" * (artifacts.MAX_JSON_NESTING + 1)
            + b"0"
            + b"]" * (artifacts.MAX_JSON_NESTING + 1),
            b'{"value":' + b"9" * 5000 + b"}",
        )
        for raw in malformed_documents:
            with self.subTest(prefix=raw[:16]):
                bundle = self._create()
                (bundle / artifacts.MANIFEST_NAME).write_bytes(raw)
                with self.assertRaises(artifacts.ArtifactError):
                    artifacts.verify_bundle(bundle)

    def test_symlink_in_bundle_is_rejected(self) -> None:
        bundle = self._create()
        segment = self._manifest(bundle)["boards"][0]["segments"][0]
        segment_path = bundle / segment["path"]
        external = self.tmp / "outside.bin"
        shutil.copyfile(segment_path, external)
        segment_path.unlink()
        try:
            segment_path.symlink_to(external)
        except OSError as exc:
            self.skipTest(f"symlink creation unavailable: {exc}")
        with self.assertRaisesRegex(artifacts.ArtifactError, "symlink/reparse"):
            artifacts.verify_bundle(bundle)

    @unittest.skipIf(
        os.path.normcase("A") == os.path.normcase("a"), "case-insensitive filesystem"
    )
    def test_case_colliding_empty_dirs_are_rejected_on_case_sensitive_filesystem(
        self,
    ) -> None:
        bundle = self._create()
        collision_dir = bundle / "METADATA"
        collision_dir.mkdir()
        with self.assertRaisesRegex(artifacts.ArtifactError, "case-colliding paths"):
            artifacts.verify_bundle(bundle)

    def test_symlink_build_input_is_rejected_and_output_remains_absent(self) -> None:
        board_id = artifacts.REQUIRED_BOARDS[0]
        image = self.build_root / board_id / f"{board_id}-merged.bin"
        external = self.tmp / "external-input.bin"
        shutil.copyfile(image, external)
        image.unlink()
        try:
            image.symlink_to(external)
        except OSError as exc:
            self.skipTest(f"symlink creation unavailable: {exc}")
        output = self.tmp / "symlink-input-output"
        with self.assertRaisesRegex(artifacts.ArtifactError, "symlink/reparse"):
            self._create("ignored", output=output)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
