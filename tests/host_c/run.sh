#!/bin/sh
# These tests use the host compiler and local stubs. Set CC to choose a compiler.
set -eu
CC="${CC:-cc}"
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(CDPATH= cd -- "$here/../.." && pwd)
out="${TMPDIR:-/tmp}/lxveos_host_test"

build_arm() {
    "$CC" -std=gnu11 -O1 -Wall "$@" \
        -I"$root/components/lxveos_arm/include" -I"$here/stubs" \
        "$here/test_arm.c" "$root/components/lxveos_arm/src/lxveos_arm.c" -o "$out"
    "$out"
}
build_arm                      # default build: offensive TX compiled in
build_arm -DLXVEOS_TX_DISABLE  # conservative build: the emitter is stripped

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_formenc/include" \
    "$here/test_formenc.c" "$root/components/lxveos_formenc/src/lxveos_formenc.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_evt/include" \
    "$here/test_evt.c" "$root/components/lxveos_evt/src/lxveos_evt.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_cliutil/include" \
    "$here/test_cliutil.c" "$root/components/lxveos_cliutil/src/lxveos_cliutil.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_hidmap/include" \
    "$here/test_hidmap.c" "$root/components/lxveos_hidmap/src/lxveos_hidmap.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_radiomath/include" \
    "$here/test_radiomath.c" "$root/components/lxveos_radiomath/src/lxveos_radiomath.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_wifi/include" -I"$here/stubs" \
    "$here/test_wifi_labels.c" "$root/components/lxveos_wifi/src/lxveos_wifi_labels.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_wifi/include" \
    "$here/test_wifi_eapol.c" "$root/components/lxveos_wifi/src/lxveos_wifi_eapol.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_wifi/include" \
    "$here/test_wifi_essidmap.c" "$root/components/lxveos_wifi/src/lxveos_wifi_essidmap.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_wifi/include" \
    "$here/test_wifi_analytics.c" "$root/components/lxveos_wifi/src/lxveos_wifi_audit.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_nmea/include" \
    "$here/test_nmea.c" "$root/components/lxveos_nmea/src/lxveos_nmea.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_cfg/include" \
    "$here/test_cfg.c" "$root/components/lxveos_cfg/src/lxveos_cfg.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_pcap/include" \
    "$here/test_pcap.c" "$root/components/lxveos_pcap/src/lxveos_pcap.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_baseline/include" \
    "$here/test_baseline.c" "$root/components/lxveos_baseline/src/lxveos_baseline.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_monitor/include" \
    "$here/test_monitor.c" "$root/components/lxveos_monitor/src/lxveos_monitor.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_macro/include" \
    "$here/test_macro.c" "$root/components/lxveos_macro/src/lxveos_macro.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_ble/include" -I"$root/components/lxveos_ble/src" -I"$here/stubs" \
    "$here/test_ble_labels.c" "$root/components/lxveos_ble/src/lxveos_ble_labels.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_ir/include" -I"$here/stubs" \
    "$here/test_ir_decode.c" "$root/components/lxveos_ir/src/lxveos_ir_decode.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_board/include" \
    "$here/test_board_panel.c" "$root/components/lxveos_board/src/lxveos_board_panel.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_spibus/include" -I"$here/stubs" \
    "$here/test_spibus.c" "$root/components/lxveos_spibus/src/lxveos_spibus_policy.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_gui/src" -I"$root/components/lxveos_caps/include" \
    -I"$root/components/lxveos_arm/include" -I"$here/stubs" \
    "$here/test_gui_menu.c" "$root/components/lxveos_gui/src/lxveos_gui_menu.c" \
    "$root/components/lxveos_caps/src/lxveos_ops.c" "$root/components/lxveos_caps/src/lxveos_caps.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_evilportal/src" \
    "$here/test_evilportal_dns.c" "$root/components/lxveos_evilportal/src/lxveos_evilportal_dns.c" -o "$out"
"$out"

"$CC" -std=gnu11 -O1 -Wall \
    -I"$root/components/lxveos_nfc/include" -I"$here/stubs" \
    "$here/test_nfc_labels.c" "$root/components/lxveos_nfc/src/lxveos_nfc_labels.c" -o "$out"
"$out"

echo "host-c: all tests passed"
