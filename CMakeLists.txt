cmake_minimum_required(VERSION 3.24)
if(POLICY CMP0141)
    cmake_policy(SET CMP0141 NEW)
endif()

project(valkey_windows LANGUAGES C)

include(CTest)

if(BUILD_TESTING)
    add_subdirectory(tests)
endif()
