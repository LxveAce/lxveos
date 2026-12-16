# The escaped-text codec runs in host tests without ESP-IDF.
idf_component_register(
    SRCS "src/lxveos_cfg.c"
    INCLUDE_DIRS "include"
)
