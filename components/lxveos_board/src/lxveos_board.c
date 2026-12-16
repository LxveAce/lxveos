// The generated board data fixes the display wiring. The classic CYD
// still needs a runtime check because two panels share that wiring.
#include "lxveos_board.h"
#include "lxveos_board_panel.h"
#include "bsp/display.h"
#include "bsp/touch.h"
#include "board_info.h"
#include "esp_log.h"

#if LXVEOS_HAS_DISPLAY
#include <stdio.h>
#include "nvs.h"
#if LXVEOS_DISP_HAS_PINS
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "driver/spi_master.h"
#include "esp_check.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_vendor.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_ili9341.h"
#if LXVEOS_DISP_DRIVER_IS_ST7796
#include "esp_lcd_st7796.h"
#endif
#if LXVEOS_TOUCH_HAS_PINS
#include "esp_lcd_touch.h"
#include "esp_lcd_touch_xpt2046.h"
#endif
#endif
#endif

static const char *TAG = "lxveos_board";

const char *lxveos_board_id(void) { return LXVEOS_BOARD_ID; }
const char *lxveos_board_chip(void) { return LXVEOS_CHIP; }
const char *lxveos_ui_profile(void) { return LXVEOS_UI_PROFILE; }

#if LXVEOS_HAS_DISPLAY

#define LXVEOS_NVS_NS    "lxveos"
#define LXVEOS_NVS_PANEL "disp_panel"

static char s_panel[24];  // panel driver resolved for this boot; stable for the process

// Fixed boards use LXVEOS_DISP_DRIVER. The classic CYD's ILI9341 (1 USB)
// and ST7789 (2 USB) share a pinout. On first boot, create_panel() checks
// RDID4 and caches the driver in NVS so later boots can skip the probe.
static void resolve_panel(void)
{
#if LXVEOS_DISP_RUNTIME_PROBE
    s_panel[0] = '\0';
    nvs_handle_t h;
    if (nvs_open(LXVEOS_NVS_NS, NVS_READONLY, &h) == ESP_OK) {
        size_t len = sizeof(s_panel);
        esp_err_t r = nvs_get_str(h, LXVEOS_NVS_PANEL, s_panel, &len);
        nvs_close(h);
        if (r == ESP_OK) {
            ESP_LOGI(TAG, "panel: %s (cached)", s_panel);
            return;
        }
    }
    // Keep the placeholder in memory. Saving it to NVS would prevent
    // create_panel() from probing for the actual driver.
    snprintf(s_panel, sizeof(s_panel), "%s", LXVEOS_DISP_DRIVER);
    ESP_LOGI(TAG, "panel: %s (provisional; probe resolves at display bring-up)", s_panel);
#else
    snprintf(s_panel, sizeof(s_panel), "%s", LXVEOS_DISP_DRIVER);
    ESP_LOGI(TAG, "panel: %s (fixed)", s_panel);
#endif
}

const char *bsp_display_panel(void) { return s_panel; }

#if LXVEOS_DISP_HAS_PINS
// Current SPI displays use HSPI (SPI2).
#define LXVEOS_LCD_SPI_HOST  SPI2_HOST

static esp_lcd_panel_io_handle_t s_panel_io;      // valid after a successful bring_up_panel_io()
static esp_lcd_panel_handle_t    s_panel_handle;  // concrete panel, valid after create_panel()
static uint8_t s_probe_d3[3];                     // RDID4 (0xD3) read at bring-up: 00 93 41 => ILI9341

#if LXVEOS_DISP_PIN_BL >= 0
// The CYD backlight is active high. Active-low panels need the opposite
// PWM duty cycle. The 5 kHz carrier avoids visible flicker.
#define LXVEOS_BL_LEDC_MODE     LEDC_LOW_SPEED_MODE
#define LXVEOS_BL_LEDC_TIMER    LEDC_TIMER_0
#define LXVEOS_BL_LEDC_CHANNEL  LEDC_CHANNEL_0
#define LXVEOS_BL_DUTY_MAX      ((1 << 10) - 1)   // 10-bit resolution
static bool s_bl_pwm;   // true once the LEDC channel is configured (else fall back to GPIO on/off)

static esp_err_t backlight_init(void)
{
#if LXVEOS_DISP_BL_PWM
    const ledc_timer_config_t tcfg = {
        .speed_mode = LXVEOS_BL_LEDC_MODE,
        .timer_num = LXVEOS_BL_LEDC_TIMER,
        .duty_resolution = LEDC_TIMER_10_BIT,
        .freq_hz = 5000,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_RETURN_ON_ERROR(ledc_timer_config(&tcfg), TAG, "backlight ledc timer");
    const ledc_channel_config_t ccfg = {
        .gpio_num = LXVEOS_DISP_PIN_BL,
        .speed_mode = LXVEOS_BL_LEDC_MODE,
        .channel = LXVEOS_BL_LEDC_CHANNEL,
        .timer_sel = LXVEOS_BL_LEDC_TIMER,
        .duty = 0,
        .hpoint = 0,
    };
    ESP_RETURN_ON_ERROR(ledc_channel_config(&ccfg), TAG, "backlight ledc channel");
    s_bl_pwm = true;
    ESP_LOGI(TAG, "backlight LEDC PWM on GPIO%d (active-%s)", LXVEOS_DISP_PIN_BL,
             LXVEOS_DISP_BL_ACTIVE_LEVEL ? "HIGH" : "LOW");
    return bsp_display_backlight_set(100);   // full brightness
#else
    const gpio_config_t blcfg = {
        .pin_bit_mask = 1ULL << LXVEOS_DISP_PIN_BL,
        .mode = GPIO_MODE_OUTPUT,
    };
    ESP_RETURN_ON_ERROR(gpio_config(&blcfg), TAG, "backlight gpio");
    gpio_set_level(LXVEOS_DISP_PIN_BL, LXVEOS_DISP_BL_ACTIVE_LEVEL);   // on
    ESP_LOGI(TAG, "backlight GPIO%d -> on (active-%s)", LXVEOS_DISP_PIN_BL,
             LXVEOS_DISP_BL_ACTIVE_LEVEL ? "HIGH" : "LOW");
    return ESP_OK;
#endif
}
#endif  // LXVEOS_DISP_PIN_BL >= 0

// The display pins in cyd_boards.json come from community reports.
// CI checks compilation only. The pinout still needs a bench test.
static esp_err_t bring_up_panel_io(void)
{
    const spi_bus_config_t buscfg = {
        .sclk_io_num = LXVEOS_DISP_PIN_SCLK,
        .mosi_io_num = LXVEOS_DISP_PIN_MOSI,
        .miso_io_num = LXVEOS_DISP_PIN_MISO,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = LXVEOS_DISP_W * 80 * 2,  // ~80 lines of RGB565 per transfer
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(LXVEOS_LCD_SPI_HOST, &buscfg, SPI_DMA_CH_AUTO),
                        TAG, "display SPI bus init");

    const esp_lcd_panel_io_spi_config_t iocfg = {
        .cs_gpio_num = LXVEOS_DISP_PIN_CS,
        .dc_gpio_num = LXVEOS_DISP_PIN_DC,
        .spi_mode = 0,
        .pclk_hz = 20 * 1000 * 1000,
        .lcd_cmd_bits = 8,
        .lcd_param_bits = 8,
        .trans_queue_depth = 10,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)LXVEOS_LCD_SPI_HOST,
                        &iocfg, &s_panel_io), TAG, "display panel-IO");
    ESP_LOGI(TAG, "panel-IO up: SPI2 sclk=%d mosi=%d cs=%d dc=%d bl=%d", LXVEOS_DISP_PIN_SCLK,
             LXVEOS_DISP_PIN_MOSI, LXVEOS_DISP_PIN_CS, LXVEOS_DISP_PIN_DC, LXVEOS_DISP_PIN_BL);

    // An open bus can read all zeroes or all ones. RDDID checks for a
    // response before RDID4 distinguishes the two CYD panels.
    uint8_t id04[3] = {0}, idd3[3] = {0};
    esp_err_t r04 = esp_lcd_panel_io_rx_param(s_panel_io, 0x04, id04, sizeof(id04));
    esp_err_t rd3 = esp_lcd_panel_io_rx_param(s_panel_io, 0xD3, idd3, sizeof(idd3));
    ESP_LOGI(TAG, "panel probe: RDDID(0x04)=%02x %02x %02x [%s]  RDID4(0xD3)=%02x %02x %02x [%s]",
             id04[0], id04[1], id04[2], esp_err_to_name(r04),
             idd3[0], idd3[1], idd3[2], esp_err_to_name(rd3));
    s_probe_d3[0] = idd3[0];  // kept for create_panel()'s ILI9341 (00 93 41) vs ST7789 decision
    s_probe_d3[1] = idd3[1];
    s_probe_d3[2] = idd3[2];

#if LXVEOS_DISP_PIN_BL >= 0
    ESP_RETURN_ON_ERROR(backlight_init(), TAG, "backlight");
#endif
    return ESP_OK;
}

#if LXVEOS_DISP_RUNTIME_PROBE
// A failed cache write only costs another 0xD3 probe at the next boot.
static void cache_resolved_panel(const char *name)
{
    nvs_handle_t h;
    if (nvs_open(LXVEOS_NVS_NS, NVS_READWRITE, &h) != ESP_OK) {
        return;
    }
    if (nvs_set_str(h, LXVEOS_NVS_PANEL, name) == ESP_OK) {
        nvs_commit(h);
    }
    nvs_close(h);
}
#endif

// On the CYD, reset is tied to EN, so reset_gpio_num can be -1.
// The panel variant and the green test fill still need hardware checks.
static esp_err_t create_panel(void)
{
    esp_lcd_panel_dev_config_t pcfg = {
        .reset_gpio_num = LXVEOS_DISP_PIN_RST,        // -1 == RST tied to EN (no dedicated reset line)
        .rgb_ele_order = LCD_RGB_ELEMENT_ORDER_BGR,   // CYD panels are BGR
        .bits_per_pixel = 16,
    };
    const char *panel_name;
    bool invert;
#if LXVEOS_DISP_RUNTIME_PROBE
    const bool is_ili9341 = (s_probe_d3[0] == 0x00 && s_probe_d3[1] == 0x93 && s_probe_d3[2] == 0x41);
    if (is_ili9341) {
        ESP_RETURN_ON_ERROR(esp_lcd_new_panel_ili9341(s_panel_io, &pcfg, &s_panel_handle), TAG, "new ili9341");
    } else {
        ESP_RETURN_ON_ERROR(esp_lcd_new_panel_st7789(s_panel_io, &pcfg, &s_panel_handle), TAG, "new st7789");
    }
    invert = !is_ili9341;   // ST7789 needs inversion; ILI9341 does not
    panel_name = lxveos_panel_from_probe_d3(s_probe_d3);   // "ILI9341" / "ST7789" (host-tested decision)
#elif LXVEOS_DISP_DRIVER_IS_ST7796
    // The 3.5-inch ST7796 and the ILI9341 don't need the ST7789 color inversion.
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_st7796(s_panel_io, &pcfg, &s_panel_handle), TAG, "new st7796");
    invert = false;
    panel_name = "ST7796";
#else
    // A fixed panel must never fall through to the classic CYD probe.
    // Its selector in FIXED_DISPLAY_DRIVERS needs a matching constructor.
#error "create_panel: board has display pins but no panel constructor for its fixed driver"
#endif
    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(s_panel_handle), TAG, "panel reset");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(s_panel_handle), TAG, "panel init");
    // Some panels start the visible area away from the RAM origin.
    esp_lcd_panel_set_gap(s_panel_handle, LXVEOS_DISP_GAP_X, LXVEOS_DISP_GAP_Y);
    esp_lcd_panel_invert_color(s_panel_handle, invert);
    esp_lcd_panel_disp_on_off(s_panel_handle, true);

    snprintf(s_panel, sizeof(s_panel), "%s", panel_name);
#if LXVEOS_DISP_RUNTIME_PROBE
    cache_resolved_panel(panel_name);
#endif

    // The classic CYD has no PSRAM. Identical pixels let queued draws share
    // one static 16-line buffer. Check byte order and color on hardware.
    static uint16_t band[LXVEOS_DISP_W * 16];
    const uint16_t green = 0x3FE2;   // #39FF14 in RGB565
    for (int i = 0; i < LXVEOS_DISP_W * 16; i++) {
        band[i] = green;
    }
    for (int y = 0; y < LXVEOS_DISP_H; y += 16) {
        int h = (y + 16 <= LXVEOS_DISP_H) ? 16 : (LXVEOS_DISP_H - y);
        esp_lcd_panel_draw_bitmap(s_panel_handle, 0, y, LXVEOS_DISP_W, y + h, band);
    }
    ESP_LOGI(TAG, "panel up: %s %dx%d initialised + filled (proof-of-life)",
             panel_name, LXVEOS_DISP_W, LXVEOS_DISP_H);
    return ESP_OK;
}

#if LXVEOS_TOUCH_HAS_PINS
// The touch controller feeds LVGL. Its orientation and coordinates still
// need calibration on hardware.
#define LXVEOS_TOUCH_SPI_HOST  SPI3_HOST
static esp_lcd_touch_handle_t s_touch;   // valid after create_touch()

static esp_err_t create_touch(void)
{
#if LXVEOS_TOUCH_SHARES_DISPLAY_BUS
    // The 3.5-inch CYD shares SCLK, MOSI and MISO with the display.
    // bsp_display_start() already owns that bus. Initializing it again panics.
    const spi_host_device_t touch_host = LXVEOS_LCD_SPI_HOST;
#else
    // Classic CYDs use separate touch pins and have SPI3 free.
    const spi_host_device_t touch_host = LXVEOS_TOUCH_SPI_HOST;
    const spi_bus_config_t tbus = {
        .sclk_io_num = LXVEOS_TOUCH_PIN_SCLK,
        .mosi_io_num = LXVEOS_TOUCH_PIN_MOSI,
        .miso_io_num = LXVEOS_TOUCH_PIN_MISO,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(touch_host, &tbus, SPI_DMA_CH_AUTO), TAG, "touch spi bus");
#endif

    esp_lcd_panel_io_handle_t tio;
    const esp_lcd_panel_io_spi_config_t tio_cfg = ESP_LCD_TOUCH_IO_SPI_XPT2046_CONFIG(LXVEOS_TOUCH_PIN_CS);
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)touch_host, &tio_cfg,
                        &tio), TAG, "touch panel-IO");

    const esp_lcd_touch_config_t tcfg = {
        .x_max = LXVEOS_DISP_W,
        .y_max = LXVEOS_DISP_H,
        .rst_gpio_num = -1,
        .int_gpio_num = LXVEOS_TOUCH_PIN_IRQ,
        .flags = { .swap_xy = 0, .mirror_x = 0, .mirror_y = 0 },
    };
    ESP_RETURN_ON_ERROR(esp_lcd_touch_new_spi_xpt2046(tio, &tcfg, &s_touch), TAG, "xpt2046");
    ESP_LOGI(TAG, "touch: XPT2046 cs=%d irq=%d on host %d (%s)", LXVEOS_TOUCH_PIN_CS, LXVEOS_TOUCH_PIN_IRQ,
             (int)touch_host, LXVEOS_TOUCH_SHARES_DISPLAY_BUS ? "shared display bus" : "own bus");
    return ESP_OK;
}
#endif  // LXVEOS_TOUCH_HAS_PINS
#endif  // LXVEOS_DISP_HAS_PINS

esp_err_t bsp_display_start(void)
{
    resolve_panel();
    ESP_LOGI(TAG, "display: %s %dx%d bus=%s backend=%s", s_panel, LXVEOS_DISP_W, LXVEOS_DISP_H,
             LXVEOS_DISP_BUS, LXVEOS_DISP_BACKEND);
#if LXVEOS_DISP_HAS_PINS
    ESP_RETURN_ON_ERROR(bring_up_panel_io(), TAG, "display bring-up");
    ESP_RETURN_ON_ERROR(create_panel(), TAG, "panel create");
#else
    // A null pinout means the display wiring has yet to be verified.
#endif
    return ESP_OK;
}

esp_err_t bsp_display_get_caps(lxve_display_caps_t *out)
{
    if (!out) return ESP_ERR_INVALID_ARG;
    out->width = LXVEOS_DISP_W;
    out->height = LXVEOS_DISP_H;
    out->bpp = 16;
    out->is_epaper = false;
    out->has_backlight = true;
    return ESP_OK;
}

esp_err_t bsp_display_backlight_set(uint8_t pct)
{
    if (pct > 100) {
        pct = 100;
    }
#if LXVEOS_DISP_HAS_PINS && LXVEOS_DISP_PIN_BL >= 0
    if (s_bl_pwm) {
        uint32_t duty = (uint32_t)pct * LXVEOS_BL_DUTY_MAX / 100;
#if !LXVEOS_DISP_BL_ACTIVE_LEVEL
        duty = LXVEOS_BL_DUTY_MAX - duty;   // active-LOW panel: invert so 100% is still brightest
#endif
        ESP_RETURN_ON_ERROR(ledc_set_duty(LXVEOS_BL_LEDC_MODE, LXVEOS_BL_LEDC_CHANNEL, duty),
                            TAG, "backlight duty");
        return ledc_update_duty(LXVEOS_BL_LEDC_MODE, LXVEOS_BL_LEDC_CHANNEL);
    }
    // Non-PWM panel: on/off only. Any non-zero request is "on" at the active level.
    gpio_set_level(LXVEOS_DISP_PIN_BL, pct ? LXVEOS_DISP_BL_ACTIVE_LEVEL : !LXVEOS_DISP_BL_ACTIVE_LEVEL);
    return ESP_OK;
#else
    (void)pct;   // display board with no backlight pin in the manifest yet
    return ESP_OK;
#endif
}

void *bsp_display_panel_handle(void)
{
#if LXVEOS_DISP_HAS_PINS
    return s_panel_handle;
#else
    return NULL;
#endif
}
void *bsp_display_io_handle(void)
{
#if LXVEOS_DISP_HAS_PINS
    return s_panel_io;
#else
    return NULL;
#endif
}
void *bsp_touch_handle(void)
{
#if LXVEOS_DISP_HAS_PINS && LXVEOS_TOUCH_HAS_PINS
    return s_touch;
#else
    return NULL;
#endif
}

#else  // headless — no panel

const char *bsp_display_panel(void) { return ""; }
void *bsp_display_panel_handle(void) { return NULL; }
void *bsp_display_io_handle(void) { return NULL; }
void *bsp_touch_handle(void) { return NULL; }

esp_err_t bsp_display_start(void) { return ESP_OK; }

esp_err_t bsp_display_get_caps(lxve_display_caps_t *out)
{
    if (!out) return ESP_ERR_INVALID_ARG;
    *out = (lxve_display_caps_t){0};
    return ESP_OK;
}

esp_err_t bsp_display_backlight_set(uint8_t pct)
{
    (void)pct;
    return ESP_OK;
}

#endif  // LXVEOS_HAS_DISPLAY

esp_err_t bsp_input_start(void)
{
    // An IMU supplies application events rather than pointer or keypad input.
#if LXVEOS_INPUT_COUNT > 0
#define X(cls, ctrl, bus, lvgl) \
    ESP_LOGI(TAG, "input: %-9s ctrl=%-10s bus=%-4s lvgl=%s", cls, (ctrl)[0] ? (ctrl) : "-", bus, lvgl);
    LXVEOS_INPUT_LIST(X)
#undef X
#else
    ESP_LOGI(TAG, "input: none (headless)");
#endif
#if LXVEOS_DISP_HAS_PINS && LXVEOS_TOUCH_HAS_PINS
    ESP_RETURN_ON_ERROR(create_touch(), TAG, "touch");
#endif
    return ESP_OK;
}

esp_err_t lxveos_board_init(void)
{
    ESP_LOGI(TAG, "board '%s' (chip %s, ui '%s')", LXVEOS_BOARD_ID, LXVEOS_CHIP, LXVEOS_UI_PROFILE);
    ESP_ERROR_CHECK(bsp_display_start());
    ESP_ERROR_CHECK(bsp_input_start());
    return ESP_OK;
}
