# One SPI3 client must not free the bus while another still holds it.
idf_component_register(
    SRCS "src/lxveos_spibus.c" "src/lxveos_spibus_policy.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_driver_spi
)
