# LxveOS (ESP-IDF v6.0.x, MIT).
# The shared defaults load before the chip family and generated board overrides.
cmake_minimum_required(VERSION 3.16)

set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/components")

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(lxveos)
