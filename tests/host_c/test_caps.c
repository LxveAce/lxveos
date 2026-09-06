#include <assert.h>
#include <stdint.h>
#include <string.h>

#include "lxveos_caps.h"

#define CAP_BIT(cap) ((uint32_t)1u << (cap))

int main(void)
{
    const lxveos_cap_mask_t built = lxveos_caps_builtin();

    /* These numeric positions are the LXVEOS/1 wire ABI consumed by Cyber Controller. */
    assert(LXVEOS_CAP_WIFI_5GHZ == 10);
    assert(LXVEOS_CAP_IR_TX == 11);
    assert(LXVEOS_CAP_COUNT == 12);
    assert(built == ((uint32_t)1u << 0 | (uint32_t)1u << 10));
    assert((built & CAP_BIT(LXVEOS_CAP_WIFI)) != 0);
    assert((built & CAP_BIT(LXVEOS_CAP_WIFI_5GHZ)) != 0);
    assert(strcmp(lxveos_cap_name(LXVEOS_CAP_WIFI_5GHZ), "wifi_5ghz") == 0);

    const lxveos_cap_mask_t active = lxveos_caps_probe();
    assert(active == built);
    assert(lxveos_cap_active(LXVEOS_CAP_WIFI_5GHZ));
    return 0;
}
