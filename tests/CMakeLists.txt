# =============================================================================
# tests/CMakeLists.txt - Valkey Out-of-Tree Regression, Functional & Immutability CTests
#
# Builds test_issue_1 (100% Doxygen documented, strict -Wall -Wextra -Werror on
# Host and /W4 /WX on MSVC) and registers:
#   - test_issue_1_cli           : CLI usage validation
#   - test_issue_1               : Issue #1 regression suite on ephemeral port
#   - test_valkey_functional     : PING/SET/GET/ZADD, Lua EVAL, RDB save/reload,
#                                  valkey-check-rdb, valkey-check-aof, benchmark
#   - test_upstream_immutability : Verifies pristine ${VALKEY_SOURCE_DIR} after tests
# =============================================================================

add_executable(test_issue_1 test_issue_1.c)
target_compile_features(test_issue_1 PRIVATE c_std_11)
if(WIN32)
    target_compile_definitions(test_issue_1 PRIVATE _CRT_SECURE_NO_WARNINGS)
    target_link_libraries(test_issue_1 PRIVATE ws2_32)
else()
    target_compile_definitions(test_issue_1 PRIVATE _POSIX_C_SOURCE=200809L)
endif()

if(MSVC)
    target_compile_options(test_issue_1 PRIVATE /W4 /WX)
    if(NOT CMAKE_HOST_SYSTEM_NAME STREQUAL "Windows")
        target_link_options(test_issue_1 PRIVATE /MANIFEST:NO /INCREMENTAL:NO)
    endif()
else()
    target_compile_options(test_issue_1 PRIVATE -Wall -Wextra -Werror -Wpedantic)
endif()

add_test(NAME test_issue_1_cli COMMAND test_issue_1)
set_tests_properties(test_issue_1_cli PROPERTIES
    PASS_REGULAR_EXPRESSION "Usage: test_issue_1 <server_exe> <cli_exe>"
    TIMEOUT 15
)

if(TARGET valkey-server AND TARGET valkey-cli AND TARGET valkey-benchmark)
    set(_EXE_SUFFIX "${CMAKE_EXECUTABLE_SUFFIX}")
    if(CMAKE_CROSSCOMPILING_EMULATOR MATCHES "wine")
        set(_SRV_ARG "Z:$<TARGET_FILE:valkey-server>")
        set(_CLI_ARG "Z:$<TARGET_FILE:valkey-cli>")
        set(_BENCH_ARG "Z:$<TARGET_FILE:valkey-benchmark>")
        set(_CHKRDB_ARG "Z:$<TARGET_FILE_DIR:valkey-server>/valkey-check-rdb${_EXE_SUFFIX}")
        set(_CHKAOF_ARG "Z:$<TARGET_FILE_DIR:valkey-server>/valkey-check-aof${_EXE_SUFFIX}")
    else()
        set(_SRV_ARG "$<TARGET_FILE:valkey-server>")
        set(_CLI_ARG "$<TARGET_FILE:valkey-cli>")
        set(_BENCH_ARG "$<TARGET_FILE:valkey-benchmark>")
        set(_CHKRDB_ARG "$<TARGET_FILE_DIR:valkey-server>/valkey-check-rdb${_EXE_SUFFIX}")
        set(_CHKAOF_ARG "$<TARGET_FILE_DIR:valkey-server>/valkey-check-aof${_EXE_SUFFIX}")
    endif()

    add_test(
        NAME test_issue_1
        COMMAND test_issue_1 "${_SRV_ARG}" "${_CLI_ARG}"
    )
    set_tests_properties(test_issue_1 PROPERTIES
        PASS_REGULAR_EXPRESSION [[Failed to replicate some bugs\.]]
        FAIL_REGULAR_EXPRESSION "Failed to start server process|Server crashed on startup|All bugs successfully replicated"
        TIMEOUT 45
    )

    add_test(
        NAME test_valkey_functional
        COMMAND test_issue_1 --functional
            "${_SRV_ARG}"
            "${_CLI_ARG}"
            "${_BENCH_ARG}"
            "${_CHKRDB_ARG}"
            "${_CHKAOF_ARG}"
    )
    set_tests_properties(test_valkey_functional PROPERTIES
        PASS_REGULAR_EXPRESSION "All Valkey functional E2E tests passed!"
        TIMEOUT 90
    )
endif()

add_test(
    NAME test_upstream_immutability
    COMMAND "${CMAKE_COMMAND}"
        "-DVALKEY_SOURCE_DIR=${VALKEY_SOURCE_DIR}"
        -P "${PROJECT_SOURCE_DIR}/cmake/ValkeyImmutabilityTest.cmake"
)
set_tests_properties(test_upstream_immutability PROPERTIES
    TIMEOUT 60
)
if(TARGET valkey-server AND TARGET valkey-cli AND TARGET valkey-benchmark)
    set_tests_properties(test_upstream_immutability PROPERTIES
        DEPENDS "test_issue_1;test_valkey_functional"
    )
endif()
