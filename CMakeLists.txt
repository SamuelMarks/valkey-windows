# =============================================================================
# CMakeLists.txt - Valkey Windows Verification & CTest Harness Root
#
# Configures the top-level C11 verification build and registers the Windows
# functional regression test suite under tests/ when BUILD_TESTING is enabled.
#
# Parameters / Cache Variables:
#   BUILD_TESTING (BOOL): Build and register CTest targets (default: ON via CTest).
# =============================================================================

cmake_minimum_required(VERSION 3.24)
if(POLICY CMP0141)
    cmake_policy(SET CMP0141 NEW)
endif()

project(valkey_windows LANGUAGES C)

include(CTest)

if(BUILD_TESTING)
    add_subdirectory(tests)
endif()
