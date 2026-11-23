set(VALKEY_SERVER_EXE
    "${PROJECT_SOURCE_DIR}/valkey/build_msvc2026/bin/Release/valkey-server.exe"
    CACHE FILEPATH "Path to built valkey-server.exe"
)
set(VALKEY_CLI_EXE
    "${PROJECT_SOURCE_DIR}/valkey/build_msvc2026/bin/Release/valkey-cli.exe"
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
        add_test(
            NAME ReplicateIssue1
            COMMAND ReplicateIssue1 "${VALKEY_SERVER_EXE}" "${VALKEY_CLI_EXE}"
        )
        set_tests_properties(ReplicateIssue1 PROPERTIES TIMEOUT 30)
    else()
        message(STATUS "Valkey executables not found at ${VALKEY_SERVER_EXE}; skipping ReplicateIssue1 test registration")
    endif()
endif()
