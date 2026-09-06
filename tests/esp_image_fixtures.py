"""Independent deterministic ESP-IDF-shaped byte builders for semantic tests."""

from __future__ import annotations

import hashlib
import json
import struct


IDF_VERSION = "v6.0.2"
PROJECT_NAME = "lxveos"


def _c_string(value: str, size: int) -> bytes:
    encoded = value.encode("ascii")
    if not encoded or len(encoded) >= size:
        raise ValueError("fixture C string does not fit")
    return encoded + b"\x00" * (size - len(encoded))


def _bootloader_descriptor() -> bytes:
    result = bytearray(80)
    result[0] = 0x50
    result[3] = 0
    struct.pack_into("<I", result, 4, 1)
    result[8:40] = _c_string(IDF_VERSION, 32)
    result[40:64] = _c_string("Sep 06 2026 12:34:56", 24)
    return bytes(result)


def _application_descriptor(max_efuse_block_revision: int) -> bytes:
    result = bytearray(256)
    struct.pack_into("<I", result, 0, 0xABCD5432)
    struct.pack_into("<I", result, 4, 0)
    result[16:48] = _c_string("fixture1", 32)
    result[48:80] = _c_string(PROJECT_NAME, 32)
    result[80:96] = _c_string("12:34:56", 16)
    result[96:112] = _c_string("Sep 06 2026", 16)
    result[112:144] = _c_string(IDF_VERSION, 32)
    result[144:176] = bytes(range(32))
    struct.pack_into("<HH", result, 176, 0, max_efuse_block_revision)
    result[180] = 16  # ESP-IDF app descriptor: log2(64 KiB MMU page)
    return bytes(result)


def build_esp_image(
    *,
    chip_id: int,
    flash_size_code: int,
    kind: str,
    extra_segments: tuple[tuple[int, bytes], ...] = (),
) -> bytes:
    """Build a small valid current-contract ESP image without using production code."""

    if kind == "bootloader":
        first_data = _bootloader_descriptor()
        first_addr = 0x3FFF0040 if chip_id == 0 else 0x3FCE2820
        entry_addr = 0x40080400 if chip_id == 0 else 0x403CB700
        max_revision = 399 if chip_id == 0 else 99
    elif kind == "app":
        first_data = _application_descriptor(99 if chip_id == 0 else 199)
        first_addr = 0x3F400020 if chip_id == 0 else 0x3C000020
        entry_addr = 0x40080020 if chip_id == 0 else 0x40374020
        max_revision = 399 if chip_id == 0 else 99
    else:
        raise ValueError("unknown fixture image kind")

    segments = ((first_addr, first_data), *extra_segments)
    if not 1 <= len(segments) <= 16:
        raise ValueError("invalid fixture segment count")
    result = bytearray(
        struct.pack(
            "<BBBBI",
            0xE9,
            len(segments),
            2,
            (flash_size_code << 4) | 0xF,
            entry_addr,
        )
    )
    result.extend(
        struct.pack(
            "<BBBBHBHHBBBBB",
            0xEE,
            0,
            0,
            0,
            chip_id,
            0,
            0,
            max_revision,
            0,
            0,
            0,
            0,
            1,
        )
    )
    checksum = 0xEF
    for address, data in segments:
        if len(data) % 4:
            raise ValueError("fixture segment data must be four-byte aligned")
        result.extend(struct.pack("<II", address, len(data)))
        result.extend(data)
        for byte in data:
            checksum ^= byte
    checksum_offset = len(result) + (15 - len(result) % 16)
    result.extend(b"\x00" * (checksum_offset - len(result)))
    result.append(checksum)
    result.extend(hashlib.sha256(result).digest())
    return bytes(result)


def partition_rows(
    flash_size_bytes: int,
) -> tuple[tuple[str, int, int, int, int, int], ...]:
    if flash_size_bytes == 4 * 1024 * 1024:
        return (
            ("nvs", 1, 2, 0x9000, 0x6000, 0),
            ("phy_init", 1, 1, 0xF000, 0x1000, 0),
            ("factory", 0, 0, 0x10000, 0x2D0000, 0),
            ("storage", 1, 0x81, 0x2E0000, 0x110000, 0),
        )
    if flash_size_bytes == 8 * 1024 * 1024:
        return (
            ("nvs", 1, 2, 0x9000, 0x6000, 0),
            ("otadata", 1, 0, 0xF000, 0x2000, 0),
            ("phy_init", 1, 1, 0x11000, 0x1000, 0),
            ("ota_0", 0, 0x10, 0x20000, 0x2A0000, 0),
            ("ota_1", 0, 0x11, 0x2C0000, 0x2A0000, 0),
            ("storage", 1, 0x81, 0x560000, 0x2A0000, 0),
        )
    raise ValueError("unsupported fixture flash size")


def build_partition_table(flash_size_bytes: int) -> bytes:
    records = bytearray()
    for name, ptype, subtype, offset, size, flags in partition_rows(flash_size_bytes):
        records.extend(
            struct.pack(
                "<2sBBII16sI",
                b"\xaa\x50",
                ptype,
                subtype,
                offset,
                size,
                name.encode("ascii"),
                flags,
            )
        )
    digest = hashlib.md5(records, usedforsecurity=False).digest()
    records.extend(b"\xeb\xeb" + b"\xff" * 14 + digest)
    records.extend(b"\xff" * (0xC00 - len(records)))
    return bytes(records)


def partition_csv_bytes(flash_size_bytes: int) -> bytes:
    if flash_size_bytes == 4 * 1024 * 1024:
        lines = (
            "nvs, data, nvs, 0x9000, 0x6000",
            "phy_init, data, phy, 0xf000, 0x1000",
            "factory, app, factory, 0x10000, 0x2D0000",
            "storage, data, fat, 0x2E0000, 0x110000",
        )
    elif flash_size_bytes == 8 * 1024 * 1024:
        lines = (
            "nvs, data, nvs, 0x9000, 0x6000",
            "otadata, data, ota, 0xf000, 0x2000",
            "phy_init, data, phy, 0x11000, 0x1000",
            "ota_0, app, ota_0, 0x20000, 0x2A0000",
            "ota_1, app, ota_1, 0x2C0000, 0x2A0000",
            "storage, data, fat, 0x560000, 0x2A0000",
        )
    else:
        raise ValueError("unsupported fixture flash size")
    return ("# Name, Type, SubType, Offset, Size\n" + "\n".join(lines) + "\n").encode()


def partition_csv_generator_parity_witnesses() -> tuple[tuple[str, bytes], ...]:
    """Return the three byte-exact CSVs retained by the independent review."""

    return (
        (
            "whitespace-blank",
            b"# 4 MB, factory-only (most CYDs / classic sticks). A feature-rich LVGL "
            b"build barely fits two OTA slots\n"
            b"# at 4 MB, so default to a single factory app + a data partition. Sizes "
            b"are PROVISIONAL \xe2\x80\x94 set from the\n"
            b"# measured release binary. Name,   Type, SubType, Offset,   Size\n"
            b"nvs,      data, nvs,     0x9000,   0x6000\n"
            b"phy_init, data, phy,     0xf000,   0x1000\n"
            b"factory,  app,  factory, 0x10000,  0x2D0000\n"
            b"storage,  data, fat,     0x2E0000, 0x110000\n"
            b" \t \n",
        ),
        (
            "uppercase-types",
            b"# 4 MB, factory-only (most CYDs / classic sticks). A feature-rich LVGL "
            b"build barely fits two OTA slots\n"
            b"# at 4 MB, so default to a single factory APP + a DATA partition. Sizes "
            b"are PROVISIONAL \xe2\x80\x94 set from the\n"
            b"# measured release binary. Name,   Type, SubType, Offset,   Size\n"
            b"nvs,      DATA, nvs,     0x9000,   0x6000\n"
            b"phy_init, DATA, phy,     0xf000,   0x1000\n"
            b"factory,  APP,  factory, 0x10000,  0x2D0000\n"
            b"storage,  DATA, fat,     0x2E0000, 0x110000\n",
        ),
        (
            "numeric-suffix-space",
            b"# 4 MB, factory-only (most CYDs / classic sticks). A feature-rich LVGL "
            b"build barely fits two OTA slots\n"
            b"# at 4 MB, so default to a single factory app + a data partition. Sizes "
            b"are PROVISIONAL \xe2\x80\x94 set from the\n"
            b"# measured release binary. Name,   Type, SubType, Offset,   Size\n"
            b"nvs,      data, nvs,     0x9000,24 K\n"
            b"phy_init, data, phy,     0xf000,   0x1000\n"
            b"factory,  app,  factory, 0x10000,  0x2D0000\n"
            b"storage,  data, fat,     0x2E0000, 0x110000\n",
        ),
    )


def flasher_args_bytes(*, chip: str, flash_size_bytes: int) -> bytes:
    boot_offset = 0x1000 if chip == "esp32" else 0
    app_offset = 0x10000 if flash_size_bytes == 4 * 1024 * 1024 else 0x20000
    size_text = f"{flash_size_bytes // (1024 * 1024)}MB"
    filenames = {
        boot_offset: "bootloader/bootloader.bin",
        0x8000: "partition_table/partition-table.bin",
        app_offset: "lxveos.bin",
    }
    value = {
        "write_flash_args": [
            "--flash-mode",
            "dio",
            "--flash-size",
            size_text,
            "--flash-freq",
            "80m",
        ],
        "flash_settings": {
            "flash_mode": "dio",
            "flash_size": size_text,
            "flash_freq": "80m",
        },
        "flash_files": {hex(offset): name for offset, name in filenames.items()},
        "bootloader": {
            "offset": hex(boot_offset),
            "file": filenames[boot_offset],
            "encrypted": "false",
        },
        "partition-table": {
            "offset": "0x8000",
            "file": filenames[0x8000],
            "encrypted": "false",
        },
        "app": {
            "offset": hex(app_offset),
            "file": filenames[app_offset],
            "encrypted": "false",
        },
        "extra_esptool_args": {
            "after": "hard-reset",
            "before": "default-reset",
            "stub": True,
            "chip": chip,
        },
    }
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def build_merged_image(
    *,
    chip: str,
    flash_size_bytes: int,
    app_extra_segments: tuple[tuple[int, bytes], ...] = (),
) -> bytes:
    chip_id = 0 if chip == "esp32" else 9
    flash_size_code = 2 if flash_size_bytes == 4 * 1024 * 1024 else 3
    boot_offset = 0x1000 if chip == "esp32" else 0
    app_offset = 0x10000 if flash_size_bytes == 4 * 1024 * 1024 else 0x20000
    boot = build_esp_image(
        chip_id=chip_id,
        flash_size_code=flash_size_code,
        kind="bootloader",
        extra_segments=(((0x40080400 if chip_id == 0 else 0x403CB700), b"B" * 64),),
    )
    app = build_esp_image(
        chip_id=chip_id,
        flash_size_code=flash_size_code,
        kind="app",
        extra_segments=(
            ((0x40080000 if chip_id == 0 else 0x40374000), b"A" * 64),
            *app_extra_segments,
        ),
    )
    result = bytearray(b"\xff" * (app_offset + len(app)))
    result[boot_offset : boot_offset + len(boot)] = boot
    table = build_partition_table(flash_size_bytes)
    result[0x8000 : 0x8000 + len(table)] = table
    result[app_offset : app_offset + len(app)] = app
    return bytes(result)


def refresh_image_integrity(blob: bytearray, image_offset: int) -> int:
    """Recompute inner XOR and SHA after an adversarial in-place mutation."""

    segment_count = blob[image_offset + 1]
    cursor = image_offset + 24
    checksum = 0xEF
    for _index in range(segment_count):
        _address, size = struct.unpack_from("<II", blob, cursor)
        data_start = cursor + 8
        data_end = data_start + size
        for byte in blob[data_start:data_end]:
            checksum ^= byte
        cursor = data_end
    checksum_offset = cursor + (15 - cursor % 16)
    blob[checksum_offset] = checksum
    digest_start = checksum_offset + 1
    blob[digest_start : digest_start + 32] = hashlib.sha256(
        blob[image_offset:digest_start]
    ).digest()
    return digest_start + 32


def refresh_partition_md5(blob: bytearray) -> None:
    for relative in range(0, 0xC00, 32):
        start = 0x8000 + relative
        if blob[start : start + 2] == b"\xeb\xeb":
            blob[start + 16 : start + 32] = hashlib.md5(
                blob[0x8000:start], usedforsecurity=False
            ).digest()
            return
    raise ValueError("fixture partition table has no MD5 record")
