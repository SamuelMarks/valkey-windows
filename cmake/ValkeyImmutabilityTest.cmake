# =============================================================================
# cmake/ValkeyImmutabilityTest.cmake - Pristine Upstream Git Tree Verification
#
# Asserts that git -C "${VALKEY_SOURCE_DIR}" status --porcelain produces zero
# output after CMake configure, out-of-tree cdd-c-transform compilation, and
# all functional Valkey server CTest runs.
# =============================================================================

if(NOT DEFINED VALKEY_SOURCE_DIR OR "${VALKEY_SOURCE_DIR}" STREQUAL "")
    message(FATAL_ERROR "VALKEY_SOURCE_DIR must be provided via -DVALKEY_SOURCE_DIR=...")
endif()

find_package(Git REQUIRED)

execute_process(
    COMMAND "${GIT_EXECUTABLE}" -C "${VALKEY_SOURCE_DIR}" status --porcelain
    RESULT_VARIABLE _GIT_RC
    OUTPUT_VARIABLE _GIT_STATUS
    ERROR_VARIABLE _GIT_ERR
)

if(NOT _GIT_RC EQUAL 0)
    message(FATAL_ERROR "git status failed (${_GIT_RC}) in ${VALKEY_SOURCE_DIR}: ${_GIT_ERR}")
endif()

string(STRIP "${_GIT_STATUS}" _GIT_STATUS_TRIMMED)
if(NOT "${_GIT_STATUS_TRIMMED}" STREQUAL "")
    message(FATAL_ERROR
        "Upstream VALKEY_SOURCE_DIR (${VALKEY_SOURCE_DIR}) was dirtied!\n"
        "git status --porcelain:\n${_GIT_STATUS_TRIMMED}"
    )
endif()

message(STATUS "Verified pristine upstream checkout: ${VALKEY_SOURCE_DIR} (git status --porcelain empty)")
