# =============================================================================
# cmake/ValkeyCompat.cmake - Out-of-Tree auto-win-msvc & Header Generation
#
# Resolves canonical auto-win-msvc (preferring sibling ../auto-win-msvc when
# present, pinned to certified revision 7c663269c7d511fc4a0f3e33bd6a20d6fde66a55),
# loads AutoWinMsvcTransform.cmake, generates release.h and msvc_compat.h under
# ${PROJECT_BINARY_DIR}/generated, and exposes valkey_platform_compat.
# =============================================================================

include(FetchContent)
include(CheckIncludeFiles)

set(AUTO_WIN_MSVC_BUILD_TESTING OFF CACHE BOOL "Disable auto-win-msvc tests" FORCE)
set(AUTO_WIN_MSVC_CRT "Shared" CACHE STRING "Use shared CRT to match Valkey" FORCE)

if(NOT DEFINED FETCHCONTENT_SOURCE_DIR_AUTO_WIN_MSVC OR "${FETCHCONTENT_SOURCE_DIR_AUTO_WIN_MSVC}" STREQUAL "")
    get_filename_component(_AWM_SIBLING_DIR "${PROJECT_SOURCE_DIR}/../auto-win-msvc" ABSOLUTE)
    if(EXISTS "${_AWM_SIBLING_DIR}/CMakeLists.txt")
        set(FETCHCONTENT_SOURCE_DIR_AUTO_WIN_MSVC "${_AWM_SIBLING_DIR}" CACHE PATH "Local sibling auto-win-msvc source directory" FORCE)
    endif()
endif()

FetchContent_Declare(
    auto_win_msvc
    GIT_REPOSITORY https://github.com/SamuelMarks/auto-win-msvc.git
    GIT_TAG        7c663269c7d511fc4a0f3e33bd6a20d6fde66a55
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
    set(_VALKEY_POSIX_STUBS_DIR "${VALKEY_GENERATED_DIR}/posix_stubs")
    file(MAKE_DIRECTORY
        "${_VALKEY_POSIX_STUBS_DIR}/arpa"
        "${_VALKEY_POSIX_STUBS_DIR}/netinet"
        "${_VALKEY_POSIX_STUBS_DIR}/sys"
    )
    file(WRITE "${_VALKEY_POSIX_STUBS_DIR}/sched.h" "#include <posix-sched.h>\n")

    file(WRITE "${VALKEY_GENERATED_DIR}/msvc_compat.h" [[
#ifndef VALKEY_WINDOWS_MSVC_COMPAT_H
#define VALKEY_WINDOWS_MSVC_COMPAT_H
#if defined(_M_X64) && !defined(__x86_64__)
#define __x86_64__ 1
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef NOUSER
#define NOUSER
#endif
#ifndef NOGDI
#define NOGDI
#endif
#ifndef __attribute__
#define __attribute__(...)
#endif
#ifndef __attribute
#define __attribute(...)
#endif
#ifndef __thread
#define __thread __declspec(thread)
#endif
#ifndef __inline__
#define __inline__ __inline
#endif
#ifndef __restrict__
#define __restrict__ __restrict
#endif
#define _OFF_T_DEFINED
#define _off_t __int64
#define off_t __int64
#ifndef F_GETFD
#define F_GETFD 1
#endif
#ifndef F_SETFD
#define F_SETFD 2
#endif
#ifndef F_GETFL
#define F_GETFL 3
#endif
#ifndef F_SETFL
#define F_SETFL 4
#endif
#ifndef O_NONBLOCK
#define O_NONBLOCK 0x4000
#endif
#ifndef FD_CLOEXEC
#define FD_CLOEXEC 1
#endif
#ifndef O_CLOEXEC
#define O_CLOEXEC 0x80000
#endif
#ifndef AF_LOCAL
#define AF_LOCAL 1
#endif
#ifndef SIGPIPE
#define SIGPIPE 13
#endif
#ifndef IOV_MAX
#define IOV_MAX 1024
#endif
#ifndef PATH_MAX
#define PATH_MAX 4096
#endif
#include <stdint.h>
#include <posix-time.h>
#include <malloc.h>
#include <posix-stat.h>
#include <posix-types.h>
#include <strings.h>
#include <posix-core.h>
#include <posix-signal.h>
#include <posix-sockets.h>
#include <posix-dlfcn.h>
#include <posix-arpa-inet.h>
#include <posix-dirent.h>
#include <posix-signal-ext.h>
#ifndef _SC_PAGESIZE
#define _SC_PAGESIZE 1
#endif
#ifndef ESOCKTNOSUPPORT
#define ESOCKTNOSUPPORT 121
#endif
#ifndef EPFNOSUPPORT
#define EPFNOSUPPORT 122
#endif
#ifndef SIGHUP
#define SIGHUP 1
#endif
#ifndef SIGSTOP
#define SIGSTOP 19
#endif
#ifndef SIGUSR1
#define SIGUSR1 10
#endif
#ifndef SIGTRAP
#define SIGTRAP 5
#endif
#ifndef SIG_BLOCK
#define SIG_BLOCK 0
#endif
#ifndef SIGKILL
#define SIGKILL 9
#endif
#ifndef SIGBUS
#define SIGBUS 10
#endif
#ifndef SI_USER
#define SI_USER 0
#endif
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#ifndef SHUT_RDWR
#define SHUT_RDWR 2
#endif
#ifndef SSIZE_MAX
#ifdef _WIN64
#define SSIZE_MAX 9223372036854775807LL
#else
#define SSIZE_MAX 2147483647
#endif
#endif
#ifndef BYTE_ORDER
#define LITTLE_ENDIAN 1234
#define BIG_ENDIAN 4321
#define BYTE_ORDER LITTLE_ENDIAN
#endif
#undef LoadString
#undef ERROR
#undef WORD
#define WORD valkey_sha256_WORD
#undef _S_IEXEC
#define _S_IEXEC 00100
#undef _S_IREAD
#define _S_IREAD 00400
#undef _S_IWRITE
#define _S_IWRITE 00200
#include <stdlib.h>
#include <intrin.h>
#include <fcntl.h>
static inline int __builtin_clz(unsigned int x) {
    unsigned long r;
    if (_BitScanReverse(&r, x)) return 31 - (int)r;
    return 32;
}
static inline int __builtin_clzll(unsigned long long x) {
    unsigned long r;
    if (_BitScanReverse64(&r, x)) return 63 - (int)r;
    return 64;
}
#define __builtin_clzl __builtin_clzll
static inline int __builtin_ctz(unsigned int x) {
    unsigned long r;
    if (_BitScanForward(&r, x)) return (int)r;
    return 32;
}
static inline int __builtin_ctzll(unsigned long long x) {
    unsigned long r;
    if (_BitScanForward64(&r, x)) return (int)r;
    return 64;
}
#define __builtin_ctzl __builtin_ctzll
static inline int __builtin_popcount(unsigned int x) { return (int)__popcnt(x); }
static inline uint64_t __builtin_bswap64(uint64_t x) { return _byteswap_uint64(x); }
#ifndef random
#define random rand
#endif
#ifndef srandom
#define srandom srand
#endif
#if defined(_M_X64) || defined(_M_IX86)
#include <xmmintrin.h>
#define __builtin_prefetch(addr, ...) _mm_prefetch((const char *)(addr), _MM_HINT_T0)
#else
#define __builtin_prefetch(addr, ...) ((void)(addr))
#endif
static inline int __builtin_cpu_supports(const char *feature) {
    (void)feature;
    return 0;
}
#ifndef ftello
#define ftello _ftelli64
#endif
#ifndef fseeko
#define fseeko _fseeki64
#endif
static inline char *ctime_r(const time_t *timep, char *buf) {
    ctime_s(buf, 26, timep);
    return buf;
}
#undef _sptr
#define _sptr valkey_zset_sptr
#endif
]])

    add_library(valkey_msvc_compat INTERFACE)
    target_link_libraries(valkey_msvc_compat INTERFACE auto-win-msvc)
    target_include_directories(valkey_msvc_compat BEFORE INTERFACE
        "${VALKEY_GENERATED_DIR}"
        "${_VALKEY_POSIX_STUBS_DIR}"
        "${VALKEY_TRANSFORM_DIR}/src"
    )
    target_compile_definitions(valkey_msvc_compat INTERFACE
        HAVE_PIPE2=1
        HAVE_EPOLL=1
        HAVE_EPOLL_CREATE=1
        HAVE_EPOLL_WAIT=1
        _CRT_SECURE_NO_WARNINGS
        _CRT_NONSTDC_NO_WARNINGS
        _WINSOCK_DEPRECATED_NO_WARNINGS
    )
    target_compile_options(valkey_msvc_compat INTERFACE
        /std:c11
        /experimental:c11atomics
        "/FIposix-types.h"
        "/FI${VALKEY_GENERATED_DIR}/msvc_compat.h"
        /wd4273
        /wd4005
        /wd4067
        /wd5106
    )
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
