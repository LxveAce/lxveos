idf_component_register(
    SRCS "src/lxveos_board.c" "src/lxveos_board_panel.c"
    INCLUDE_DIRS "include"
    REQUIRES lxveos_config
    PRIV_REQUIRES nvs_flash esp_lcd esp_driver_spi esp_driver_gpio esp_driver_ledc esp_lcd_ili9341
                  esp_lcd_st7796 esp_lcd_touch esp_lcd_touch_xpt2046
)
# ESP-IDF 6 split the driver component. Each driver header needs its own dependency.
# ST7789 ships with esp_lcd. The ILI9341 driver comes from the registry.
