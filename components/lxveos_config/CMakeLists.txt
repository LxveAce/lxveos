# ESP-IDF resolves component requirements in a separate cmake -P process.
# It inherits LXVEOS_BOARD from the environment but can't see a -D value
# in the main configure cache. Both passes need the same board_info.h.
if(NOT DEFINED ENV{LXVEOS_BOARD})
    message(FATAL_ERROR "LXVEOS_BOARD env var is not set — build with `LXVEOS_BOARD=<board> idf.py ...` (see README).")
endif()
idf_component_register(
    INCLUDE_DIRS "${CMAKE_SOURCE_DIR}/boards/$ENV{LXVEOS_BOARD}"
)
