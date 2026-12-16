# Keep the set operations independent of ESP-IDF for host tests.
idf_component_register(
    SRCS "src/lxveos_baseline.c"
    INCLUDE_DIRS "include"
)
