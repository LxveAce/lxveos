#pragma once
// The board interface follows esp-bsp. The IMU sends application events
// rather than acting as an LVGL input device.
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

// Bring up the board's input sources declared in the manifest. No-op on boards with no input.
esp_err_t bsp_input_start(void);

// Cast to esp_lcd_touch_handle_t for LVGL. The handle stays NULL until
// bsp_input_start() succeeds and on boards without verified touch pins.
void *bsp_touch_handle(void);

#ifdef __cplusplus
}
#endif
