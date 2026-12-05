# =============================================================================
# tests/CMakeLists.txt - Valkey Windows Native Regression Test Targets
#
# Builds the Win32 socket/process integration harness (ReplicateIssue1) and
# registers CLI argument validation and --maxclients 10000 functional tests.
#
# Parameters / Cache Variables:
#   VALKEY_SERVER_EXE (FILEPATH): Path to compiled valkey-server.exe binary.
#   VALKEY_CLI_EXE    (FILEPATH): Path to compiled valkey-cli.exe binary.
# =============================================================================

set(_VALKEY_DEFAULT_BIN_DIR "${PROJECT_SOURCE_DIR}/valkey/build_msvc2026/bin/Release")
if(NOT EXISTS "${_VALKEY_DEFAULT_BIN_DIR}/valkey-server.exe"
   AND EXISTS "${PROJECT_SOURCE_DIR}/valkey/build_msvc2026/bin/valkey-server.exe")
    set(_VALKEY_DEFAULT_BIN_DIR "${PROJECT_SOURCE_DIR}/valkey/build_msvc2026/bin")
endif()

set(VALKEY_SERVER_EXE
    "${_VALKEY_DEFAULT_BIN_DIR}/valkey-server.exe"
    CACHE FILEPATH "Path to built valkey-server.exe"
)
set(VALKEY_CLI_EXE
    "${_VALKEY_DEFAULT_BIN_DIR}/valkey-cli.exe"
    CACHE FILEPATH "Path to built valkey-cli.exe"
)

if(WIN32)
    add_executable(ReplicateIssue1 test_issue_1.c)
    target_compile_features(ReplicateIssue1 PRIVATE c_std_11)
    target_compile_definitions(ReplicateIssue1 PRIVATE _CRT_SECURE_NO_WARNINGS)
    if(MSVC)
        target_compile_options(ReplicateIssue1 PRIVATE /W4 /WX)
    else()
        target_compile_options(ReplicateIssue1 PRIVATE -Wall -Wextra -Werror)
    endif()
    target_link_libraries(ReplicateIssue1 PRIVATE ws2_32)

    add_test(NAME ReplicateIssue1Cli COMMAND ReplicateIssue1)
    set_tests_properties(ReplicateIssue1Cli PROPERTIES
        PASS_REGULAR_EXPRESSION "Usage: test_issue_1 <server_exe> <cli_exe>"
        TIMEOUT 10
    )

    if(EXISTS "${VALKEY_SERVER_EXE}" AND EXISTS "${VALKEY_CLI_EXE}")
        set(_TEST_SERVER_ARG "${VALKEY_SERVER_EXE}")
        set(_TEST_CLI_ARG "${VALKEY_CLI_EXE}")
        if(CMAKE_CROSSCOMPILING_EMULATOR MATCHES "wine")
            if(_TEST_SERVER_ARG MATCHES "^/")
                string(REPLACE "/" [[\]] _WIN_SRV "${_TEST_SERVER_ARG}")
                set(_TEST_SERVER_ARG "Z:${_WIN_SRV}")
            endif()
            if(_TEST_CLI_ARG MATCHES "^/")
                string(REPLACE "/" [[\]] _WIN_CLI "${_TEST_CLI_ARG}")
                set(_TEST_CLI_ARG "Z:${_WIN_CLI}")
            endif()
        endif()

        add_test(
            NAME ReplicateIssue1
            COMMAND ReplicateIssue1 "${_TEST_SERVER_ARG}" "${_TEST_CLI_ARG}"
        )
        set_tests_properties(ReplicateIssue1 PROPERTIES
            PASS_REGULAR_EXPRESSION [[Failed to replicate some bugs\.]]
            FAIL_REGULAR_EXPRESSION "Failed to start server process|Server crashed on startup|All bugs successfully replicated"
            TIMEOUT 30
        )
    else()
        message(STATUS "Valkey executables not found at ${VALKEY_SERVER_EXE}; skipping ReplicateIssue1 test registration")
    endif()
endif()
