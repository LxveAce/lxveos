# Host tests use the parser without a GPS receiver or ESP-IDF.
idf_component_register(
    SRCS "src/lxveos_nmea.c"
    INCLUDE_DIRS "include"
)
