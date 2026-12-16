# Kconfig and esp_log are available without explicit component requirements.
idf_component_register(
    SRCS "src/lxveos_caps.c" "src/lxveos_ops.c"
    INCLUDE_DIRS "include"
)
