idf_component_register(
    SRCS "src/lxveos_gui.c" "src/lxveos_gui_menu.c"
    INCLUDE_DIRS "include"
    PRIV_REQUIRES lxveos_board lxveos_caps lxveos_arm esp_lcd esp_lcd_touch lvgl esp_lvgl_port
)
# The launcher stays inactive on boards without a panel.
