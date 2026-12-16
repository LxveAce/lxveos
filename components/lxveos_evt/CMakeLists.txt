# Host tests build the event formatter against libc alone.
idf_component_register(
    SRCS "src/lxveos_evt.c"
    INCLUDE_DIRS "include"
)
