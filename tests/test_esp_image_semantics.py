"""Adversarial, toolchain-free tests for LxveOS ESP image semantics."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
import hashlib
import json
from pathlib import Path
import struct
import sys
import unittest


ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import esp_image_semantics as semantics  # noqa: E402
from esp_image_fixtures import (  # noqa: E402
    build_esp_image,
    build_merged_image,
    flasher_args_bytes,
    partition_csv_bytes,
    partition_csv_generator_parity_witnesses,
    refresh_image_integrity,
    refresh_partition_md5,
)


MIB = 1024 * 1024


class EspImageSemanticTests(unittest.TestCase):
    def _inputs(self, chip: str, flash_size_bytes: int):
        return (
            build_merged_image(chip=chip, flash_size_bytes=flash_size_bytes),
            partition_csv_bytes(flash_size_bytes),
            flasher_args_bytes(chip=chip, flash_size_bytes=flash_size_bytes),
        )

    def _validate(
        self,
        chip: str,
        flash_size_bytes: int,
        *,
        merged: bytes | bytearray | None = None,
        csv: bytes | bytearray | None = None,
        flasher: bytes | bytearray | None = None,
    ) -> semantics.MergedImageInfo:
        built, default_csv, default_flasher = self._inputs(chip, flash_size_bytes)
        return semantics.validate_lxveos_idf602_merged(
            built if merged is None else merged,
            chip=chip,
            flash_size_bytes=flash_size_bytes,
            partition_csv=default_csv if csv is None else csv,
            flasher_args=default_flasher if flasher is None else flasher,
        )

    def assert_merged_invalid(
        self,
        chip: str,
        flash_size_bytes: int,
        *,
        contains: str | None = None,
        **values,
    ) -> None:
        with self.assertRaises(semantics.SemanticValidationError) as caught:
            self._validate(chip, flash_size_bytes, **values)
        if contains is not None:
            self.assertIn(contains, str(caught.exception))

    def test_positive_board_layout_matrix_and_immutable_summary(self) -> None:
        cases = (
            ("esp32", 4 * MIB, 0x1000, 0x10000, "factory", 0),
            ("esp32", 8 * MIB, 0x1000, 0x20000, "ota_0", 0),
            ("esp32s3", 8 * MIB, 0x0000, 0x20000, "ota_0", 9),
        )
        for chip, flash, boot, app, name, chip_id in cases:
            with self.subTest(chip=chip, flash=flash):
                blob, csv, flasher = self._inputs(chip, flash)
                info = semantics.validate_merged_image(
                    blob,
                    chip=chip,
                    flash_size_bytes=flash,
                    partition_csv=csv,
                    flasher_args=flasher,
                )
                self.assertEqual(info.bootloader_offset, boot)
                self.assertEqual(info.application.start, app)
                self.assertEqual(info.app_partition.name, name)
                self.assertEqual(info.application.chip_id, chip_id)
                self.assertEqual(info.application_descriptor.project_name, "lxveos")
                self.assertEqual(info.application_descriptor.idf_version, "v6.0.2")
                self.assertEqual(
                    info.application_descriptor.min_efuse_block_revision, 0
                )
                self.assertEqual(
                    info.application_descriptor.max_efuse_block_revision,
                    99 if chip_id == 0 else 199,
                )
                self.assertEqual(info.application_descriptor.mmu_page_size, 0x10000)
                with self.assertRaises(FrozenInstanceError):
                    info.chip = "changed"  # type: ignore[misc]

    def test_fixture_layouts_match_the_committed_partition_csvs(self) -> None:
        for flash, filename in (
            (4 * MIB, "partitions_4mb_single.csv"),
            (8 * MIB, "partitions_8mb_ota.csv"),
        ):
            with self.subTest(filename=filename):
                committed = (ROOT / "partitions" / filename).read_bytes()
                self.assertEqual(
                    semantics.parse_partition_csv(committed),
                    semantics.parse_partition_csv(partition_csv_bytes(flash)),
                )

    def test_named_policy_rejects_unsupported_chip_flash_pair(self) -> None:
        self.assert_merged_invalid(
            "esp32s3", 4 * MIB, contains="ESP32-S3 board policy requires 8 MiB"
        )

    def test_aligned_cursor_uses_next_block_byte_fifteen(self) -> None:
        image = build_esp_image(chip_id=0, flash_size_code=2, kind="app")
        # Header + first segment header + 256-byte descriptor = 288, exactly
        # aligned. The checksum is at 303, after fifteen zero padding bytes.
        self.assertEqual(24 + 8 + 256, 288)
        self.assertEqual(image[288:303], b"\x00" * 15)
        info = semantics.validate_esp_image(
            image,
            image_offset=0,
            region_end=len(image),
            expected_chip_id=0,
            expected_flash_size_code=2,
            kind="app",
        )
        self.assertEqual(info.end, 336)

    def test_zero_length_segment_is_valid(self) -> None:
        image = build_esp_image(
            chip_id=9,
            flash_size_code=3,
            kind="app",
            extra_segments=((0, b""),),
        )
        info = semantics.validate_esp_image(
            image,
            image_offset=0,
            region_end=len(image),
            expected_chip_id=9,
            expected_flash_size_code=3,
            kind="app",
        )
        self.assertEqual(info.segments[1].data_length, 0)

        reserved = build_merged_image(
            chip="esp32",
            flash_size_bytes=8 * MIB,
            app_extra_segments=((0, b""),),
        )
        self._validate("esp32", 8 * MIB, merged=reserved)

        mapped = build_merged_image(
            chip="esp32",
            flash_size_bytes=8 * MIB,
            app_extra_segments=((0x3F400004, b""),),
        )
        self.assert_merged_invalid(
            "esp32", 8 * MIB, merged=mapped, contains="MMU alignment"
        )

    def test_low_level_spi_expectations_are_configurable(self) -> None:
        image = bytearray(build_esp_image(chip_id=0, flash_size_code=2, kind="app"))
        image[2] = 0
        image[3] = 2 << 4
        refresh_image_integrity(image, 0)
        info = semantics.validate_esp_image(
            image,
            image_offset=0,
            region_end=len(image),
            expected_chip_id=0,
            expected_flash_size_code=2,
            expected_mode=0,
            expected_frequency=0,
            kind="app",
        )
        self.assertEqual((info.spi_mode, info.flash_freq_code), (0, 0))

    def test_low_level_parser_rejects_header_policy_mismatches(self) -> None:
        mutations = (
            (0, 0x00, "magic"),
            (1, 0, "segment count"),
            (1, 17, "segment count"),
            (2, 0, "SPI mode"),
            (3, 0x20, "frequency"),
            (3, 0x3F, "flash-size"),
            (12, 9, "chip ID"),
            (23, 0, "hash-appended"),
            (23, 2, "hash-appended"),
        )
        for offset, value, expected in mutations:
            with self.subTest(offset=offset, value=value):
                image = bytearray(
                    build_esp_image(chip_id=0, flash_size_code=2, kind="app")
                )
                image[offset] = value
                with self.assertRaisesRegex(
                    semantics.SemanticValidationError, expected
                ):
                    semantics.validate_esp_image(
                        image,
                        image_offset=0,
                        region_end=len(image),
                        expected_chip_id=0,
                        expected_flash_size_code=2,
                        kind="app",
                    )

    def test_low_level_parser_rejects_truncation_at_each_structure(self) -> None:
        image = build_esp_image(chip_id=0, flash_size_code=2, kind="app")
        cuts = (1, 7, 8, 12, 23, 24, 27, 31, 32, 100, len(image) - 33, len(image) - 1)
        for cut in cuts:
            with self.subTest(cut=cut):
                with self.assertRaises(semantics.SemanticValidationError):
                    semantics.validate_esp_image(
                        image[:cut],
                        image_offset=0,
                        region_end=cut,
                        expected_chip_id=0,
                        expected_flash_size_code=2,
                        kind="app",
                    )

    def test_segment_length_alignment_and_bound_are_enforced(self) -> None:
        for length, expected in ((3, "four-byte"), (0x1000000, "below 16 MiB")):
            with self.subTest(length=length):
                image = bytearray(
                    build_esp_image(chip_id=0, flash_size_code=2, kind="app")
                )
                struct.pack_into("<I", image, 28, length)
                with self.assertRaisesRegex(
                    semantics.SemanticValidationError, expected
                ):
                    semantics.validate_esp_image(
                        image,
                        image_offset=0,
                        region_end=len(image),
                        expected_chip_id=0,
                        expected_flash_size_code=2,
                        kind="app",
                    )

    def test_footer_zero_padding_xor_and_sha_are_independently_checked(self) -> None:
        base = build_esp_image(chip_id=0, flash_size_code=2, kind="app")

        padding = bytearray(base)
        padding[288] = 1
        refresh_image_integrity(padding, 0)
        with self.assertRaisesRegex(semantics.SemanticValidationError, "padding"):
            semantics.validate_esp_image(
                padding,
                image_offset=0,
                region_end=len(padding),
                expected_chip_id=0,
                expected_flash_size_code=2,
                kind="app",
            )

        checksum = bytearray(base)
        checksum[303] ^= 1
        with self.assertRaisesRegex(semantics.SemanticValidationError, "XOR"):
            semantics.validate_esp_image(
                checksum,
                image_offset=0,
                region_end=len(checksum),
                expected_chip_id=0,
                expected_flash_size_code=2,
                kind="app",
            )

        digest = bytearray(base)
        digest[-1] ^= 1
        with self.assertRaisesRegex(semantics.SemanticValidationError, "SHA-256"):
            semantics.validate_esp_image(
                digest,
                image_offset=0,
                region_end=len(digest),
                expected_chip_id=0,
                expected_flash_size_code=2,
                kind="app",
            )

    def test_mapped_segment_four_byte_shift_fails_for_both_chips(self) -> None:
        for chip in ("esp32", "esp32s3"):
            with self.subTest(chip=chip):
                merged = bytearray(
                    build_merged_image(chip=chip, flash_size_bytes=8 * MIB)
                )
                app_offset = 0x20000
                address = struct.unpack_from("<I", merged, app_offset + 24)[0]
                struct.pack_into("<I", merged, app_offset + 24, address + 4)
                refresh_image_integrity(merged, app_offset)
                self.assert_merged_invalid(
                    chip,
                    8 * MIB,
                    merged=merged,
                    contains="MMU alignment",
                )

    def test_nonempty_mapped_segment_must_fit_entirely_in_its_range(self) -> None:
        for chip, range_end in (("esp32", 0x3F800000), ("esp32s3", 0x3E000000)):
            with self.subTest(chip=chip):
                # The third segment's absolute data offset is app+0x170. Its
                # load address has the same 64 KiB residue, so only the range-end
                # crossing distinguishes this from a valid mapped segment.
                merged = build_merged_image(
                    chip=chip,
                    flash_size_bytes=8 * MIB,
                    app_extra_segments=((range_end - 0x10000 + 0x170, b"A" * 0x10000),),
                )
                self.assert_merged_invalid(
                    chip,
                    8 * MIB,
                    merged=merged,
                    contains="not contained in its mapped range",
                )

    def test_named_policy_entrypoint_must_be_in_a_nonempty_segment(self) -> None:
        for label, image_offset in (("bootloader", 0x1000), ("app", 0x10000)):
            with self.subTest(label=label):
                merged = bytearray(
                    build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)
                )
                struct.pack_into("<I", merged, image_offset + 4, 0)
                refresh_image_integrity(merged, image_offset)
                self.assert_merged_invalid(
                    "esp32",
                    4 * MIB,
                    merged=merged,
                    contains=f"{label} entry point",
                )

    def test_app_descriptor_segment_zero_must_be_target_drom(self) -> None:
        merged = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        struct.pack_into("<I", merged, 0x10000 + 24, 0x3FFB0000)
        refresh_image_integrity(merged, 0x10000)
        self.assert_merged_invalid(
            "esp32", 4 * MIB, merged=merged, contains="segment 0"
        )

    def test_named_revision_order_honors_unbounded_maximum_sentinels(self) -> None:
        invalid = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        struct.pack_into("<H", invalid, 0x10000 + 15, 400)
        struct.pack_into("<H", invalid, 0x10000 + 17, 399)
        refresh_image_integrity(invalid, 0x10000)
        self.assert_merged_invalid(
            "esp32", 4 * MIB, merged=invalid, contains="revision"
        )

        for maximum in (0, 0xFFFF):
            with self.subTest(maximum=maximum):
                unbounded = bytearray(
                    build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)
                )
                struct.pack_into("<H", unbounded, 0x10000 + 15, 400)
                struct.pack_into("<H", unbounded, 0x10000 + 17, maximum)
                refresh_image_integrity(unbounded, 0x10000)
                self._validate("esp32", 4 * MIB, merged=unbounded)

    def test_app_efuse_block_revision_order_and_sentinels(self) -> None:
        app_offset = 0x20000
        descriptor_offset = app_offset + 32
        invalid = bytearray(
            build_merged_image(chip="esp32s3", flash_size_bytes=8 * MIB)
        )
        struct.pack_into("<HH", invalid, descriptor_offset + 176, 200, 199)
        refresh_image_integrity(invalid, app_offset)
        self.assert_merged_invalid(
            "esp32s3", 8 * MIB, merged=invalid, contains="eFuse block revision"
        )

        for minimum, maximum in (
            (200, 0),
            (200, 0xFFFF),
            (0, 199),
            (0xFFFF, 199),
        ):
            with self.subTest(minimum=minimum, maximum=maximum):
                unbounded = bytearray(
                    build_merged_image(chip="esp32s3", flash_size_bytes=8 * MIB)
                )
                struct.pack_into(
                    "<HH",
                    unbounded,
                    descriptor_offset + 176,
                    minimum,
                    maximum,
                )
                refresh_image_integrity(unbounded, app_offset)
                info = self._validate("esp32s3", 8 * MIB, merged=unbounded)
                self.assertEqual(
                    (
                        info.application_descriptor.min_efuse_block_revision,
                        info.application_descriptor.max_efuse_block_revision,
                    ),
                    (minimum, maximum),
                )

    def test_named_policy_rejects_other_app_mmu_page_size(self) -> None:
        merged = bytearray(build_merged_image(chip="esp32s3", flash_size_bytes=8 * MIB))
        merged[0x20000 + 32 + 180] = 15
        refresh_image_integrity(merged, 0x20000)
        self.assert_merged_invalid(
            "esp32s3", 8 * MIB, merged=merged, contains="MMU page-size"
        )

    def test_bootloader_and_application_descriptors_are_strict(self) -> None:
        mutations = (
            (0x1000 + 32, b"\x51", "bootloader descriptor magic"),
            (0x1000 + 32 + 8, b"v6.0.1\x00", "bootloader descriptor idf_ver"),
            (0x10000 + 32, b"\x00\x00\x00\x00", "app descriptor magic"),
            (0x10000 + 32 + 16, b"\x00", "app descriptor version"),
            (0x10000 + 32 + 48, b"other\x00", "project_name"),
            (0x10000 + 32 + 112, b"v6.0.1\x00", "app descriptor idf_ver"),
        )
        for offset, replacement, expected in mutations:
            with self.subTest(expected=expected):
                merged = bytearray(
                    build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)
                )
                merged[offset : offset + len(replacement)] = replacement
                image_offset = 0x1000 if offset < 0x10000 else 0x10000
                refresh_image_integrity(merged, image_offset)
                self.assert_merged_invalid(
                    "esp32", 4 * MIB, merged=merged, contains=expected
                )

    def test_fixed_descriptor_strings_require_nul_and_zero_padding(self) -> None:
        for replacement, expected in (
            (b"A" * 32, "NUL-terminated"),
            (b"valid\x00hidden" + b"\x00" * 20, "after its terminator"),
        ):
            with self.subTest(expected=expected):
                merged = bytearray(
                    build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)
                )
                start = 0x10000 + 32 + 16
                merged[start : start + 32] = replacement
                refresh_image_integrity(merged, 0x10000)
                self.assert_merged_invalid(
                    "esp32", 4 * MIB, merged=merged, contains=expected
                )

    def test_partition_md5_prefix_duplicate_and_sector_tail_are_rejected(self) -> None:
        md5_offset = 0x8000 + 4 * 32
        cases: list[tuple[str, bytearray]] = []

        malformed = bytearray(
            build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)
        )
        malformed[md5_offset + 2] = 0
        cases.append(("malformed MD5", malformed))

        duplicate = bytearray(
            build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)
        )
        duplicate[md5_offset + 32 : md5_offset + 64] = duplicate[
            md5_offset : md5_offset + 32
        ]
        cases.append(("end marker/padding", duplicate))

        tail = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        tail[0x8C00] = 0
        cases.append(("sector tail", tail))

        for expected, merged in cases:
            with self.subTest(expected=expected):
                self.assert_merged_invalid(
                    "esp32", 4 * MIB, merged=merged, contains=expected
                )

    def test_partition_binary_csv_mismatch_survives_recomputed_md5(self) -> None:
        merged = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        struct.pack_into("<I", merged, 0x8000 + 8, 0xA000)
        refresh_partition_md5(merged)
        self.assert_merged_invalid(
            "esp32", 4 * MIB, merged=merged, contains="does not exactly match"
        )

    def test_full_partition_layout_is_pinned_even_when_csv_and_md5_agree(self) -> None:
        for flash in (4 * MIB, 8 * MIB):
            with self.subTest(flash=flash):
                merged = bytearray(
                    build_merged_image(chip="esp32", flash_size_bytes=flash)
                )
                struct.pack_into("<I", merged, 0x8000 + 8, 0x5000)
                refresh_partition_md5(merged)
                csv = partition_csv_bytes(flash).replace(b"0x6000", b"0x5000", 1)
                self.assert_merged_invalid(
                    "esp32",
                    flash,
                    merged=merged,
                    csv=csv,
                    contains="full current LxveOS layout",
                )

    def test_partition_type_subtype_and_current_flags_are_restricted(self) -> None:
        ptype = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        ptype[0x8000 + 3 * 32 + 2] = 0x7E
        refresh_partition_md5(ptype)
        self.assert_merged_invalid(
            "esp32",
            4 * MIB,
            merged=ptype,
            csv=partition_csv_bytes(4 * MIB).replace(
                b"storage, data, fat", b"storage, 0x7e, 0x81"
            ),
            contains="unsupported type",
        )

        subtype = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        subtype[0x8000 + 3 * 32 + 3] = 0xFE
        refresh_partition_md5(subtype)
        self.assert_merged_invalid(
            "esp32",
            4 * MIB,
            merged=subtype,
            csv=partition_csv_bytes(4 * MIB).replace(b"fat", b"0xfe"),
            contains="unsupported subtype",
        )

        flags = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        struct.pack_into("<I", flags, 0x8000 + 28, 1)
        refresh_partition_md5(flags)
        self.assert_merged_invalid(
            "esp32",
            4 * MIB,
            merged=flags,
            csv=partition_csv_bytes(4 * MIB).replace(
                b"0x6000\n", b"0x6000, encrypted\n", 1
            ),
            contains="flags must be zero",
        )

    def test_partition_overlap_unaligned_and_out_of_flash_are_rejected(self) -> None:
        cases = (
            (0x8000 + 32 + 4, 0xA000, b"0xf000", b"0xa000", "overlaps"),
            (0x8000 + 4, 0x9001, b"0x9000", b"0x9001", "sector-aligned"),
            (
                0x8000 + 3 * 32 + 4,
                0x400000,
                b"0x2E0000",
                b"0x400000",
                "exceeds declared flash",
            ),
        )
        for binary_offset, value, old_csv, new_csv, expected in cases:
            with self.subTest(expected=expected):
                merged = bytearray(
                    build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)
                )
                struct.pack_into("<I", merged, binary_offset, value)
                refresh_partition_md5(merged)
                csv = partition_csv_bytes(4 * MIB).replace(old_csv, new_csv)
                self.assert_merged_invalid(
                    "esp32", 4 * MIB, merged=merged, csv=csv, contains=expected
                )

    def test_every_physically_present_nonpayload_interval_must_be_erased(self) -> None:
        cases: list[tuple[str, int, bytearray, str]] = []

        prefix = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        prefix[0] = 0
        cases.append(("esp32", 4 * MIB, prefix, "leading prefix"))

        ota_metadata = bytearray(
            build_merged_image(chip="esp32s3", flash_size_bytes=8 * MIB)
        )
        ota_metadata[0xF000] = 0
        cases.append(("esp32s3", 8 * MIB, ota_metadata, "unpopulated"))

        ota1 = bytearray(build_merged_image(chip="esp32s3", flash_size_bytes=8 * MIB))
        ota1.extend(b"\xff" * (0x2C0001 - len(ota1)))
        ota1[0x2C0000] = 0xE9
        cases.append(("esp32s3", 8 * MIB, ota1, "trailing"))

        beyond_app_partition = bytearray(
            build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)
        )
        beyond_app_partition.extend(b"\xff" * (0x2E0001 - len(beyond_app_partition)))
        beyond_app_partition[0x2E0000] = 1
        cases.append(("esp32", 4 * MIB, beyond_app_partition, "trailing"))

        for chip, flash, merged, expected in cases:
            with self.subTest(chip=chip, expected=expected):
                self.assert_merged_invalid(
                    chip, flash, merged=merged, contains=expected
                )

    def test_short_merge_exact_app_end_and_erased_extension_are_valid(self) -> None:
        for chip, flash in (("esp32", 4 * MIB), ("esp32s3", 8 * MIB)):
            with self.subTest(chip=chip, mode="short"):
                merged = build_merged_image(chip=chip, flash_size_bytes=flash)
                info = self._validate(chip, flash, merged=merged)
                self.assertEqual(info.application.end, len(merged))
            with self.subTest(chip=chip, mode="erased-extension"):
                extended = merged + b"\xff" * 257
                self._validate(chip, flash, merged=extended)

    def test_missing_and_partition_overflowing_app_are_rejected(self) -> None:
        missing = build_merged_image(chip="esp32", flash_size_bytes=4 * MIB)[:0x10000]
        self.assert_merged_invalid(
            "esp32", 4 * MIB, merged=missing, contains="does not contain"
        )

        overflow = bytearray(build_merged_image(chip="esp32", flash_size_bytes=4 * MIB))
        struct.pack_into("<I", overflow, 0x10000 + 28, 0x2D0000)
        self.assert_merged_invalid(
            "esp32", 4 * MIB, merged=overflow, contains="exceeds its caller"
        )

    def test_flasher_metadata_must_agree_but_paths_are_never_opened(self) -> None:
        base = json.loads(flasher_args_bytes(chip="esp32", flash_size_bytes=4 * MIB))
        mutations = (
            (
                lambda value: value["flash_settings"].__setitem__("flash_mode", "qio"),
                "settings",
            ),
            (
                lambda value: value["extra_esptool_args"].__setitem__(
                    "chip", "esp32s3"
                ),
                "chip",
            ),
            (
                lambda value: value["extra_esptool_args"].__setitem__(
                    "after", "no-reset"
                ),
                "reset policy",
            ),
            (
                lambda value: value["extra_esptool_args"].__setitem__("stub", False),
                "stub",
            ),
            (lambda value: value["bootloader"].__setitem__("offset", "0x0"), "offset"),
            (
                lambda value: value["flash_files"].__setitem__(
                    "0x300000", "C:/must/not/be/opened.bin"
                ),
                "flash_files offsets",
            ),
            (
                lambda value: value["app"].__setitem__("encrypted", "true"),
                "plaintext",
            ),
        )
        for mutation, expected in mutations:
            with self.subTest(expected=expected):
                value = json.loads(json.dumps(base))
                mutation(value)
                raw = json.dumps(value).encode()
                self.assert_merged_invalid(
                    "esp32", 4 * MIB, flasher=raw, contains=expected
                )

    def test_flasher_json_duplicate_keys_and_semantic_offset_aliases_fail(self) -> None:
        duplicate = b'{"write_flash_args":[],"write_flash_args":[]}'
        self.assert_merged_invalid(
            "esp32", 4 * MIB, flasher=duplicate, contains="duplicate JSON key"
        )

        value = json.loads(flasher_args_bytes(chip="esp32", flash_size_bytes=4 * MIB))
        value["flash_files"]["4096"] = "alias.bin"
        self.assert_merged_invalid(
            "esp32",
            4 * MIB,
            flasher=json.dumps(value).encode(),
            contains="repeats normalized offset",
        )

    def test_flasher_offsets_do_not_gain_partition_suffix_whitespace(self) -> None:
        value = json.loads(flasher_args_bytes(chip="esp32", flash_size_bytes=4 * MIB))
        value["bootloader"]["offset"] = "4K"
        self._validate("esp32", 4 * MIB, flasher=json.dumps(value).encode())

        value["bootloader"]["offset"] = "4 K"
        self.assert_merged_invalid(
            "esp32",
            4 * MIB,
            flasher=json.dumps(value).encode(),
            contains="canonical integer",
        )

    def test_partition_csv_accepts_exact_independent_generator_witnesses(self) -> None:
        expected_hashes = {
            "whitespace-blank": (
                "44f4b55b81a3ce603e409cf2025decb69cb0259507be2af8e287acde08bbb340"
            ),
            "uppercase-types": (
                "1b1e92efd9cdd9fd3c53d2e379aaa7dd61c8641d7e0c1cf9a7052d6ff1cb18c9"
            ),
            "numeric-suffix-space": (
                "958e6c9dfba82064fda505d909bacc9dcf530a7ed901d779f821a74d595c1efb"
            ),
        }
        expected_partitions = (
            semantics.PartitionInfo("nvs", 1, 2, 0x9000, 0x6000, 0),
            semantics.PartitionInfo("phy_init", 1, 1, 0xF000, 0x1000, 0),
            semantics.PartitionInfo("factory", 0, 0, 0x10000, 0x2D0000, 0),
            semantics.PartitionInfo("storage", 1, 0x81, 0x2E0000, 0x110000, 0),
        )
        witnesses = partition_csv_generator_parity_witnesses()
        self.assertEqual(
            tuple(name for name, _csv in witnesses), tuple(expected_hashes)
        )
        for name, csv in witnesses:
            with self.subTest(name=name):
                self.assertEqual(hashlib.sha256(csv).hexdigest(), expected_hashes[name])
                self.assertEqual(
                    semantics.parse_partition_csv(csv), expected_partitions
                )
                self._validate("esp32", 4 * MIB, csv=csv)

    def test_partition_csv_restricted_parser_rejects_unsupported_forms(self) -> None:
        invalid = (
            b'nvs,data,nvs,"0x9000",0x6000\n',
            b"nvs,data,nvs,,0x6000\n",
            b"nvs,data,nvs,0x9000,0x6000,unknown\n",
            b"nvs,data,nvs,0x9000,0x6000,readonly:readonly\n",
            b"nvs,data,nvs,0x9000\n",
        )
        for csv in invalid:
            with self.subTest(csv=csv):
                with self.assertRaises(semantics.SemanticValidationError):
                    semantics.parse_partition_csv(csv)

    def test_partition_csv_size_boundaries_are_explicit(self) -> None:
        with self.assertRaisesRegex(
            semantics.SemanticValidationError, "partition CSV size"
        ):
            semantics.parse_partition_csv(b"")

        base = partition_csv_bytes(4 * MIB)
        exact = base + b"#" + b"x" * (semantics.MAX_PARTITION_CSV_BYTES - len(base) - 1)
        self.assertEqual(len(exact), semantics.MAX_PARTITION_CSV_BYTES)
        self.assertEqual(
            semantics.parse_partition_csv(exact),
            semantics.parse_partition_csv(base),
        )

        oversized = memoryview(bytearray(semantics.MAX_PARTITION_CSV_BYTES + 1))
        with self.assertRaisesRegex(
            semantics.SemanticValidationError, "partition CSV size"
        ):
            semantics.parse_partition_csv(oversized)

    def test_flasher_args_uses_the_shared_metadata_size_bound(self) -> None:
        self.assertEqual(
            semantics.MAX_FLASHER_ARGS_BYTES, semantics.MAX_PARTITION_CSV_BYTES
        )
        base = flasher_args_bytes(chip="esp32", flash_size_bytes=4 * MIB)
        exact = base + b" " * (semantics.MAX_FLASHER_ARGS_BYTES - len(base))
        self._validate("esp32", 4 * MIB, flasher=exact)

        oversized = memoryview(bytearray(semantics.MAX_FLASHER_ARGS_BYTES + 1))
        self.assert_merged_invalid(
            "esp32", 4 * MIB, flasher=oversized, contains="flasher_args size"
        )


if __name__ == "__main__":
    unittest.main()
