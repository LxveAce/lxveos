// The policy stays independent of ESP-IDF so tests can exercise it without a bus.
#include "lxveos_spibus.h"

#include <stddef.h>   // NULL

lxveos_spibus_action_t lxveos_spibus_acquire_action(int cur, int *next)
{
    if (cur < 0) {
        cur = 0;   // defensive: never let a corrupted count skip the init
    }
    if (next != NULL) {
        *next = cur + 1;
    }
    return (cur == 0) ? LXVEOS_SPIBUS_INIT : LXVEOS_SPIBUS_NONE;
}

lxveos_spibus_action_t lxveos_spibus_release_action(int cur, int *next)
{
    if (cur <= 0) {
        if (next != NULL) {
            *next = 0;
        }
        return LXVEOS_SPIBUS_NONE;   // nothing held -> nothing to free
    }
    int n = cur - 1;
    if (next != NULL) {
        *next = n;
    }
    return (n == 0) ? LXVEOS_SPIBUS_FREE : LXVEOS_SPIBUS_NONE;
}
