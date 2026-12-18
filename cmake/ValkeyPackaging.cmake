# =============================================================================
# cmake/ValkeyPackaging.cmake - Binary Copies/Symlinks, Install & CPack Rules
#
# Creates valkey-check-rdb, valkey-check-aof, valkey-sentinel, and redis-*
# aliases, registers install(...) targets, and configures WiX, NSIS, and ZIP
# packaging via CPack without touching ${VALKEY_SOURCE_DIR}.
# =============================================================================

set(VALKEY_EXE_PERMISSIONS
    OWNER_EXECUTE OWNER_WRITE OWNER_READ
    GROUP_EXECUTE GROUP_READ
    WORLD_EXECUTE WORLD_READ
)

# valkey_add_binary_alias: Register a post-build copy (Windows) or symlink (Unix)
# and corresponding install rule for a companion Valkey/Redis executable alias.
#
# Args:
#   SOURCE_TARGET: Primary executable target (e.g. valkey-server, valkey-cli).
#   ALIAS_NAME:    Companion executable stem name without .exe suffix.
function(valkey_add_binary_alias SOURCE_TARGET ALIAS_NAME)
    if(WIN32)
        add_custom_command(
            TARGET ${SOURCE_TARGET} POST_BUILD
            COMMAND "${CMAKE_COMMAND}" -E copy_if_different
                    "$<TARGET_FILE:${SOURCE_TARGET}>"
                    "$<TARGET_FILE_DIR:${SOURCE_TARGET}>/${ALIAS_NAME}.exe"
            VERBATIM
        )
        install(
            PROGRAMS "$<TARGET_FILE_DIR:${SOURCE_TARGET}>/${ALIAS_NAME}.exe"
            DESTINATION "${CMAKE_INSTALL_BINDIR}"
            COMPONENT "valkey"
        )
    else()
        add_custom_command(
            TARGET ${SOURCE_TARGET} POST_BUILD
            COMMAND "${CMAKE_COMMAND}" -E create_symlink
                    "$<TARGET_FILE_NAME:${SOURCE_TARGET}>"
                    "$<TARGET_FILE_DIR:${SOURCE_TARGET}>/${ALIAS_NAME}"
            VERBATIM
        )
        install(
            PROGRAMS "$<TARGET_FILE_DIR:${SOURCE_TARGET}>/${ALIAS_NAME}"
            DESTINATION "${CMAKE_INSTALL_BINDIR}"
            COMPONENT "valkey"
        )
    endif()
endfunction()

foreach(_BIN_TARGET valkey-server valkey-cli valkey-benchmark)
    if(TARGET ${_BIN_TARGET})
        install(
            TARGETS ${_BIN_TARGET}
            RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}"
            PERMISSIONS ${VALKEY_EXE_PERMISSIONS}
            COMPONENT "valkey"
        )
    endif()
endforeach()

if(TARGET valkeylua AND BUILD_LUA STREQUAL "module")
    install(
        TARGETS valkeylua
        LIBRARY DESTINATION "${CMAKE_INSTALL_LIBDIR}"
        RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}"
        COMPONENT "valkey"
    )
endif()

valkey_add_binary_alias(valkey-server valkey-sentinel)
valkey_add_binary_alias(valkey-server valkey-check-rdb)
valkey_add_binary_alias(valkey-server valkey-check-aof)
valkey_add_binary_alias(valkey-server redis-server)
valkey_add_binary_alias(valkey-cli redis-cli)
valkey_add_binary_alias(valkey-benchmark redis-benchmark)

if(EXISTS "${VALKEY_SOURCE_DIR}/valkey.conf")
    install(FILES "${VALKEY_SOURCE_DIR}/valkey.conf" DESTINATION "${CMAKE_INSTALL_BINDIR}" COMPONENT "valkey")
endif()

if(WIN32)
    foreach(_SVC_CANDIDATE
        "${PROJECT_BINARY_DIR}/valkey-service.exe"
        "${PROJECT_SOURCE_DIR}/packaging/valkey-service.exe"
        "${PROJECT_SOURCE_DIR}/valkey-service.exe"
    )
        if(EXISTS "${_SVC_CANDIDATE}")
            install(PROGRAMS "${_SVC_CANDIDATE}" DESTINATION "${CMAKE_INSTALL_BINDIR}" COMPONENT "valkey")
            break()
        endif()
    endforeach()

    if(EXISTS "${PROJECT_SOURCE_DIR}/packaging/valkey-service.xml")
        install(FILES "${PROJECT_SOURCE_DIR}/packaging/valkey-service.xml" DESTINATION "${CMAKE_INSTALL_BINDIR}" COMPONENT "valkey")
    endif()
endif()

set(CPACK_PACKAGE_NAME "Valkey")
set(CPACK_PACKAGE_VENDOR "Valkey")
set(CPACK_PACKAGE_CONTACT "maintainers@lists.valkey.io")
set(CPACK_PACKAGE_DESCRIPTION_SUMMARY "Valkey is an open source (BSD) high-performance key/value datastore")
set(CPACK_PACKAGE_VERSION_MAJOR "${VALKEY_VERSION_MAJOR}")
set(CPACK_PACKAGE_VERSION_MINOR "${VALKEY_VERSION_MINOR}")
set(CPACK_PACKAGE_VERSION_PATCH "${VALKEY_VERSION_PATCH}")
set(CPACK_PACKAGE_VERSION "${VALKEY_VERSION_STRING}")

if(EXISTS "${VALKEY_SOURCE_DIR}/COPYING")
    configure_file("${VALKEY_SOURCE_DIR}/COPYING" "${VALKEY_GENERATED_DIR}/COPYING.txt" COPYONLY)
    set(CPACK_RESOURCE_FILE_LICENSE "${VALKEY_GENERATED_DIR}/COPYING.txt")
endif()
if(EXISTS "${PROJECT_SOURCE_DIR}/README.md")
    set(CPACK_RESOURCE_FILE_README "${PROJECT_SOURCE_DIR}/README.md")
endif()

if(WIN32)
    if(CPACK_PACKAGE_VERSION_MAJOR STREQUAL "255"
       AND CPACK_PACKAGE_VERSION_MINOR STREQUAL "255"
       AND CPACK_PACKAGE_VERSION_PATCH STREQUAL "255")
        set(CPACK_PACKAGE_VERSION_MAJOR "0")
        set(CPACK_PACKAGE_VERSION_MINOR "0")
        set(CPACK_PACKAGE_VERSION_PATCH "0")
        set(CPACK_PACKAGE_VERSION "0.0.0")
    endif()
    set(CPACK_GENERATOR "WIX;ZIP;NSIS")
    if(EXISTS "${PROJECT_SOURCE_DIR}/packaging/wix_patch.xml")
        set(CPACK_WIX_PATCH_FILE "${PROJECT_SOURCE_DIR}/packaging/wix_patch.xml")
    endif()
    set(CPACK_WIX_UPGRADE_GUID "68097E99-AC62-42B7-B0E3-02FE50FBB6CB")
    set(CPACK_NSIS_EXTRA_INSTALL_COMMANDS "ExecWait '\\\"$INSTDIR\\\\bin\\\\valkey-service.exe\\\" install'\nExecWait '\\\"$INSTDIR\\\\bin\\\\valkey-service.exe\\\" start'")
    set(CPACK_NSIS_EXTRA_UNINSTALL_COMMANDS "ExecWait '\\\"$INSTDIR\\\\bin\\\\valkey-service.exe\\\" stop'\nExecWait '\\\"$INSTDIR\\\\bin\\\\valkey-service.exe\\\" uninstall'")
else()
    set(CPACK_GENERATOR "TGZ;ZIP")
endif()

include(CPack)
