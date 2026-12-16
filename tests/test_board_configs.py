"""Check the board manifest shared with Cyber Controller before CI builds images.

A wrong flash size, missing partition CSV, mismatched chip or incomplete display
entry can break a build or produce the wrong image. These tests run without ESP-IDF.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import gen_board_configs as g  # noqa: E402

BOARDS = json.loads((ROOT / "cyd_boards.json").read_text(encoding="utf-8"))["boards"]

M0_TIER1 = {"bare_esp32_headless", "cyd_2432S028_classic", "cyd_3248S035_r",
            "m5stickc_plus2", "m5cardputer_v1", "jc3248w535_s3_qspi"}


def test_manifest_is_valid():
    errs = g.validate_manifest(BOARDS)
    assert errs == [], "cyd_boards.json validation failed:\n" + "\n".join(errs)


def _ci_matrix_boards() -> set[str]:
    """Read the board IDs from the CI matrix rows."""
    text = (ROOT / ".github" / "workflows" / "build-matrix.yml").read_text(encoding="utf-8")
    return set(re.findall(r"\bboard:\s*([A-Za-z0-9_]+)", text))


def _readme_tier1_boards() -> set[str]:
    """Only board IDs use backticks in the README's M0 Tier-1 section."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    m = re.search(r"^##\s*M0 Tier-1 boards\s*$(.*?)(?=^##\s|\Z)", text, re.DOTALL | re.MULTILINE)
    section = m.group(1) if m else ""
    return set(re.findall(r"`([A-Za-z0-9_]+)`", section))


def test_m0_tier1_fleet_is_consistent():
    """A missing board can leave a documented target out of CI."""
    manifest = set(BOARDS)
    ci = _ci_matrix_boards()
    readme = _readme_tier1_boards()
    assert manifest == M0_TIER1, \
        f"manifest ≠ M0_TIER1: only-manifest={manifest - M0_TIER1}, only-M0_TIER1={M0_TIER1 - manifest}"
    assert ci == M0_TIER1, \
        f"CI matrix ≠ M0_TIER1: only-CI={ci - M0_TIER1}, only-M0_TIER1={M0_TIER1 - ci}"
    assert readme == M0_TIER1, \
        f"README ≠ M0_TIER1: only-README={readme - M0_TIER1}, only-M0_TIER1={M0_TIER1 - readme}"


def test_referenced_partition_csvs_exist():
    for bid, b in BOARDS.items():
        csv = b.get("build", {}).get("partition_csv")
        if csv:
            assert (ROOT / csv).is_file(), f"{bid}: partition CSV {csv} missing"


def test_generated_sdkconfig_is_wellformed():
    for bid, b in BOARDS.items():
        text = g.sdkconfig_lines(bid, b)
        assert f'CONFIG_IDF_TARGET="{b.get("build", {}).get("idf_target", b.get("chip"))}"' in text
        assert sum(text.count(v) for v in g.FLASH.values()) == 1, f"{bid}: not exactly one flash size"
        assert ("CONFIG_COMPILER_OPTIMIZATION_PERF=y" in text) ^ \
               ("CONFIG_COMPILER_OPTIMIZATION_SIZE=y" in text), f"{bid}: optimization line"


def test_addon_features_emit_addon_config():
    """An optional module must stay distinct from a built-in feature."""
    saw_addon = False
    for bid, b in BOARDS.items():
        text = g.sdkconfig_lines(bid, b)
        feats = b.get("features", {})
        for k in g.ADDON_KEYS:
            has = f"CONFIG_LXVEOS_HAS_{k.upper()}=y"
            addon = f"CONFIG_LXVEOS_ADDON_{k.upper()}=y"
            v = feats.get(k)
            if v == "addon":
                assert addon in text, f"{bid}: feature {k}=addon but {addon} not emitted"
                assert has not in text, f"{bid}: {k}=addon must not also emit {has}"
                saw_addon = True
            elif v is True:
                assert has in text and addon not in text, f"{bid}: {k}=true should emit HAS not ADDON"
            else:
                assert addon not in text, f"{bid}: {k}={v!r} should not emit ADDON"
    assert saw_addon, "no board exercised an addon feature — manifest/test drift"


def test_display_boards_emit_driver_defines():
    for bid, b in BOARDS.items():
        h = g.board_info_h(bid, b)
        if b.get("display", {}).get("present"):
            assert "#define LXVEOS_HAS_DISPLAY       1" in h
            assert "LXVEOS_DISP_DRIVER" in h and "LXVEOS_DISP_W" in h and "LXVEOS_DISP_H" in h
        else:
            assert "#define LXVEOS_HAS_DISPLAY       0" in h


def test_fixed_display_drivers_have_a_selector():
    """A fixed panel without a selector could fall through to the classic CYD probe."""
    for bid, b in BOARDS.items():
        d = b.get("display", {})
        if not d.get("present"):
            continue
        h = g.board_info_h(bid, b)
        drv = d.get("driver") or ""
        probe = bool(d.get("runtime_probe"))
        for fd in g.FIXED_DISPLAY_DRIVERS:
            want = 1 if (not probe and drv == fd) else 0
            assert f"#define LXVEOS_DISP_DRIVER_IS_{fd} {want}" in h, \
                f"{bid}: expected IS_{fd} {want} for driver {drv!r} (runtime_probe={probe})"
        if not probe:
            # A selector without a matching constructor fails the board build.
            assert drv in g.FIXED_DISPLAY_DRIVERS, \
                f"{bid}: fixed driver {drv!r} not in FIXED_DISPLAY_DRIVERS (create_panel would fall through)"


def test_board_ui_profiles_are_a_known_set():
    """A new UI profile also needs board support."""
    board_h = (ROOT / "components/lxveos_board/include/lxveos_board.h").read_text(encoding="utf-8")
    m = re.search(r"lxveos_ui_profile\s*\(\s*void\s*\)\s*;\s*//\s*(.+)", board_h)
    assert m, "could not find the ui_profile allow-set comment on lxveos_ui_profile() in lxveos_board.h"
    allowed = {p.strip() for p in m.group(1).split("|")}
    # Check known profiles so a broken parser can't pass with an empty set.
    assert {"headless", "button_gui", "keypad_gui", "touch_gui"} <= allowed, \
        f"ui_profile allow-set parsed from lxveos_board.h looks wrong: {sorted(allowed)}"
    for bid, b in BOARDS.items():
        prof = b.get("ui_profile")
        assert prof in allowed, \
            f"{bid}: ui_profile {prof!r} not in the supported set {sorted(allowed)} " \
            "(add a branch + document it on lxveos_ui_profile() in lxveos_board.h, or fix the manifest)"


def test_display_pins_emitted_when_present():
    """Missing pin data must never produce usable GPIO definitions."""
    for bid, b in BOARDS.items():
        d = b.get("display", {})
        if not d.get("present"):
            continue
        h = g.board_info_h(bid, b)
        pins = d.get("pins") if isinstance(d.get("pins"), dict) else {}
        if all(isinstance(pins.get(k), int) for k in ("sclk", "mosi", "cs", "dc")):
            assert "#define LXVEOS_DISP_HAS_PINS     1" in h, f"{bid}: expected HAS_PINS 1"
            for name, key in (("SCLK", "sclk"), ("MOSI", "mosi"), ("CS", "cs"), ("DC", "dc")):
                assert f"#define LXVEOS_DISP_PIN_{name}" in h and f" {pins[key]}" in h, \
                    f"{bid}: pin {name}={pins[key]} not emitted"
            bl = (d.get("backlight") or {}).get("pin")
            assert f"#define LXVEOS_DISP_PIN_BL       {bl if isinstance(bl, int) else -1}" in h, \
                f"{bid}: backlight pin not emitted"
        else:
            assert "#define LXVEOS_DISP_HAS_PINS     0" in h, f"{bid}: expected HAS_PINS 0"
            assert "LXVEOS_DISP_PIN_SCLK" not in h, f"{bid}: leaked pin defines without a pins block"


def test_cyd_pins_match_verified_pinout():
    """These constants come from the community pinout for the classic CYD."""
    h = g.board_info_h("cyd_2432S028_classic", BOARDS["cyd_2432S028_classic"])
    for line in ("#define LXVEOS_DISP_PIN_SCLK     14", "#define LXVEOS_DISP_PIN_MOSI     13",
                 "#define LXVEOS_DISP_PIN_MISO     12", "#define LXVEOS_DISP_PIN_CS       15",
                 "#define LXVEOS_DISP_PIN_DC       2", "#define LXVEOS_DISP_PIN_RST      -1",
                 "#define LXVEOS_DISP_PIN_BL       21"):
        assert line in h, f"CYD pinout drift: missing `{line}`"


def test_cyd_backlight_and_gap_defines():
    """The CYD uses active-high PWM and an unshifted display window."""
    h = g.board_info_h("cyd_2432S028_classic", BOARDS["cyd_2432S028_classic"])
    for line in ("#define LXVEOS_DISP_BL_PWM       1",
                 "#define LXVEOS_DISP_BL_ACTIVE_LEVEL 1",
                 "#define LXVEOS_DISP_GAP_X        0",
                 "#define LXVEOS_DISP_GAP_Y        0"):
        assert line in h, f"CYD backlight/gap drift: missing `{line}`"


def test_backlight_gap_defines_track_pins():
    """The board code reads these values only when the pin block exists."""
    bl_gap = ("LXVEOS_DISP_BL_PWM", "LXVEOS_DISP_BL_ACTIVE_LEVEL", "LXVEOS_DISP_GAP_X", "LXVEOS_DISP_GAP_Y")
    for bid, b in BOARDS.items():
        h = g.board_info_h(bid, b)
        if "#define LXVEOS_DISP_HAS_PINS     1" in h:
            for d in bl_gap:
                assert f"#define {d}" in h, f"{bid}: has pins but missing {d}"
        else:
            for d in bl_gap:
                assert d not in h, f"{bid}: emitted {d} without a pins block"


def test_cyd_touch_pins_emitted():
    """The classic CYD uses a dedicated bus for the XPT2046."""
    h = g.board_info_h("cyd_2432S028_classic", BOARDS["cyd_2432S028_classic"])
    for line in ("#define LXVEOS_TOUCH_HAS_PINS    1",
                 '#define LXVEOS_TOUCH_CONTROLLER  "XPT2046"',
                 "#define LXVEOS_TOUCH_PIN_SCLK    25",
                 "#define LXVEOS_TOUCH_PIN_MOSI    32",
                 "#define LXVEOS_TOUCH_PIN_MISO    39",
                 "#define LXVEOS_TOUCH_PIN_CS      33",
                 "#define LXVEOS_TOUCH_PIN_IRQ     36"):
        assert line in h, f"CYD touch pinout drift: missing `{line}`"


def test_cyd_35_st7796_and_shared_bus_touch():
    """The 3.5-inch CYD uses a fixed ST7796. Touch shares its SPI bus, so a second bus initialization would fail."""
    h = g.board_info_h("cyd_3248S035_r", BOARDS["cyd_3248S035_r"])
    for line in ('#define LXVEOS_DISP_DRIVER       "ST7796"',
                 "#define LXVEOS_DISP_DRIVER_IS_ST7796 1",
                 "#define LXVEOS_DISP_RUNTIME_PROBE 0",
                 "#define LXVEOS_DISP_W            320",
                 "#define LXVEOS_DISP_H            480",
                 "#define LXVEOS_DISP_PIN_BL       27",
                 "#define LXVEOS_TOUCH_SHARES_DISPLAY_BUS 1",
                 "#define LXVEOS_TOUCH_PIN_CS      33",
                 "#define LXVEOS_TOUCH_PIN_IRQ     36"):
        assert line in h, f"cyd_3248S035_r config drift: missing `{line}`"
    # Chip select and IRQ can differ on a shared bus.
    assert "#define LXVEOS_TOUCH_PIN_SCLK    14" in h and "#define LXVEOS_DISP_PIN_SCLK     14" in h


def test_classic_cyd_unaffected_by_st7796_addition():
    """The 2.8-inch CYD still probes the panel and uses separate touch pins."""
    h = g.board_info_h("cyd_2432S028_classic", BOARDS["cyd_2432S028_classic"])
    assert "#define LXVEOS_DISP_DRIVER_IS_ST7796 0" in h
    assert "#define LXVEOS_TOUCH_SHARES_DISPLAY_BUS 0" in h
    assert "#define LXVEOS_DISP_RUNTIME_PROBE 1" in h


def test_touch_block_absent_without_verified_pins():
    """A controller name alone cannot establish the touch wiring."""
    for bid, b in BOARDS.items():
        _tit, tpins = g._touch_with_pins(b.get("input") or [])
        h = g.board_info_h(bid, b)
        if tpins is None:
            assert "#define LXVEOS_TOUCH_HAS_PINS    0" in h, f"{bid}: expected TOUCH_HAS_PINS 0"
            assert "LXVEOS_TOUCH_PIN_SCLK" not in h, f"{bid}: leaked touch pins without a verified pin set"


def test_input_summary_emitted():
    """Headless boards need an empty input list and a zero count."""
    for bid, b in BOARDS.items():
        h = g.board_info_h(bid, b)
        n = len(b.get("input") or [])
        assert f"#define LXVEOS_INPUT_COUNT       {n}" in h, f"{bid}: input count {n} not emitted"
        assert "#define LXVEOS_INPUT_LIST(X)" in h, f"{bid}: input list macro missing"
        assert h.count("    X(") == n, f"{bid}: expected {n} X() rows, got {h.count('    X(')}"


def test_validation_catches_broken_board():
    bad = {"Bad-ID": {"chip": "esp32", "flash_size": "3MB",
                      "build": {"idf_target": "esp32s3", "partition_csv": "partitions/nope.csv"},
                      "ui_profile": "x", "features": {"wifi": "maybe"},
                      "display": {"present": True}}}
    errs = g.validate_manifest(bad)
    assert len(errs) >= 8, errs


def test_validation_catches_fixed_driver_without_selector():
    """Only runtime probes can resolve a panel without a fixed selector."""
    base = {"chip": "esp32", "flash_size": "4MB",
            "build": {"idf_target": "esp32", "partition_csv": "partitions/default.csv"}, "ui_profile": "x"}
    fixed = {"B": {**base, "display": {"present": True, "driver": "ZZ9999", "native_w": 100, "native_h": 100,
                                       "bus": "spi", "hal_backend": "esp_lcd", "runtime_probe": False}}}
    assert any("no create_panel selector" in e for e in g.validate_manifest(fixed)), g.validate_manifest(fixed)
    probe = {"B": {**base, "display": {"present": True, "driver": "A|B", "native_w": 100, "native_h": 100,
                                       "bus": "spi", "hal_backend": "esp_lcd", "runtime_probe": True}}}
    assert not any("no create_panel selector" in e for e in g.validate_manifest(probe))
