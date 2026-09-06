#!/usr/bin/env python3
"""Pure-stdlib structural validation for the current LxveOS merged ESP images.

This module deliberately validates a narrow, fail-closed build contract.  It is
not a general replacement for esptool and it does not establish authenticity or
hardware compatibility.  It recognizes only the plaintext ESP-IDF v6.0.2
layout currently emitted for LxveOS's ESP32 and ESP32-S3 boards:

* DIO, 80 MHz, 4 MiB or 8 MiB flash headers;
* a bootloader at the target's fixed ROM offset;
* an MD5-protected partition table at 0x8000 that exactly matches the packaged
  CSV;
* a populated ``factory`` (4 MiB) or ``ota_0`` (8 MiB) application image; and
* inert ``flasher_args.json`` metadata agreeing with independently parsed data.

No path found in flasher metadata is opened and no command is constructed or
executed.  Encryption, secure-boot signatures, custom offsets, other SPI
settings, and other image models require a versioned contract instead of a
permissive fallback here.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import struct
from typing import Any


ESP_IMAGE_MAGIC = 0xE9
ESP_CHECKSUM_MAGIC = 0xEF
ESP_APP_DESC_MAGIC = 0xABCD5432
ESP_BOOTLOADER_DESC_MAGIC = 0x50
ESP_IMAGE_HEADER_SIZE = 24
ESP_SEGMENT_HEADER_SIZE = 8
ESP_MAX_SEGMENTS = 16
ESP_MAX_SEGMENT_SIZE = 0x1000000

PARTITION_TABLE_OFFSET = 0x8000
PARTITION_TABLE_DATA_SIZE = 0xC00
PARTITION_TABLE_SECTOR_SIZE = 0x1000
PARTITION_ENTRY_SIZE = 32
PARTITION_MAGIC = b"\xaa\x50"
PARTITION_MD5_PREFIX = b"\xeb\xeb" + b"\xff" * 14

EXPECTED_SPI_MODE = 2  # DIO
EXPECTED_FLASH_FREQUENCY = 0xF  # 80 MHz
EXPECTED_IDF_VERSION = "v6.0.2"
EXPECTED_PROJECT_NAME = "lxveos"
EXPECTED_MMU_PAGE_SIZE = 0x10000
MAX_METADATA_BYTES = 4 * 1024 * 1024
MAX_PARTITION_CSV_BYTES = MAX_METADATA_BYTES
MAX_FLASHER_ARGS_BYTES = MAX_METADATA_BYTES
POLICY_ID = "LxveOSEspImagePolicy@1"

_TARGETS = {
    "esp32": (0x1000, 0),
    "esp32s3": (0x0000, 9),
}
_FLASH_SIZE_CODES = {
    4 * 1024 * 1024: 2,
    8 * 1024 * 1024: 3,
}
_MAPPED_RANGES = {
    "esp32": ((0x3F400000, 0x3F800000), (0x400D0000, 0x40400000)),
    "esp32s3": ((0x3C000000, 0x3E000000), (0x42000000, 0x44000000)),
}

_PARTITION_TYPES = {"app": 0x00, "data": 0x01}
_APP_SUBTYPES = {
    "factory": 0x00,
    "test": 0x20,
    **{f"ota_{slot}": 0x10 + slot for slot in range(16)},
}
_DATA_SUBTYPES = {
    "ota": 0x00,
    "phy": 0x01,
    "nvs": 0x02,
    "coredump": 0x03,
    "nvs_keys": 0x04,
    "efuse": 0x05,
    "undefined": 0x06,
    "esphttpd": 0x80,
    "fat": 0x81,
    "spiffs": 0x82,
    "littlefs": 0x83,
    "tee_ota": 0x90,
}
_PARTITION_FLAGS = {"encrypted": 0, "readonly": 1}


class SemanticValidationError(ValueError):
    """The bytes do not satisfy the narrow LxveOS ESP image contract."""


@dataclass(frozen=True)
class EspSegmentInfo:
    """One bounds-checked ESP image segment."""

    load_addr: int
    data_length: int
    data_offset: int


@dataclass(frozen=True)
class EspImageInfo:
    """A structurally verified ESP image and its exact byte boundary."""

    start: int
    end: int
    entry_addr: int
    chip_id: int
    spi_mode: int
    flash_size_code: int
    flash_freq_code: int
    min_revision: int
    max_revision: int
    segments: tuple[EspSegmentInfo, ...]


@dataclass(frozen=True)
class PartitionInfo:
    """Normalized ESP-IDF partition-table entry."""

    name: str
    type: int
    subtype: int
    offset: int
    size: int
    flags: int


@dataclass(frozen=True)
class BootloaderDescriptor:
    version: int
    secure_version: int
    idf_version: str


@dataclass(frozen=True)
class ApplicationDescriptor:
    version: str
    project_name: str
    idf_version: str
    secure_version: int
    min_efuse_block_revision: int
    max_efuse_block_revision: int
    mmu_page_size: int


@dataclass(frozen=True)
class MergedImageInfo:
    """Verified structural summary used by offline artifact admission."""

    chip: str
    flash_size_bytes: int
    bootloader_offset: int
    partition_table_offset: int
    app_partition: PartitionInfo
    bootloader: EspImageInfo
    application: EspImageInfo
    bootloader_descriptor: BootloaderDescriptor
    application_descriptor: ApplicationDescriptor
    partitions: tuple[PartitionInfo, ...]


_EXPECTED_PARTITIONS = {
    4 * 1024 * 1024: (
        PartitionInfo("nvs", 0x01, 0x02, 0x9000, 0x6000, 0),
        PartitionInfo("phy_init", 0x01, 0x01, 0xF000, 0x1000, 0),
        PartitionInfo("factory", 0x00, 0x00, 0x10000, 0x2D0000, 0),
        PartitionInfo("storage", 0x01, 0x81, 0x2E0000, 0x110000, 0),
    ),
    8 * 1024 * 1024: (
        PartitionInfo("nvs", 0x01, 0x02, 0x9000, 0x6000, 0),
        PartitionInfo("otadata", 0x01, 0x00, 0xF000, 0x2000, 0),
        PartitionInfo("phy_init", 0x01, 0x01, 0x11000, 0x1000, 0),
        PartitionInfo("ota_0", 0x00, 0x10, 0x20000, 0x2A0000, 0),
        PartitionInfo("ota_1", 0x00, 0x11, 0x2C0000, 0x2A0000, 0),
        PartitionInfo("storage", 0x01, 0x81, 0x560000, 0x2A0000, 0),
    ),
}


def _byte_view(blob: bytes | bytearray | memoryview, label: str) -> memoryview:
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise SemanticValidationError(f"{label} must be bytes-like")
    try:
        return memoryview(blob).cast("B")
    except (TypeError, ValueError) as exc:
        raise SemanticValidationError(f"{label} must be a flat byte buffer") from exc


def _plain_int(value: Any, label: str) -> int:
    if type(value) is not int:
        raise SemanticValidationError(f"{label} must be an integer")
    return value


def _require_bytes(view: memoryview, start: int, end: int, label: str) -> None:
    if start < 0 or end < start or end > len(view):
        raise SemanticValidationError(
            f"{label} is truncated (need [{start:#x}, {end:#x}), blob has {len(view):#x})"
        )


def _require_erased(view: memoryview, start: int, end: int, label: str) -> None:
    _require_bytes(view, start, end, label)
    if any(byte != 0xFF for byte in view[start:end]):
        raise SemanticValidationError(f"{label} must contain only erased-flash 0xFF")


def validate_esp_image(
    blob: bytes | bytearray | memoryview,
    *,
    image_offset: int,
    region_end: int,
    expected_chip_id: int,
    expected_flash_size_code: int,
    expected_mode: int = EXPECTED_SPI_MODE,
    expected_frequency: int = EXPECTED_FLASH_FREQUENCY,
    kind: str,
) -> EspImageInfo:
    """Validate one ESP image inside ``blob`` and return its exact digest end.

    ``region_end`` is an exclusive caller-derived boundary (bootloader slot or
    application partition).  The checksum byte is located at::

        cursor + (15 - cursor % 16)

    This intentionally advances to byte 15 of the current *or next* 16-byte
    block; an already aligned cursor must not be mapped to ``cursor - 1``.
    """

    view = _byte_view(blob, "ESP image blob")
    image_offset = _plain_int(image_offset, "image_offset")
    region_end = _plain_int(region_end, "region_end")
    expected_chip_id = _plain_int(expected_chip_id, "expected_chip_id")
    expected_flash_size_code = _plain_int(
        expected_flash_size_code, "expected_flash_size_code"
    )
    expected_mode = _plain_int(expected_mode, "expected_mode")
    expected_frequency = _plain_int(expected_frequency, "expected_frequency")
    if kind not in ("bootloader", "app"):
        raise SemanticValidationError("kind must be 'bootloader' or 'app'")
    if image_offset < 0 or region_end <= image_offset or region_end > len(view):
        raise SemanticValidationError(
            f"{kind} region [{image_offset:#x}, {region_end:#x}) is outside the blob"
        )

    _require_bytes(
        view,
        image_offset,
        image_offset + ESP_IMAGE_HEADER_SIZE,
        f"{kind} image header",
    )
    magic, segment_count, spi_mode, size_frequency, entry_addr = struct.unpack_from(
        "<BBBBI", view, image_offset
    )
    if magic != ESP_IMAGE_MAGIC:
        raise SemanticValidationError(
            f"{kind} image magic must be 0x{ESP_IMAGE_MAGIC:02x}, got 0x{magic:02x}"
        )
    if not 1 <= segment_count <= ESP_MAX_SEGMENTS:
        raise SemanticValidationError(
            f"{kind} segment count must be in 1..{ESP_MAX_SEGMENTS}, got {segment_count}"
        )
    flash_freq_code = size_frequency & 0x0F
    flash_size_code = size_frequency >> 4
    if spi_mode != expected_mode:
        raise SemanticValidationError(
            f"{kind} SPI mode must be {expected_mode}, got {spi_mode}"
        )
    if flash_freq_code != expected_frequency:
        raise SemanticValidationError(
            f"{kind} flash frequency code must be 0x{expected_frequency:x}, "
            f"got 0x{flash_freq_code:x}"
        )
    if flash_size_code != expected_flash_size_code:
        raise SemanticValidationError(
            f"{kind} flash-size code must be {expected_flash_size_code}, "
            f"got {flash_size_code}"
        )

    chip_id = struct.unpack_from("<H", view, image_offset + 12)[0]
    min_revision = struct.unpack_from("<H", view, image_offset + 15)[0]
    max_revision = struct.unpack_from("<H", view, image_offset + 17)[0]
    hash_appended = view[image_offset + 23]
    if chip_id != expected_chip_id:
        raise SemanticValidationError(
            f"{kind} chip ID must be {expected_chip_id}, got {chip_id}"
        )
    if hash_appended != 1:
        raise SemanticValidationError(
            f"{kind} hash-appended byte must be 1, got {hash_appended}"
        )

    checksum = ESP_CHECKSUM_MAGIC
    cursor = image_offset + ESP_IMAGE_HEADER_SIZE
    segments: list[EspSegmentInfo] = []
    for index in range(segment_count):
        _require_bytes(
            view,
            cursor,
            cursor + ESP_SEGMENT_HEADER_SIZE,
            f"{kind} segment {index} header",
        )
        load_addr, data_length = struct.unpack_from("<II", view, cursor)
        if data_length >= ESP_MAX_SEGMENT_SIZE:
            raise SemanticValidationError(
                f"{kind} segment {index} length must be below 16 MiB"
            )
        if data_length % 4:
            raise SemanticValidationError(
                f"{kind} segment {index} length must be four-byte aligned"
            )
        data_offset = cursor + ESP_SEGMENT_HEADER_SIZE
        data_end = data_offset + data_length
        if data_end > region_end:
            raise SemanticValidationError(
                f"{kind} segment {index} exceeds its caller-supplied region"
            )
        for byte in view[data_offset:data_end]:
            checksum ^= byte
        segments.append(EspSegmentInfo(load_addr, data_length, data_offset))
        cursor = data_end

    checksum_offset = cursor + (15 - cursor % 16)
    _require_bytes(
        view,
        cursor,
        checksum_offset + 1 + hashlib.sha256().digest_size,
        f"{kind} image footer",
    )
    if checksum_offset + 1 + hashlib.sha256().digest_size > region_end:
        raise SemanticValidationError(f"{kind} image footer exceeds its region")
    if any(view[cursor:checksum_offset]):
        raise SemanticValidationError(
            f"{kind} checksum padding must contain only zeroes"
        )
    if view[checksum_offset] != checksum:
        raise SemanticValidationError(
            f"{kind} XOR checksum mismatch (expected 0x{checksum:02x}, "
            f"got 0x{view[checksum_offset]:02x})"
        )

    digest_end = checksum_offset + 1 + hashlib.sha256().digest_size
    expected_digest = hashlib.sha256(view[image_offset : checksum_offset + 1]).digest()
    if bytes(view[checksum_offset + 1 : digest_end]) != expected_digest:
        raise SemanticValidationError(f"{kind} appended SHA-256 digest mismatch")

    return EspImageInfo(
        start=image_offset,
        end=digest_end,
        entry_addr=entry_addr,
        chip_id=chip_id,
        spi_mode=spi_mode,
        flash_size_code=flash_size_code,
        flash_freq_code=flash_freq_code,
        min_revision=min_revision,
        max_revision=max_revision,
        segments=tuple(segments),
    )


def _fixed_c_string(raw: memoryview, label: str, *, allow_empty: bool) -> str:
    data = bytes(raw)
    try:
        terminator = data.index(0)
    except ValueError as exc:
        raise SemanticValidationError(f"{label} must be NUL-terminated") from exc
    if any(data[terminator + 1 :]):
        raise SemanticValidationError(f"{label} has nonzero bytes after its terminator")
    value_bytes = data[:terminator]
    if not allow_empty and not value_bytes:
        raise SemanticValidationError(f"{label} must be nonempty")
    if any(byte < 0x20 or byte > 0x7E for byte in value_bytes):
        raise SemanticValidationError(f"{label} must contain printable ASCII")
    return value_bytes.decode("ascii")


def _bootloader_descriptor(
    view: memoryview, image: EspImageInfo, expected_idf_version: str
) -> BootloaderDescriptor:
    first = image.segments[0]
    if first.data_length < 80:
        raise SemanticValidationError(
            "bootloader first segment is too short for esp_bootloader_desc_t"
        )
    start = first.data_offset
    if view[start] != ESP_BOOTLOADER_DESC_MAGIC:
        raise SemanticValidationError("bootloader descriptor magic byte must be 0x50")
    secure_version = view[start + 3]
    version = struct.unpack_from("<I", view, start + 4)[0]
    idf_version = _fixed_c_string(
        view[start + 8 : start + 40], "bootloader descriptor idf_ver", allow_empty=False
    )
    if idf_version != expected_idf_version:
        raise SemanticValidationError(
            f"bootloader descriptor idf_ver must be {expected_idf_version!r}, "
            f"got {idf_version!r}"
        )
    return BootloaderDescriptor(version, secure_version, idf_version)


def _application_descriptor(
    view: memoryview,
    image: EspImageInfo,
    expected_idf_version: str,
    expected_project_name: str,
) -> ApplicationDescriptor:
    first = image.segments[0]
    if first.data_length < 256:
        raise SemanticValidationError(
            "app first segment is too short for esp_app_desc_t"
        )
    start = first.data_offset
    magic = struct.unpack_from("<I", view, start)[0]
    if magic != ESP_APP_DESC_MAGIC:
        raise SemanticValidationError(
            f"app descriptor magic must be 0x{ESP_APP_DESC_MAGIC:08x}"
        )
    secure_version = struct.unpack_from("<I", view, start + 4)[0]
    version = _fixed_c_string(
        view[start + 16 : start + 48], "app descriptor version", allow_empty=False
    )
    project_name = _fixed_c_string(
        view[start + 48 : start + 80],
        "app descriptor project_name",
        allow_empty=False,
    )
    idf_version = _fixed_c_string(
        view[start + 112 : start + 144], "app descriptor idf_ver", allow_empty=False
    )
    min_efuse_block_revision, max_efuse_block_revision = struct.unpack_from(
        "<HH", view, start + 176
    )
    if (
        min_efuse_block_revision not in (0, 0xFFFF)
        and max_efuse_block_revision not in (0, 0xFFFF)
        and min_efuse_block_revision > max_efuse_block_revision
    ):
        raise SemanticValidationError(
            "app descriptor minimum eFuse block revision exceeds its bounded maximum"
        )
    mmu_page_exponent = view[start + 180]
    if mmu_page_exponent != 16:
        raise SemanticValidationError(
            "app descriptor MMU page-size exponent must be 16 for this build policy"
        )
    mmu_page_size = 1 << mmu_page_exponent
    if project_name != expected_project_name:
        raise SemanticValidationError(
            f"app descriptor project_name must be {expected_project_name!r}, "
            f"got {project_name!r}"
        )
    if idf_version != expected_idf_version:
        raise SemanticValidationError(
            f"app descriptor idf_ver must be {expected_idf_version!r}, "
            f"got {idf_version!r}"
        )
    return ApplicationDescriptor(
        version,
        project_name,
        idf_version,
        secure_version,
        min_efuse_block_revision,
        max_efuse_block_revision,
        mmu_page_size,
    )


def _validate_mapped_segments(
    image: EspImageInfo, *, chip: str, mmu_page_size: int, label: str
) -> None:
    ranges = _MAPPED_RANGES[chip]
    for index, segment in enumerate(image.segments):
        mapped_range = next(
            ((start, end) for start, end in ranges if start <= segment.load_addr < end),
            None,
        )
        if mapped_range is None:
            continue
        if segment.load_addr + segment.data_length > mapped_range[1]:
            raise SemanticValidationError(
                f"{label} mapped segment {index} is not contained in its mapped range"
            )
        if segment.data_offset % mmu_page_size != segment.load_addr % mmu_page_size:
            raise SemanticValidationError(
                f"{label} mapped segment {index} flash/load MMU alignment differs"
            )


def _validate_entrypoint(image: EspImageInfo, label: str) -> None:
    if not any(
        segment.data_length
        and segment.load_addr
        <= image.entry_addr
        < segment.load_addr + segment.data_length
        for segment in image.segments
    ):
        raise SemanticValidationError(
            f"{label} entry point is not contained in a nonempty image segment"
        )


def _validate_revision_range(image: EspImageInfo, label: str) -> None:
    # ESP-IDF's IS_FIELD_SET treats zero and UINT16_MAX as unbounded sentinels.
    if (
        image.max_revision not in (0, 0xFFFF)
        and image.min_revision > image.max_revision
    ):
        raise SemanticValidationError(
            f"{label} minimum chip revision exceeds its bounded maximum"
        )


def _validate_app_descriptor_segment(image: EspImageInfo, chip: str) -> None:
    segment = image.segments[0]
    drom_start, drom_end = _MAPPED_RANGES[chip][0]
    if not (
        segment.data_length
        and drom_start <= segment.load_addr
        and segment.load_addr + segment.data_length <= drom_end
    ):
        raise SemanticValidationError(
            "app descriptor segment 0 must be wholly contained in target DROM"
        )


def _validate_exhaustive_intervals(
    view: memoryview, occupied: tuple[tuple[int, int, str], ...]
) -> None:
    """Require every physically present byte outside known payloads to be erased."""

    cursor = 0
    for start, end, label in sorted(occupied):
        if start < cursor or end < start or end > len(view):
            raise SemanticValidationError(
                f"merged {label} interval is invalid/overlapping"
            )
        _require_erased(
            view,
            cursor,
            start,
            f"unpopulated merged interval before {label}",
        )
        cursor = end
    _require_erased(
        view,
        cursor,
        len(view),
        "unpopulated merged trailing interval",
    )


def _parse_number(
    token: str,
    label: str,
    keywords: dict[str, int],
    *,
    case_insensitive_keywords: bool = False,
    allow_suffix_whitespace: bool = False,
) -> int:
    keyword = token.lower() if case_insensitive_keywords else token
    if keyword in keywords:
        return keywords[keyword]
    multiplier = 1
    number = token
    if token[-1:].lower() == "k":
        number, multiplier = token[:-1], 1024
    elif token[-1:].lower() == "m":
        number, multiplier = token[:-1], 1024 * 1024
    if allow_suffix_whitespace and multiplier != 1:
        number = number.rstrip()
    if not number or number != number.strip() or "_" in number:
        raise SemanticValidationError(f"{label} is not a canonical integer")
    try:
        value = int(number, 0)
    except ValueError as exc:
        raise SemanticValidationError(
            f"{label} has unsupported value {token!r}"
        ) from exc
    if value < 0:
        raise SemanticValidationError(f"{label} must not be negative")
    return value * multiplier


def parse_partition_csv(
    csv_bytes: bytes | bytearray | memoryview,
) -> tuple[PartitionInfo, ...]:
    """Parse the restricted CSV syntax used by the two packaged LxveOS tables."""

    view = _byte_view(csv_bytes, "partition CSV")
    if not view or len(view) > MAX_PARTITION_CSV_BYTES:
        raise SemanticValidationError(
            f"partition CSV size must be in 1..{MAX_PARTITION_CSV_BYTES}"
        )
    raw = bytes(view)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SemanticValidationError("partition CSV is not UTF-8") from exc
    if text.startswith("\ufeff"):
        raise SemanticValidationError("partition CSV must not contain a UTF-8 BOM")

    entries: list[PartitionInfo] = []
    for line_number, source_line in enumerate(text.splitlines(), 1):
        line = source_line.strip()
        if not line or line.startswith("#"):
            continue
        if "#" in line or '"' in line or "'" in line:
            raise SemanticValidationError(
                f"partition CSV line {line_number} uses unsupported quoting/comment syntax"
            )
        fields = [field.strip() for field in line.split(",")]
        if len(fields) == 5:
            fields.append("")
        if len(fields) != 6:
            raise SemanticValidationError(
                f"partition CSV line {line_number} must have five or six fields"
            )
        name, type_text, subtype_text, offset_text, size_text, flags_text = fields
        try:
            encoded_name = name.encode("ascii")
        except UnicodeEncodeError as exc:
            raise SemanticValidationError(
                f"partition CSV line {line_number} name must be ASCII"
            ) from exc
        if (
            not encoded_name
            or len(encoded_name) > 16
            or any(byte < 0x20 or byte > 0x7E for byte in encoded_name)
        ):
            raise SemanticValidationError(
                f"partition CSV line {line_number} name must be 1..16 printable ASCII bytes"
            )
        ptype = _parse_number(
            type_text,
            f"partition CSV line {line_number} type",
            _PARTITION_TYPES,
            case_insensitive_keywords=True,
            allow_suffix_whitespace=True,
        )
        subtype_keywords = (
            _APP_SUBTYPES
            if ptype == _PARTITION_TYPES["app"]
            else _DATA_SUBTYPES
            if ptype == _PARTITION_TYPES["data"]
            else {}
        )
        subtype = _parse_number(
            subtype_text,
            f"partition CSV line {line_number} subtype",
            subtype_keywords,
            allow_suffix_whitespace=True,
        )
        if not offset_text or not size_text:
            raise SemanticValidationError(
                f"partition CSV line {line_number} requires explicit offset and size"
            )
        offset = _parse_number(
            offset_text,
            f"partition CSV line {line_number} offset",
            {},
            allow_suffix_whitespace=True,
        )
        size = _parse_number(
            size_text,
            f"partition CSV line {line_number} size",
            {},
            allow_suffix_whitespace=True,
        )
        flags = 0
        seen_flags: set[str] = set()
        if flags_text:
            for flag in flags_text.split(":"):
                if flag not in _PARTITION_FLAGS or flag in seen_flags:
                    raise SemanticValidationError(
                        f"partition CSV line {line_number} has unsupported/duplicate flag {flag!r}"
                    )
                seen_flags.add(flag)
                flags |= 1 << _PARTITION_FLAGS[flag]
        entries.append(PartitionInfo(name, ptype, subtype, offset, size, flags))
    if not entries:
        raise SemanticValidationError("partition CSV contains no entries")
    return tuple(entries)


def _parse_binary_partition_table(view: memoryview) -> tuple[PartitionInfo, ...]:
    start = PARTITION_TABLE_OFFSET
    end = start + PARTITION_TABLE_DATA_SIZE
    _require_bytes(view, start, end, "binary partition table")
    entries: list[PartitionInfo] = []
    md5_seen = False
    for relative in range(0, PARTITION_TABLE_DATA_SIZE, PARTITION_ENTRY_SIZE):
        record_start = start + relative
        record = bytes(view[record_start : record_start + PARTITION_ENTRY_SIZE])
        if record.startswith(b"\xeb\xeb"):
            if md5_seen or record[:16] != PARTITION_MD5_PREFIX:
                raise SemanticValidationError(
                    "partition table has a malformed MD5 record"
                )
            calculated = hashlib.md5(
                view[start:record_start], usedforsecurity=False
            ).digest()
            if record[16:] != calculated:
                raise SemanticValidationError("partition table MD5 mismatch")
            md5_seen = True
            _require_erased(
                view,
                record_start + PARTITION_ENTRY_SIZE,
                end,
                "partition table end marker/padding",
            )
            break
        if record == b"\xff" * PARTITION_ENTRY_SIZE:
            raise SemanticValidationError("partition table is missing its MD5 record")
        if record[:2] != PARTITION_MAGIC:
            raise SemanticValidationError(
                f"partition table entry {len(entries)} has invalid magic"
            )
        _magic, ptype, subtype, offset, size, label_raw, flags = struct.unpack(
            "<2sBBII16sI", record
        )
        if flags & ~0x3:
            raise SemanticValidationError(
                f"partition table entry {len(entries)} has unknown flags 0x{flags:x}"
            )
        if b"\x00" in label_raw:
            terminator = label_raw.index(0)
            if any(label_raw[terminator + 1 :]):
                raise SemanticValidationError(
                    f"partition table entry {len(entries)} has nonzero label padding"
                )
            label_raw = label_raw[:terminator]
        try:
            name = label_raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise SemanticValidationError(
                f"partition table entry {len(entries)} label is not ASCII"
            ) from exc
        if not name or any(ord(char) < 0x20 or ord(char) > 0x7E for char in name):
            raise SemanticValidationError(
                f"partition table entry {len(entries)} label is empty/non-printable"
            )
        entries.append(PartitionInfo(name, ptype, subtype, offset, size, flags))
    if not md5_seen:
        raise SemanticValidationError("partition table is missing its MD5 record")
    _require_erased(
        view,
        PARTITION_TABLE_OFFSET + PARTITION_TABLE_DATA_SIZE,
        PARTITION_TABLE_OFFSET + PARTITION_TABLE_SECTOR_SIZE,
        "partition-table sector tail",
    )
    return tuple(entries)


def _validate_partition_layout(
    partitions: tuple[PartitionInfo, ...], flash_size_bytes: int
) -> None:
    names: set[str] = set()
    for entry in partitions:
        if entry.name in names:
            raise SemanticValidationError(f"duplicate partition name {entry.name!r}")
        names.add(entry.name)
        if entry.type not in _PARTITION_TYPES.values():
            raise SemanticValidationError(
                f"partition {entry.name!r} has unsupported type 0x{entry.type:02x}"
            )
        known_subtypes = (
            _APP_SUBTYPES.values()
            if entry.type == _PARTITION_TYPES["app"]
            else _DATA_SUBTYPES.values()
        )
        if entry.subtype not in known_subtypes:
            raise SemanticValidationError(
                f"partition {entry.name!r} has unsupported subtype 0x{entry.subtype:02x}"
            )
        if entry.flags != 0:
            raise SemanticValidationError(
                f"partition {entry.name!r} flags must be zero for this build policy"
            )
        if entry.offset < PARTITION_TABLE_OFFSET + PARTITION_TABLE_SECTOR_SIZE:
            raise SemanticValidationError(
                f"partition {entry.name!r} begins below the partition-table sector"
            )
        if entry.offset % 0x1000 or entry.size <= 0 or entry.size % 0x1000:
            raise SemanticValidationError(
                f"partition {entry.name!r} must use positive sector-aligned offset and size"
            )
        if entry.type == _PARTITION_TYPES["app"] and entry.offset % 0x10000:
            raise SemanticValidationError(
                f"app partition {entry.name!r} must be 0x10000-aligned"
            )
        if entry.offset + entry.size > flash_size_bytes:
            raise SemanticValidationError(
                f"partition {entry.name!r} exceeds declared flash size"
            )
    previous: PartitionInfo | None = None
    for entry in sorted(partitions, key=lambda item: item.offset):
        if previous is not None and entry.offset < previous.offset + previous.size:
            raise SemanticValidationError(
                f"partition {entry.name!r} overlaps {previous.name!r}"
            )
        previous = entry


def _json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SemanticValidationError(
                f"flasher_args has duplicate JSON key {key!r}"
            )
        result[key] = value
    return result


def _json_constant(value: str) -> None:
    raise SemanticValidationError(f"flasher_args has non-finite number {value}")


def _load_flasher_args(raw: bytes | bytearray | memoryview) -> dict[str, Any]:
    view = _byte_view(raw, "flasher_args")
    if not view or len(view) > MAX_FLASHER_ARGS_BYTES:
        raise SemanticValidationError(
            f"flasher_args size must be in 1..{MAX_FLASHER_ARGS_BYTES}"
        )
    data = bytes(view)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SemanticValidationError("flasher_args is not UTF-8") from exc
    if text.startswith("\ufeff"):
        raise SemanticValidationError("flasher_args must not contain a UTF-8 BOM")
    try:
        value = json.loads(
            text, object_pairs_hook=_json_object, parse_constant=_json_constant
        )
    except SemanticValidationError:
        raise
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise SemanticValidationError("flasher_args is not valid bounded JSON") from exc
    if type(value) is not dict:
        raise SemanticValidationError("flasher_args must be a JSON object")
    return value


def _exact_object(value: Any, keys: set[str], label: str) -> dict[str, Any]:
    if type(value) is not dict or set(value) != keys:
        raise SemanticValidationError(f"{label} must have exact keys {sorted(keys)}")
    return value


def _offset(value: Any, label: str) -> int:
    if type(value) is not str or not value or value != value.strip():
        raise SemanticValidationError(f"{label} must be a canonical integer string")
    return _parse_number(value, label, {})


def _metadata_entry(value: Any, label: str) -> tuple[int, str]:
    item = _exact_object(value, {"offset", "file", "encrypted"}, label)
    offset = _offset(item["offset"], f"{label}.offset")
    filename = item["file"]
    if type(filename) is not str or not filename or filename != filename.strip():
        raise SemanticValidationError(f"{label}.file must be a nonempty trimmed string")
    if item["encrypted"] != "false":
        raise SemanticValidationError(
            f"{label}.encrypted must be the ESP-IDF plaintext string 'false'"
        )
    return offset, filename


def _validate_flasher_args(
    raw: bytes | bytearray | memoryview,
    *,
    chip: str,
    flash_size_bytes: int,
    bootloader_offset: int,
    app_partition: PartitionInfo,
    partitions: tuple[PartitionInfo, ...],
) -> None:
    value = _load_flasher_args(raw)
    required_top = {
        "write_flash_args",
        "flash_settings",
        "flash_files",
        "bootloader",
        "partition-table",
        "app",
        "extra_esptool_args",
    }
    optional_top = {"ota_data_initial"}
    got = set(value)
    if not required_top <= got or not got <= required_top | optional_top:
        raise SemanticValidationError(
            "flasher_args top-level keys do not match the ESP-IDF v6.0.2 plaintext shape"
        )

    flash_size_text = f"{flash_size_bytes // (1024 * 1024)}MB"
    expected_write_args = [
        "--flash-mode",
        "dio",
        "--flash-size",
        flash_size_text,
        "--flash-freq",
        "80m",
    ]
    if value["write_flash_args"] != expected_write_args:
        raise SemanticValidationError(
            "flasher_args.write_flash_args disagrees with image"
        )
    settings = _exact_object(
        value["flash_settings"],
        {"flash_mode", "flash_size", "flash_freq"},
        "flasher_args.flash_settings",
    )
    if settings != {
        "flash_mode": "dio",
        "flash_size": flash_size_text,
        "flash_freq": "80m",
    }:
        raise SemanticValidationError(
            "flasher_args.flash_settings disagrees with image"
        )

    extra = _exact_object(
        value["extra_esptool_args"],
        {"after", "before", "stub", "chip"},
        "flasher_args.extra_esptool_args",
    )
    if extra["chip"] != chip:
        raise SemanticValidationError("flasher_args chip disagrees with board/image")
    if extra["before"] != "default-reset" or extra["after"] != "hard-reset":
        raise SemanticValidationError(
            "flasher_args reset policy disagrees with the pinned ESP-IDF defaults"
        )
    if extra["stub"] is not True:
        raise SemanticValidationError("flasher_args must enable the esptool stub")

    named = {
        "bootloader": _metadata_entry(value["bootloader"], "flasher_args.bootloader"),
        "partition-table": _metadata_entry(
            value["partition-table"], "flasher_args.partition-table"
        ),
        "app": _metadata_entry(value["app"], "flasher_args.app"),
    }
    expected_offsets = {
        "bootloader": bootloader_offset,
        "partition-table": PARTITION_TABLE_OFFSET,
        "app": app_partition.offset,
    }
    for key, expected in expected_offsets.items():
        if named[key][0] != expected:
            raise SemanticValidationError(
                f"flasher_args {key} offset disagrees with image"
            )

    allowed_offsets = set(expected_offsets.values())
    if "ota_data_initial" in value:
        ota_entries = [
            entry
            for entry in partitions
            if entry.type == _PARTITION_TYPES["data"]
            and entry.subtype == _DATA_SUBTYPES["ota"]
        ]
        if len(ota_entries) != 1:
            raise SemanticValidationError(
                "flasher_args has ota_data_initial without one OTA-data partition"
            )
        ota = _metadata_entry(
            value["ota_data_initial"], "flasher_args.ota_data_initial"
        )
        if ota[0] != ota_entries[0].offset:
            raise SemanticValidationError(
                "flasher_args ota_data_initial offset disagrees with partition table"
            )
        named["ota_data_initial"] = ota
        allowed_offsets.add(ota[0])

    flash_files_value = value["flash_files"]
    if type(flash_files_value) is not dict or not flash_files_value:
        raise SemanticValidationError(
            "flasher_args.flash_files must be a nonempty object"
        )
    files_by_offset: dict[int, str] = {}
    for encoded_offset, filename in flash_files_value.items():
        offset = _offset(encoded_offset, "flasher_args.flash_files offset")
        if offset in files_by_offset:
            raise SemanticValidationError(
                f"flasher_args.flash_files repeats normalized offset {offset:#x}"
            )
        if type(filename) is not str or not filename or filename != filename.strip():
            raise SemanticValidationError(
                "flasher_args.flash_files values must be nonempty trimmed strings"
            )
        files_by_offset[offset] = filename
    if set(files_by_offset) != allowed_offsets:
        raise SemanticValidationError(
            "flasher_args.flash_files offsets disagree with derived merged-image offsets"
        )
    for _key, (offset, filename) in named.items():
        if files_by_offset.get(offset) != filename:
            raise SemanticValidationError(
                "flasher_args named entries disagree with flash_files metadata"
            )


def validate_lxveos_idf602_merged(
    blob: bytes | bytearray | memoryview,
    *,
    chip: str,
    flash_size_bytes: int,
    partition_csv: bytes | bytearray | memoryview,
    flasher_args: bytes | bytearray | memoryview,
) -> MergedImageInfo:
    """Apply the named, narrow LxveOS ESP-IDF v6.0.2 merged-image policy."""

    view = _byte_view(blob, "merged image")
    if chip not in _TARGETS:
        raise SemanticValidationError(f"unsupported LxveOS chip {chip!r}")
    flash_size_bytes = _plain_int(flash_size_bytes, "flash_size_bytes")
    if flash_size_bytes not in _FLASH_SIZE_CODES:
        raise SemanticValidationError("flash_size_bytes must be exactly 4 MiB or 8 MiB")
    if chip == "esp32s3" and flash_size_bytes != 8 * 1024 * 1024:
        raise SemanticValidationError(
            "the current LxveOS ESP32-S3 board policy requires 8 MiB flash"
        )
    if not 0 < len(view) <= flash_size_bytes:
        raise SemanticValidationError(
            "merged image length must be nonzero and fit declared flash"
        )
    bootloader_offset, chip_id = _TARGETS[chip]
    if bootloader_offset:
        _require_erased(view, 0, bootloader_offset, "classic ESP32 leading prefix")
    bootloader = validate_esp_image(
        view,
        image_offset=bootloader_offset,
        region_end=PARTITION_TABLE_OFFSET,
        expected_chip_id=chip_id,
        expected_flash_size_code=_FLASH_SIZE_CODES[flash_size_bytes],
        kind="bootloader",
    )
    _require_erased(
        view,
        bootloader.end,
        PARTITION_TABLE_OFFSET,
        "bootloader-to-partition-table gap",
    )
    bootloader_descriptor = _bootloader_descriptor(
        view, bootloader, EXPECTED_IDF_VERSION
    )
    _validate_mapped_segments(
        bootloader,
        chip=chip,
        mmu_page_size=EXPECTED_MMU_PAGE_SIZE,
        label="bootloader",
    )
    _validate_entrypoint(bootloader, "bootloader")
    _validate_revision_range(bootloader, "bootloader")

    csv_partitions = parse_partition_csv(partition_csv)
    binary_partitions = _parse_binary_partition_table(view)
    if binary_partitions != csv_partitions:
        raise SemanticValidationError(
            "binary partition table does not exactly match packaged CSV"
        )
    _validate_partition_layout(binary_partitions, flash_size_bytes)
    if binary_partitions != _EXPECTED_PARTITIONS[flash_size_bytes]:
        raise SemanticValidationError(
            "partition table does not match the full current LxveOS layout"
        )

    expected_app = (
        ("factory", 0x00, 0x10000, 0x2E0000)
        if flash_size_bytes == 4 * 1024 * 1024
        else ("ota_0", 0x10, 0x20000, 0x2C0000)
    )
    app_candidates = [
        entry
        for entry in binary_partitions
        if entry.name == expected_app[0]
        and entry.type == _PARTITION_TYPES["app"]
        and entry.subtype == expected_app[1]
    ]
    if len(app_candidates) != 1:
        raise SemanticValidationError(
            f"partition table must contain exactly one populated {expected_app[0]} app"
        )
    app_partition = app_candidates[0]
    if (
        app_partition.offset != expected_app[2]
        or app_partition.offset + app_partition.size != expected_app[3]
    ):
        raise SemanticValidationError(
            f"{expected_app[0]} partition does not match the current LxveOS layout"
        )
    if len(view) <= app_partition.offset:
        raise SemanticValidationError("merged image does not contain the selected app")
    app_region_end = min(len(view), app_partition.offset + app_partition.size)
    application = validate_esp_image(
        view,
        image_offset=app_partition.offset,
        region_end=app_region_end,
        expected_chip_id=chip_id,
        expected_flash_size_code=_FLASH_SIZE_CODES[flash_size_bytes],
        kind="app",
    )
    _require_erased(
        view,
        application.end,
        app_region_end,
        "unused bytes after app within its partition",
    )
    application_descriptor = _application_descriptor(
        view, application, EXPECTED_IDF_VERSION, EXPECTED_PROJECT_NAME
    )
    _validate_app_descriptor_segment(application, chip)
    _validate_mapped_segments(
        application,
        chip=chip,
        mmu_page_size=application_descriptor.mmu_page_size,
        label="app",
    )
    _validate_entrypoint(application, "app")
    _validate_revision_range(application, "app")

    # This named fresh-build policy has exactly three non-erased payload
    # intervals.  Requiring every other *present* byte to be 0xFF covers the
    # classic prefix, all data/OTA metadata gaps, unused OTA1, and any bytes
    # trailing the selected app.  A short merge ending exactly at the app image
    # remains valid; this makes no statement about flash bytes not in the file.
    _validate_exhaustive_intervals(
        view,
        (
            (bootloader.start, bootloader.end, "bootloader"),
            (
                PARTITION_TABLE_OFFSET,
                PARTITION_TABLE_OFFSET + PARTITION_TABLE_SECTOR_SIZE,
                "partition-table sector",
            ),
            (application.start, application.end, "selected app"),
        ),
    )

    _validate_flasher_args(
        flasher_args,
        chip=chip,
        flash_size_bytes=flash_size_bytes,
        bootloader_offset=bootloader_offset,
        app_partition=app_partition,
        partitions=binary_partitions,
    )
    return MergedImageInfo(
        chip=chip,
        flash_size_bytes=flash_size_bytes,
        bootloader_offset=bootloader_offset,
        partition_table_offset=PARTITION_TABLE_OFFSET,
        app_partition=app_partition,
        bootloader=bootloader,
        application=application,
        bootloader_descriptor=bootloader_descriptor,
        application_descriptor=application_descriptor,
        partitions=binary_partitions,
    )


def validate_merged_image(
    blob: bytes | bytearray | memoryview,
    *,
    chip: str,
    flash_size_bytes: int,
    partition_csv: bytes | bytearray | memoryview,
    flasher_args: bytes | bytearray | memoryview,
) -> MergedImageInfo:
    """Compatibility alias for :func:`validate_lxveos_idf602_merged`."""

    return validate_lxveos_idf602_merged(
        blob,
        chip=chip,
        flash_size_bytes=flash_size_bytes,
        partition_csv=partition_csv,
        flasher_args=flasher_args,
    )
