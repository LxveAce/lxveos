#pragma once
// A controllable monotonic clock lets host tests check timeouts without sleeping.
#include <stdint.h>

int64_t esp_timer_get_time(void);
