# =============================================================================
# cmake/ValkeySources.cmake - Out-of-Tree Upstream Valkey Source Discovery
#
# Resolves VALKEY_SOURCE_DIR without writing to or mutating the upstream
# checkout, parses src/version.h, and loads upstream C source lists mapped
# cleanly against VALKEY_SOURCE_DIR.
# =============================================================================

include(FetchContent)

if(DEFINED VALKEY_SOURCE_DIR AND NOT "${VALKEY_SOURCE_DIR}" STREQUAL ""
   AND EXISTS "${VALKEY_SOURCE_DIR}/src/server.c")
    get_filename_component(_VALKEY_RESOLVED_DIR "${VALKEY_SOURCE_DIR}" ABSOLUTE)
elseif(EXISTS "${PROJECT_SOURCE_DIR}/valkey/src/server.c")
    get_filename_component(_VALKEY_RESOLVED_DIR "${PROJECT_SOURCE_DIR}/valkey" ABSOLUTE)
elseif(EXISTS "${PROJECT_SOURCE_DIR}/../valkey/src/server.c")
    get_filename_component(_VALKEY_RESOLVED_DIR "${PROJECT_SOURCE_DIR}/../valkey" ABSOLUTE)
else()
    FetchContent_Declare(
        valkey_upstream
        GIT_REPOSITORY https://github.com/valkey-io/valkey.git
        GIT_TAG        9.1.3
        SOURCE_SUBDIR  __oot_unused_subdir__
    )
    FetchContent_MakeAvailable(valkey_upstream)
    get_filename_component(_VALKEY_RESOLVED_DIR "${valkey_upstream_SOURCE_DIR}" ABSOLUTE)
endif()

set(VALKEY_SOURCE_DIR "${_VALKEY_RESOLVED_DIR}" CACHE PATH "Path to pristine upstream Valkey source tree" FORCE)
message(STATUS "Resolved pristine VALKEY_SOURCE_DIR: ${VALKEY_SOURCE_DIR}")

set(BUILD_LUA "static" CACHE STRING "Build Valkey Lua scripting engine: static (default), module, no")
option(DEBUG_FORCE_DEFRAG "Force Active Defrag run on valkey-server" OFF)

set(VALKEY_GENERATED_DIR "${PROJECT_BINARY_DIR}/generated")
set(VALKEY_TRANSFORM_DIR "${PROJECT_BINARY_DIR}/valkey_gen")
file(MAKE_DIRECTORY "${VALKEY_GENERATED_DIR}")
file(MAKE_DIRECTORY "${VALKEY_TRANSFORM_DIR}")

# Parse semantic version from ${VALKEY_SOURCE_DIR}/src/version.h
set(VALKEY_VERSION_MAJOR "9")
set(VALKEY_VERSION_MINOR "1")
set(VALKEY_VERSION_PATCH "3")
if(EXISTS "${VALKEY_SOURCE_DIR}/src/version.h")
    file(STRINGS "${VALKEY_SOURCE_DIR}/src/version.h" _VALKEY_VER_LINES REGEX "^#define VALKEY_VERSION ")
    foreach(_LINE IN LISTS _VALKEY_VER_LINES)
        string(REGEX REPLACE "^#define VALKEY_VERSION \"([^\"]+)\".*$" "\\1" _RAW_VER "${_LINE}")
        string(REPLACE "." ";" _VER_PARTS "${_RAW_VER}")
        list(LENGTH _VER_PARTS _VER_LEN)
        if(_VER_LEN GREATER_EQUAL 3)
            list(GET _VER_PARTS 0 VALKEY_VERSION_MAJOR)
            list(GET _VER_PARTS 1 VALKEY_VERSION_MINOR)
            list(GET _VER_PARTS 2 VALKEY_VERSION_PATCH)
        endif()
    endforeach()
endif()
set(VALKEY_VERSION_STRING "${VALKEY_VERSION_MAJOR}.${VALKEY_VERSION_MINOR}.${VALKEY_VERSION_PATCH}")
message(STATUS "Detected upstream Valkey version: ${VALKEY_VERSION_STRING}")

# Load upstream SourceFiles.cmake out-of-tree into ${VALKEY_GENERATED_DIR}
if(EXISTS "${VALKEY_SOURCE_DIR}/cmake/Modules/SourceFiles.cmake")
    file(READ "${VALKEY_SOURCE_DIR}/cmake/Modules/SourceFiles.cmake" _UPSTREAM_SRCS_CMAKE)
    string(REPLACE "\${CMAKE_SOURCE_DIR}" "\${VALKEY_SOURCE_DIR}" _UPSTREAM_SRCS_CMAKE "${_UPSTREAM_SRCS_CMAKE}")
    file(WRITE "${VALKEY_GENERATED_DIR}/ValkeyUpstreamSources.cmake" "${_UPSTREAM_SRCS_CMAKE}")
    include("${VALKEY_GENERATED_DIR}/ValkeyUpstreamSources.cmake")
else()
    message(FATAL_ERROR "Missing ${VALKEY_SOURCE_DIR}/cmake/Modules/SourceFiles.cmake")
endif()

set(VALKEY_LUA_ENGINE_SRCS
    "${VALKEY_SOURCE_DIR}/src/modules/lua/engine_lua.c"
    "${VALKEY_SOURCE_DIR}/src/modules/lua/script_lua.c"
    "${VALKEY_SOURCE_DIR}/src/modules/lua/function_lua.c"
    "${VALKEY_SOURCE_DIR}/src/modules/lua/debug_lua.c"
    "${VALKEY_SOURCE_DIR}/src/modules/lua/list.c"
)
if(BUILD_LUA STREQUAL "module")
    list(APPEND VALKEY_LUA_ENGINE_SRCS
        "${VALKEY_SOURCE_DIR}/src/sha1.c"
        "${VALKEY_SOURCE_DIR}/src/rand.c"
    )
endif()

function(valkey_map_transformed_sources IN_SRCS OUT_VAR)
    set(_MAPPED "")
    foreach(_SRC IN LISTS IN_SRCS)
        get_filename_component(_SRC_ABS "${_SRC}" ABSOLUTE)
        file(RELATIVE_PATH _REL "${VALKEY_SOURCE_DIR}" "${_SRC_ABS}")
        list(APPEND _MAPPED "${VALKEY_TRANSFORM_DIR}/${_REL}")
    endforeach()
    set(${OUT_VAR} "${_MAPPED}" PARENT_SCOPE)
endfunction()
