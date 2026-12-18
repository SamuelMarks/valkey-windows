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
        if("${_LINE}" MATCHES "^#define VALKEY_VERSION \"([0-9]+)\\.([0-9]+)\\.([0-9]+)")
            set(VALKEY_VERSION_MAJOR "${CMAKE_MATCH_1}")
            set(VALKEY_VERSION_MINOR "${CMAKE_MATCH_2}")
            set(VALKEY_VERSION_PATCH "${CMAKE_MATCH_3}")
        endif()
    endforeach()
endif()
set(VALKEY_VERSION_STRING "${VALKEY_VERSION_MAJOR}.${VALKEY_VERSION_MINOR}.${VALKEY_VERSION_PATCH}")
message(STATUS "Detected upstream Valkey version: ${VALKEY_VERSION_STRING}")

# valkey_load_upstream_sources: Include upstream SourceFiles.cmake directly in an
# isolated function scope with CMAKE_SOURCE_DIR bound to VALKEY_SOURCE_DIR so no
# text substitution or intermediate generated CMake list file is required.
function(valkey_load_upstream_sources)
    if(NOT EXISTS "${VALKEY_SOURCE_DIR}/cmake/Modules/SourceFiles.cmake")
        message(FATAL_ERROR "Missing ${VALKEY_SOURCE_DIR}/cmake/Modules/SourceFiles.cmake")
    endif()
    set(CMAKE_SOURCE_DIR "${VALKEY_SOURCE_DIR}")
    include("${VALKEY_SOURCE_DIR}/cmake/Modules/SourceFiles.cmake")
    foreach(_SRC_LIST_VAR
        VALKEY_SERVER_SRCS
        VALKEY_CLI_SRCS
        VALKEY_BENCHMARK_SRCS
        VALKEY_RDMA_MODULE_SRCS
        VALKEY_TLS_MODULE_SRCS
    )
        if(DEFINED ${_SRC_LIST_VAR})
            set(${_SRC_LIST_VAR} "${${_SRC_LIST_VAR}}" PARENT_SCOPE)
        endif()
    endforeach()
endfunction()

valkey_load_upstream_sources()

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

# valkey_map_transformed_sources: Map pristine upstream Valkey C source paths to
# their corresponding out-of-tree transformed paths under ${VALKEY_TRANSFORM_DIR}.
#
# Args:
#   IN_SRCS: Semicolon-separated list of pristine source paths under ${VALKEY_SOURCE_DIR}.
#   OUT_VAR: Parent-scope variable name receiving the mapped out-of-tree paths.
function(valkey_map_transformed_sources IN_SRCS OUT_VAR)
    if(NOT WIN32 AND NOT MSVC)
        set(${OUT_VAR} "${IN_SRCS}" PARENT_SCOPE)
        return()
    endif()
    set(_MAPPED "")
    foreach(_SRC IN LISTS IN_SRCS)
        get_filename_component(_SRC_ABS "${_SRC}" ABSOLUTE)
        file(RELATIVE_PATH _REL "${VALKEY_SOURCE_DIR}" "${_SRC_ABS}")
        list(APPEND _MAPPED "${VALKEY_TRANSFORM_DIR}/${_REL}")
    endforeach()
    set(${OUT_VAR} "${_MAPPED}" PARENT_SCOPE)
endfunction()
