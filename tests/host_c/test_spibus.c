#include "lxveos_spibus.h"

#include <assert.h>
#include <stdio.h>

static void test_acquire_action(void)
{
    int next = -99;
    assert(lxveos_spibus_acquire_action(0, &next) == LXVEOS_SPIBUS_INIT && next == 1);
    assert(lxveos_spibus_acquire_action(1, &next) == LXVEOS_SPIBUS_NONE && next == 2);
    assert(lxveos_spibus_acquire_action(5, &next) == LXVEOS_SPIBUS_NONE && next == 6);
    assert(lxveos_spibus_acquire_action(-3, &next) == LXVEOS_SPIBUS_INIT && next == 1);
    assert(lxveos_spibus_acquire_action(0, NULL) == LXVEOS_SPIBUS_INIT);
}

static void test_release_action(void)
{
    int next = -99;
    assert(lxveos_spibus_release_action(2, &next) == LXVEOS_SPIBUS_NONE && next == 1);
    assert(lxveos_spibus_release_action(1, &next) == LXVEOS_SPIBUS_FREE && next == 0);
    assert(lxveos_spibus_release_action(0, &next) == LXVEOS_SPIBUS_NONE && next == 0);
    assert(lxveos_spibus_release_action(-1, &next) == LXVEOS_SPIBUS_NONE && next == 0);
    assert(lxveos_spibus_release_action(1, NULL) == LXVEOS_SPIBUS_FREE);
}

static void test_shared_lifecycle(void)
{
    // The first client to release the bus must leave it available to the second.
    int c = 0, next;
    assert(lxveos_spibus_acquire_action(c, &next) == LXVEOS_SPIBUS_INIT); c = next;   // subghz.begin -> init
    assert(c == 1);
    assert(lxveos_spibus_acquire_action(c, &next) == LXVEOS_SPIBUS_NONE); c = next;   // nrf24.begin -> reuse
    assert(c == 2);
    assert(lxveos_spibus_release_action(c, &next) == LXVEOS_SPIBUS_NONE); c = next;   // subghz.end -> KEEP bus
    assert(c == 1);
    assert(lxveos_spibus_release_action(c, &next) == LXVEOS_SPIBUS_FREE); c = next;   // nrf24.end -> free
    assert(c == 0);
    assert(lxveos_spibus_release_action(c, &next) == LXVEOS_SPIBUS_NONE); c = next;
    assert(c == 0);
}

int main(void)
{
    test_acquire_action();
    test_release_action();
    test_shared_lifecycle();
    printf("test_spibus: all tests passed\n");
    return 0;
}
