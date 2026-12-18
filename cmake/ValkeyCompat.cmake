# =============================================================================
# cmake/ValkeyCompat.cmake - Out-of-Tree auto-win-msvc & Release Metadata
#
# Resolves canonical auto-win-msvc at the latest unpinned master branch
# (preferring sibling ../auto-win-msvc when present), loads
# AutoWinMsvcTransform.cmake, generates build-metadata release.h under
# ${VALKEY_GENERATED_DIR}, and exposes valkey_platform_compat backed directly
# by auto-win-msvc (/FIauto-win-msvc-configure.h) with zero local .h/.c shims.
# =============================================================================

include(FetchContent)

set(AUTO_WIN_MSVC_BUILD_TESTING OFF CACHE BOOL "Disable auto-win-msvc tests" FORCE)
set(AUTO_WIN_MSVC_CRT "Static" CACHE STRING "Use static CRT to match Valkey" FORCE)

if(NOT DEFINED FETCHCONTENT_SOURCE_DIR_AUTO_WIN_MSVC OR "${FETCHCONTENT_SOURCE_DIR_AUTO_WIN_MSVC}" STREQUAL "")
    get_filename_component(_AWM_SIBLING_DIR "${PROJECT_SOURCE_DIR}/../auto-win-msvc" ABSOLUTE)
    if(EXISTS "${_AWM_SIBLING_DIR}/CMakeLists.txt")
        set(FETCHCONTENT_SOURCE_DIR_AUTO_WIN_MSVC "${_AWM_SIBLING_DIR}" CACHE PATH "Local sibling auto-win-msvc source directory" FORCE)
    endif()
endif()

FetchContent_Declare(
    auto_win_msvc
    GIT_REPOSITORY https://github.com/SamuelMarks/auto-win-msvc.git
    GIT_TAG        master
    EXCLUDE_FROM_ALL
)
FetchContent_MakeAvailable(auto_win_msvc)

include("${auto_win_msvc_SOURCE_DIR}/cmake/AutoWinMsvcTransform.cmake")

# Keep Valkey binaries in ${PROJECT_BINARY_DIR}/bin and archives in ${PROJECT_BINARY_DIR}/lib
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${PROJECT_BINARY_DIR}/bin")
set(CMAKE_LIBRARY_OUTPUT_DIRECTORY "${PROJECT_BINARY_DIR}/lib")
set(CMAKE_ARCHIVE_OUTPUT_DIRECTORY "${PROJECT_BINARY_DIR}/lib")

# Generate out-of-tree release.h exclusively inside ${VALKEY_GENERATED_DIR}
set(_VALKEY_GIT_SHA1 "00000000")
find_package(Git QUIET)
if(GIT_FOUND AND EXISTS "${VALKEY_SOURCE_DIR}/.git")
    execute_process(
        COMMAND "${GIT_EXECUTABLE}" -C "${VALKEY_SOURCE_DIR}" rev-parse --short=8 HEAD
        RESULT_VARIABLE _GIT_SHA_RC
        OUTPUT_VARIABLE _GIT_SHA_OUT
        OUTPUT_STRIP_TRAILING_WHITESPACE
        ERROR_QUIET
    )
    if(_GIT_SHA_RC EQUAL 0 AND NOT "${_GIT_SHA_OUT}" STREQUAL "")
        set(_VALKEY_GIT_SHA1 "${_GIT_SHA_OUT}")
    endif()
endif()

file(WRITE "${VALKEY_GENERATED_DIR}/release.h"
"#ifndef VALKEY_GENERATED_RELEASE_H
#define VALKEY_GENERATED_RELEASE_H
#define REDIS_GIT_SHA1 \"${_VALKEY_GIT_SHA1}\"
#define REDIS_GIT_DIRTY \"0\"
#define REDIS_BUILD_ID \"0\"
#include \"version.h\"
#define REDIS_BUILD_ID_RAW SERVER_NAME VALKEY_VERSION REDIS_BUILD_ID REDIS_GIT_DIRTY REDIS_GIT_SHA1
#endif
")

add_custom_target(release_header)

# Out-of-tree fallback if an upstream branch lacks pre-generated commands.def or fmtargs.h
find_program(VALKEY_PYTHON_EXE NAMES python3 python)
if(NOT EXISTS "${VALKEY_SOURCE_DIR}/src/commands.def" AND VALKEY_PYTHON_EXE
   AND EXISTS "${VALKEY_SOURCE_DIR}/utils/generate-command-code.py")
    execute_process(
        COMMAND "${VALKEY_PYTHON_EXE}" "${VALKEY_SOURCE_DIR}/utils/generate-command-code.py"
        WORKING_DIRECTORY "${VALKEY_GENERATED_DIR}"
        RESULT_VARIABLE _GEN_CMD_RC
    )
endif()

add_library(valkey_platform_compat INTERFACE)

if(MSVC)
    add_library(valkey_msvc_compat INTERFACE)
    target_link_libraries(valkey_msvc_compat INTERFACE auto-win-msvc)
    target_include_directories(valkey_msvc_compat BEFORE INTERFACE
        "${VALKEY_GENERATED_DIR}"
        "${VALKEY_TRANSFORM_DIR}/src"
    )
    target_compile_definitions(valkey_msvc_compat INTERFACE
        _FILE_OFFSET_BITS=64
        _ENABLE_ATOMIC_ALIGNMENT_FIX
        HAVE_PIPE2=1
        HAVE_EPOLL=1
        HAVE_EPOLL_CREATE=1
        HAVE_EPOLL_WAIT=1
        _CRT_SECURE_NO_WARNINGS
        _CRT_NONSTDC_NO_DEPRECATE
        _CRT_NONSTDC_NO_WARNINGS
        _WINSOCK_DEPRECATED_NO_WARNINGS
        WIN32_LEAN_AND_MEAN
        NOMINMAX
    )
    target_compile_options(valkey_msvc_compat INTERFACE
        /std:c11
        /experimental:c11atomics
        /FIauto-win-msvc-configure.h
        /wd4273
        /wd4005
        /wd4067
        /wd5106
    )
    if(NOT CMAKE_HOST_SYSTEM_NAME STREQUAL "Windows")
        target_link_options(valkey_msvc_compat INTERFACE /MANIFEST:NO /INCREMENTAL:NO)
    endif()
    target_link_libraries(valkey_platform_compat INTERFACE valkey_msvc_compat)
else()
    target_include_directories(valkey_platform_compat BEFORE INTERFACE
        "${VALKEY_GENERATED_DIR}"
        "${VALKEY_TRANSFORM_DIR}/src"
        "${auto_win_msvc_SOURCE_DIR}/include"
    )
    if(APPLE)
        target_link_options(valkey_platform_compat INTERFACE "-Wl,-export_dynamic")
        target_link_libraries(valkey_platform_compat INTERFACE dl m pthread)
    elseif(UNIX)
        target_link_options(valkey_platform_compat INTERFACE "-rdynamic")
        target_link_libraries(valkey_platform_compat INTERFACE pthread dl m)
    endif()
endif()
