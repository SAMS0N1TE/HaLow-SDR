cmake_minimum_required(VERSION 3.16)
set(EXTRA_COMPONENT_DIRS "$ENV{ESP_HALOW_DIR}/halow")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(halow_listen)
