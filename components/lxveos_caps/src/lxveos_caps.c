#include "lxveos_caps.h"

#include <stddef.h>
#include <stdio.h>

#include "esp_log.h"
#include "sdkconfig.h"

static const char *TAG = "lxveos_caps";

static const char *const CAP_NAMES[LXVEOS_CAP_COUNT] = {
    [LXVEOS_CAP_WIFI]       = "wifi",
    [LXVEOS_CAP_BLE]        = "ble",
    [LXVEOS_CAP_BT_CLASSIC] = "bt_classic",
    [LXVEOS_CAP_DISPLAY]    = "display",
    [LXVEOS_CAP_STORAGE]    = "storage",
    [LXVEOS_CAP_GPS]        = "gps",
    [LXVEOS_CAP_IR_RX]      = "ir_rx",
    [LXVEOS_CAP_SUBGHZ]     = "subghz",
    [LXVEOS_CAP_NRF24]      = "nrf24",
    [LXVEOS_CAP_NFC]        = "nfc",
    [LXVEOS_CAP_WIFI_5GHZ]  = "wifi_5ghz",
    [LXVEOS_CAP_IR_TX]      = "ir_tx",
};

#define CAP_BIT(c) ((lxveos_cap_mask_t)1u << (c))

static lxveos_cap_mask_t s_active;  // resolved by lxveos_caps_probe(); 0 until then

// Kconfig leaves disabled booleans undefined.
static lxveos_cap_mask_t builtin_mask(void)
{
    lxveos_cap_mask_t m = 0;
#ifdef CONFIG_LXVEOS_HAS_WIFI
    m |= CAP_BIT(LXVEOS_CAP_WIFI);
#endif
#ifdef CONFIG_LXVEOS_HAS_BLE
    m |= CAP_BIT(LXVEOS_CAP_BLE);
#endif
#ifdef CONFIG_LXVEOS_HAS_BT_CLASSIC
    m |= CAP_BIT(LXVEOS_CAP_BT_CLASSIC);
#endif
#ifdef CONFIG_LXVEOS_HAS_DISPLAY
    m |= CAP_BIT(LXVEOS_CAP_DISPLAY);
#endif
#ifdef CONFIG_LXVEOS_HAS_STORAGE
    m |= CAP_BIT(LXVEOS_CAP_STORAGE);
#endif
#ifdef CONFIG_LXVEOS_HAS_GPS
    m |= CAP_BIT(LXVEOS_CAP_GPS);
#endif
#ifdef CONFIG_LXVEOS_HAS_IR_RX
    m |= CAP_BIT(LXVEOS_CAP_IR_RX);
#endif
#ifdef CONFIG_LXVEOS_HAS_IR_TX
    m |= CAP_BIT(LXVEOS_CAP_IR_TX);
#endif
#ifdef CONFIG_LXVEOS_HAS_SUBGHZ
    m |= CAP_BIT(LXVEOS_CAP_SUBGHZ);
#endif
#ifdef CONFIG_LXVEOS_HAS_NRF24
    m |= CAP_BIT(LXVEOS_CAP_NRF24);
#endif
#ifdef CONFIG_LXVEOS_HAS_NFC
    m |= CAP_BIT(LXVEOS_CAP_NFC);
#endif
    return m;
}

lxveos_cap_mask_t lxveos_caps_builtin(void)
{
    return builtin_mask();
}

// The manifest keeps built-in and attachable capabilities mutually exclusive.
static lxveos_cap_mask_t addon_mask(void)
{
    lxveos_cap_mask_t m = 0;
#ifdef CONFIG_LXVEOS_ADDON_STORAGE
    m |= CAP_BIT(LXVEOS_CAP_STORAGE);
#endif
#ifdef CONFIG_LXVEOS_ADDON_GPS
    m |= CAP_BIT(LXVEOS_CAP_GPS);
#endif
#ifdef CONFIG_LXVEOS_ADDON_IR_RX
    m |= CAP_BIT(LXVEOS_CAP_IR_RX);
#endif
#ifdef CONFIG_LXVEOS_ADDON_IR_TX
    m |= CAP_BIT(LXVEOS_CAP_IR_TX);
#endif
#ifdef CONFIG_LXVEOS_ADDON_SUBGHZ
    m |= CAP_BIT(LXVEOS_CAP_SUBGHZ);
#endif
#ifdef CONFIG_LXVEOS_ADDON_NRF24
    m |= CAP_BIT(LXVEOS_CAP_NRF24);
#endif
#ifdef CONFIG_LXVEOS_ADDON_NFC
    m |= CAP_BIT(LXVEOS_CAP_NFC);
#endif
    return m;
}

lxveos_cap_mask_t lxveos_caps_addon(void)
{
    return addon_mask();
}

bool lxveos_cap_is_addon(lxveos_cap_t cap)
{
    if ((int)cap < 0 || cap >= LXVEOS_CAP_COUNT) {
        return false;
    }
    return (addon_mask() & CAP_BIT(cap)) != 0;
}

const char *lxveos_cap_name(lxveos_cap_t cap)
{
    if ((int)cap < 0 || cap >= LXVEOS_CAP_COUNT || CAP_NAMES[cap] == NULL) {
        return "?";
    }
    return CAP_NAMES[cap];
}

bool lxveos_cap_active(lxveos_cap_t cap)
{
    if ((int)cap < 0 || cap >= LXVEOS_CAP_COUNT) {
        return false;
    }
    return (s_active & CAP_BIT(cap)) != 0;
}

lxveos_cap_mask_t lxveos_caps_active(void)
{
    return s_active;
}

lxveos_cap_mask_t lxveos_caps_probe(void)
{
    // The active mask currently reflects the build configuration only.
    s_active = builtin_mask();

    char line[160];
    size_t n = 0;
    line[0] = '\0';
    for (int c = 0; c < LXVEOS_CAP_COUNT; c++) {
        if (!(s_active & CAP_BIT(c))) {
            continue;
        }
        int w = snprintf(line + n, sizeof(line) - n, "%s%s", n ? " " : "", lxveos_cap_name((lxveos_cap_t)c));
        if (w > 0 && (size_t)w < sizeof(line) - n) {
            n += (size_t)w;
        }
    }
    ESP_LOGI(TAG, "capabilities (%d active): %s", __builtin_popcount((unsigned)s_active), n ? line : "(none)");
    return s_active;
}
