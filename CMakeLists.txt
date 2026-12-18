# =============================================================================
# CMakeLists.txt - Out-of-Tree Valkey Windows Native Build, Packaging & CTest
#
# Builds upstream Valkey out-of-tree via auto-win-msvc and cdd-c-transform
# without applying .patch files or modifying ${VALKEY_SOURCE_DIR}.
#
# Parameters / Cache Variables:
#   VALKEY_SOURCE_DIR (PATH): Path to pristine upstream Valkey checkout.
#   BUILD_TESTING     (BOOL): Build and register CTest suite (default: ON).
#   BUILD_LUA         (STR):  Lua engine linkage: static (default), module, no.
# =============================================================================

cmake_minimum_required(VERSION 3.24)
if(POLICY CMP0091)
    cmake_policy(SET CMP0091 NEW)
    set(CMAKE_POLICY_DEFAULT_CMP0091 NEW)
endif()
if(POLICY CMP0135)
    cmake_policy(SET CMP0135 NEW)
endif()
if(POLICY CMP0141)
    cmake_policy(SET CMP0141 NEW)
    set(CMAKE_POLICY_DEFAULT_CMP0141 NEW)
endif()

if(CMAKE_SYSTEM_NAME STREQUAL "Windows" AND CMAKE_HOST_SYSTEM_NAME STREQUAL "Darwin")
    set(CMAKE_OSX_ARCHITECTURES "")
    set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
endif()

project(valkey_windows LANGUAGES C)

if(MSVC AND (NOT DEFINED CMAKE_MSVC_RUNTIME_LIBRARY OR "${CMAKE_MSVC_RUNTIME_LIBRARY}" STREQUAL ""))
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()

include(GNUInstallDirs)
include(CTest)

list(APPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/cmake")

include(ValkeySources)
include(ValkeyCompat)
include(ValkeyDeps)

# Transform all upstream Valkey C translation units and local headers once
set(_VALKEY_ALL_C_SRCS
    ${VALKEY_SERVER_SRCS}
    ${VALKEY_CLI_SRCS}
    ${VALKEY_BENCHMARK_SRCS}
)
if(NOT BUILD_LUA STREQUAL "no")
    list(APPEND _VALKEY_ALL_C_SRCS ${VALKEY_LUA_ENGINE_SRCS})
endif()
list(REMOVE_DUPLICATES _VALKEY_ALL_C_SRCS)

if(WIN32 OR MSVC)
    auto_win_msvc_transform_sources(
        SOURCES ${_VALKEY_ALL_C_SRCS}
        SOURCE_ROOT "${VALKEY_SOURCE_DIR}"
        INCLUDE_DIRS
            "${VALKEY_SOURCE_DIR}/src"
            "${VALKEY_SOURCE_DIR}/src/modules/lua"
            "${VALKEY_SOURCE_DIR}/src/trace"
        TRANSFORM_HEADERS
        OUTPUT_DIR "${VALKEY_TRANSFORM_DIR}"
        OUTPUT_VAR _VALKEY_ALL_GEN_SRCS
    )
endif()

# Ensure out-of-tree generated release.h wins over any ignored src/release.h
file(MAKE_DIRECTORY "${VALKEY_TRANSFORM_DIR}/src")
configure_file(
    "${VALKEY_GENERATED_DIR}/release.h"
    "${VALKEY_TRANSFORM_DIR}/src/release.h"
    COPYONLY
)

valkey_map_transformed_sources("${VALKEY_SERVER_SRCS}" VALKEY_SERVER_GEN_SRCS)
valkey_map_transformed_sources("${VALKEY_CLI_SRCS}" VALKEY_CLI_GEN_SRCS)
valkey_map_transformed_sources("${VALKEY_BENCHMARK_SRCS}" VALKEY_BENCHMARK_GEN_SRCS)

# valkey_configure_common_target: Apply shared C11 standard, out-of-tree include
# paths, auto-win-msvc platform linkage, and 8 MB MSVC stack options to a target.
#
# Args:
#   TARGET_NAME: Name of the CMake executable or library target to configure.
function(valkey_configure_common_target TARGET_NAME)
    target_compile_features(${TARGET_NAME} PRIVATE c_std_11)
    target_include_directories(${TARGET_NAME} PRIVATE
        "${VALKEY_GENERATED_DIR}"
        "${VALKEY_TRANSFORM_DIR}/src"
        "${VALKEY_TRANSFORM_DIR}/src/modules/lua"
        "${VALKEY_TRANSFORM_DIR}/src/trace"
        "${VALKEY_SOURCE_DIR}/src"
        "${VALKEY_SOURCE_DIR}/src/modules/lua"
        "${VALKEY_SOURCE_DIR}/src/trace"
    )
    target_link_libraries(${TARGET_NAME} PRIVATE valkey_platform_compat)
    if(MSVC)
        target_compile_options(${TARGET_NAME} PRIVATE /W3)
        target_link_options(${TARGET_NAME} PRIVATE /STACK:8388608 /OPT:NOICF)
    else()
        target_compile_options(${TARGET_NAME} PRIVATE -Wall -Wundef)
    endif()
    add_dependencies(${TARGET_NAME} release_header)
endfunction()

# Lua scripting engine module (valkeylua)
if(NOT BUILD_LUA STREQUAL "no")
    valkey_map_transformed_sources("${VALKEY_LUA_ENGINE_SRCS}" VALKEY_LUA_ENGINE_GEN_SRCS)
    if(BUILD_LUA STREQUAL "static")
        add_library(valkeylua STATIC ${VALKEY_LUA_ENGINE_GEN_SRCS})
        target_link_libraries(valkeylua PUBLIC lualib fpconv)
        target_include_directories(valkeylua PUBLIC
            "${VALKEY_GENERATED_DIR}"
            "${VALKEY_TRANSFORM_DIR}/src/modules/lua"
            "${VALKEY_TRANSFORM_DIR}/src"
            "${VALKEY_SOURCE_DIR}/src/modules/lua"
            "${VALKEY_SOURCE_DIR}/src"
        )
        target_compile_definitions(valkeylua PUBLIC STATIC_LUA=1)
    else()
        add_library(valkeylua SHARED ${VALKEY_LUA_ENGINE_GEN_SRCS})
        target_link_libraries(valkeylua PRIVATE lualib fpconv)
        target_include_directories(valkeylua PRIVATE
            "${VALKEY_GENERATED_DIR}"
            "${VALKEY_TRANSFORM_DIR}/src/modules/lua"
            "${VALKEY_TRANSFORM_DIR}/src"
            "${VALKEY_SOURCE_DIR}/src/modules/lua"
            "${VALKEY_SOURCE_DIR}/src"
        )
        target_compile_definitions(valkeylua PRIVATE STATIC_LUA=0)
    endif()
    target_compile_definitions(valkeylua PRIVATE _GNU_SOURCE)
    target_link_libraries(valkeylua PRIVATE valkey_platform_compat)
    if(MSVC)
        target_compile_features(valkeylua PRIVATE c_std_11)
        target_compile_options(valkeylua PRIVATE /W3)
    else()
        target_compile_features(valkeylua PRIVATE c_std_99)
        target_compile_options(valkeylua PRIVATE -Wall -fno-common)
    endif()
endif()

# 1. valkey-server
add_executable(valkey-server ${VALKEY_SERVER_GEN_SRCS})
valkey_configure_common_target(valkey-server)
target_link_libraries(valkey-server PRIVATE fpconv hdr_histogram ffc valkey::valkey)
if(TARGET lz4)
    target_link_libraries(valkey-server PRIVATE lz4)
endif()
if(DEBUG_FORCE_DEFRAG)
    target_compile_definitions(valkey-server PRIVATE DEBUG_FORCE_DEFRAG HAVE_DEFRAG)
endif()
if(NOT BUILD_LUA STREQUAL "no")
    target_compile_definitions(valkey-server PRIVATE LUA_ENABLED)
    if(BUILD_LUA STREQUAL "static")
        target_compile_definitions(valkey-server PRIVATE STATIC_LUA=1)
        if(MSVC)
            target_link_libraries(valkey-server PRIVATE valkeylua)
            target_link_options(valkey-server PRIVATE
                "/WHOLEARCHIVE:$<TARGET_LINKER_FILE:valkeylua>"
                /EXPORT:ValkeyModule_OnLoad_lua
                /EXPORT:ValkeyModule_OnUnload_lua
            )
        else()
            target_link_libraries(valkey-server PRIVATE $<LINK_LIBRARY:WHOLE_ARCHIVE,valkeylua>)
        endif()
    else()
        target_compile_definitions(valkey-server PRIVATE STATIC_LUA=0)
        add_dependencies(valkey-server valkeylua)
    endif()
    if(WIN32)
        target_compile_definitions(valkey-server PRIVATE LUA_LIB=valkeylua.dll)
    elseif(UNIX AND NOT APPLE)
        target_compile_definitions(valkey-server PRIVATE LUA_LIB=libvalkeylua.so)
    else()
        target_compile_definitions(valkey-server PRIVATE LUA_LIB=libvalkeylua.dylib)
    endif()
endif()

# 2. valkey-cli
add_executable(valkey-cli ${VALKEY_CLI_GEN_SRCS})
valkey_configure_common_target(valkey-cli)
target_link_libraries(valkey-cli PRIVATE fpconv linenoise ffc valkey::valkey)

# 3. valkey-benchmark
add_executable(valkey-benchmark ${VALKEY_BENCHMARK_GEN_SRCS})
valkey_configure_common_target(valkey-benchmark)
target_link_libraries(valkey-benchmark PRIVATE fpconv hdr_histogram ffc valkey::valkey)

include(ValkeyPackaging)

if(BUILD_TESTING)
    add_subdirectory(tests)
endif()
