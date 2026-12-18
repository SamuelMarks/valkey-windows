# =============================================================================
# cmake/ValkeyDeps.cmake - Out-of-Tree Bundled Dependencies Build
#
# Transforms and builds Valkey's bundled dependencies out-of-tree via
# auto_win_msvc_transform_sources without touching ${VALKEY_SOURCE_DIR}:
#   - fpconv         (deps/fpconv/*.c)
#   - hdr_histogram  (deps/hdr_histogram/*.c)
#   - linenoise      (deps/linenoise/*.c)
#   - lualib / lua   (deps/lua/src/*.c)
#   - valkey         (deps/libvalkey/src/*.c -> valkey::valkey & libvalkey)
#   - ffc            (deps/fast_float or deps/fast_float_c_interface fallback)
#   - lz4            (deps/lz4/*.c when present in Valkey 9.2+)
# =============================================================================

include(CheckFunctionExists)

# 1. fpconv
set(_FPCONV_SRCS "${VALKEY_SOURCE_DIR}/deps/fpconv/fpconv_dtoa.c")
if(WIN32 OR MSVC)
    auto_win_msvc_transform_sources(
        SOURCES ${_FPCONV_SRCS}
        SOURCE_ROOT "${VALKEY_SOURCE_DIR}"
        INCLUDE_DIRS "${VALKEY_SOURCE_DIR}/deps/fpconv"
        TRANSFORM_HEADERS
        OUTPUT_DIR "${VALKEY_TRANSFORM_DIR}"
        OUTPUT_VAR _FPCONV_GEN_SRCS
    )
else()
    set(_FPCONV_GEN_SRCS ${_FPCONV_SRCS})
endif()
add_library(fpconv STATIC ${_FPCONV_GEN_SRCS})
target_compile_features(fpconv PRIVATE c_std_99)
target_include_directories(fpconv PUBLIC
    "${VALKEY_TRANSFORM_DIR}/deps/fpconv"
    "${VALKEY_SOURCE_DIR}/deps/fpconv"
)
if(NOT MSVC)
    target_include_directories(fpconv PRIVATE "${auto_win_msvc_SOURCE_DIR}/include")
endif()
set_target_properties(fpconv PROPERTIES POSITION_INDEPENDENT_CODE ON)

# 2. hdr_histogram
set(_HDR_SRCS "${VALKEY_SOURCE_DIR}/deps/hdr_histogram/hdr_histogram.c")
if(WIN32 OR MSVC)
    auto_win_msvc_transform_sources(
        SOURCES ${_HDR_SRCS}
        SOURCE_ROOT "${VALKEY_SOURCE_DIR}"
        INCLUDE_DIRS "${VALKEY_SOURCE_DIR}/deps/hdr_histogram"
        TRANSFORM_HEADERS
        OUTPUT_DIR "${VALKEY_TRANSFORM_DIR}"
        OUTPUT_VAR _HDR_GEN_SRCS
    )
else()
    set(_HDR_GEN_SRCS ${_HDR_SRCS})
endif()
add_library(hdr_histogram STATIC ${_HDR_GEN_SRCS})
target_compile_features(hdr_histogram PRIVATE c_std_99)
target_include_directories(hdr_histogram PUBLIC
    "${VALKEY_TRANSFORM_DIR}/deps/hdr_histogram"
    "${VALKEY_SOURCE_DIR}/deps/hdr_histogram"
)
target_include_directories(hdr_histogram PRIVATE
    "${VALKEY_TRANSFORM_DIR}/src"
    "${VALKEY_SOURCE_DIR}/src"
)
target_compile_definitions(hdr_histogram PRIVATE HDR_MALLOC_INCLUDE=\"hdr_redis_malloc.h\")
target_link_libraries(hdr_histogram PRIVATE valkey_platform_compat)

# 3. linenoise
set(_LINENOISE_SRCS "${VALKEY_SOURCE_DIR}/deps/linenoise/linenoise.c")
if(WIN32 OR MSVC)
    auto_win_msvc_transform_sources(
        SOURCES ${_LINENOISE_SRCS}
        SOURCE_ROOT "${VALKEY_SOURCE_DIR}"
        INCLUDE_DIRS "${VALKEY_SOURCE_DIR}/deps/linenoise"
        TRANSFORM_HEADERS
        OUTPUT_DIR "${VALKEY_TRANSFORM_DIR}"
        OUTPUT_VAR _LINENOISE_GEN_SRCS
    )
else()
    set(_LINENOISE_GEN_SRCS ${_LINENOISE_SRCS})
endif()
add_library(linenoise STATIC ${_LINENOISE_GEN_SRCS})
target_compile_features(linenoise PRIVATE c_std_11)
target_include_directories(linenoise PUBLIC
    "${VALKEY_TRANSFORM_DIR}/deps/linenoise"
    "${VALKEY_SOURCE_DIR}/deps/linenoise"
)
target_link_libraries(linenoise PRIVATE valkey_platform_compat)

# 4. lua (lualib + lua alias)
set(_LUA_SRC_DIR "${VALKEY_SOURCE_DIR}/deps/lua/src")
set(_LUA_SRCS
    "${_LUA_SRC_DIR}/fpconv.c"
    "${_LUA_SRC_DIR}/lbaselib.c"
    "${_LUA_SRC_DIR}/lmathlib.c"
    "${_LUA_SRC_DIR}/lstring.c"
    "${_LUA_SRC_DIR}/lparser.c"
    "${_LUA_SRC_DIR}/ldo.c"
    "${_LUA_SRC_DIR}/lzio.c"
    "${_LUA_SRC_DIR}/lmem.c"
    "${_LUA_SRC_DIR}/strbuf.c"
    "${_LUA_SRC_DIR}/lstrlib.c"
    "${_LUA_SRC_DIR}/lundump.c"
    "${_LUA_SRC_DIR}/lua_cmsgpack.c"
    "${_LUA_SRC_DIR}/loslib.c"
    "${_LUA_SRC_DIR}/lua_struct.c"
    "${_LUA_SRC_DIR}/ldebug.c"
    "${_LUA_SRC_DIR}/lobject.c"
    "${_LUA_SRC_DIR}/ldump.c"
    "${_LUA_SRC_DIR}/lua_cjson.c"
    "${_LUA_SRC_DIR}/ldblib.c"
    "${_LUA_SRC_DIR}/ltm.c"
    "${_LUA_SRC_DIR}/ltable.c"
    "${_LUA_SRC_DIR}/lstate.c"
    "${_LUA_SRC_DIR}/lua_bit.c"
    # Note: lua.c is the standalone Lua CLI entry point (strong int main) and is
    # omitted from liblua.a in deps/lua/src/Makefile; excluding it prevents
    # PE/COFF link.exe from extracting lua.c.obj over server.c's weak main.
    "${_LUA_SRC_DIR}/loadlib.c"
    "${_LUA_SRC_DIR}/lcode.c"
    "${_LUA_SRC_DIR}/lapi.c"
    "${_LUA_SRC_DIR}/lgc.c"
    "${_LUA_SRC_DIR}/lvm.c"
    "${_LUA_SRC_DIR}/lfunc.c"
    "${_LUA_SRC_DIR}/lauxlib.c"
    "${_LUA_SRC_DIR}/ltablib.c"
    "${_LUA_SRC_DIR}/linit.c"
    "${_LUA_SRC_DIR}/lopcodes.c"
    "${_LUA_SRC_DIR}/llex.c"
    "${_LUA_SRC_DIR}/liolib.c"
)
if(WIN32 OR MSVC)
    auto_win_msvc_transform_sources(
        SOURCES ${_LUA_SRCS}
        SOURCE_ROOT "${VALKEY_SOURCE_DIR}"
        INCLUDE_DIRS "${_LUA_SRC_DIR}"
        TRANSFORM_HEADERS
        OUTPUT_DIR "${VALKEY_TRANSFORM_DIR}"
        OUTPUT_VAR _LUA_GEN_SRCS
    )
else()
    set(_LUA_GEN_SRCS ${_LUA_SRCS})
endif()
add_library(lualib STATIC ${_LUA_GEN_SRCS})
add_library(lua ALIAS lualib)
target_compile_features(lualib PRIVATE c_std_11)
target_include_directories(lualib PUBLIC
    "${VALKEY_TRANSFORM_DIR}/deps/lua/src"
    "${_LUA_SRC_DIR}"
)
target_compile_definitions(lualib PRIVATE ENABLE_CJSON_GLOBAL)
set_target_properties(lualib PROPERTIES POSITION_INDEPENDENT_CODE ON)
target_link_libraries(lualib PRIVATE valkey_platform_compat)
if(NOT WIN32 AND NOT MSVC)
    check_function_exists(mkstemp _VALKEY_HAVE_MKSTEMP)
    if(_VALKEY_HAVE_MKSTEMP)
        target_compile_definitions(lualib PRIVATE LUA_USE_MKSTEMP)
    endif()
endif()

# 5. libvalkey (valkey / valkey::valkey / libvalkey alias)
# In Valkey <= 9.1.x, src/dict.c exists and upstream sets DICT_INCLUDE_DIR=src
# so libvalkey shares src/dict.{c,h} and src/sds.{c,h}.
# In Valkey >= 9.2.x, src/dict.c was removed in favor of header-only wrappers
# over src/hashtable.c (whose dictType = hashtableType is incompatible with
# libvalkey's callbackDict), so upstream omits DICT_INCLUDE_DIR and compiles
# deps/libvalkey/src/dict.c against deps/libvalkey/src/dict.h.
set(_LIBVALKEY_DIR "${VALKEY_SOURCE_DIR}/deps/libvalkey")
set(_LIBVALKEY_SRCS
    "${_LIBVALKEY_DIR}/src/adlist.c"
    "${_LIBVALKEY_DIR}/src/alloc.c"
    "${_LIBVALKEY_DIR}/src/async.c"
    "${_LIBVALKEY_DIR}/src/cluster.c"
    "${_LIBVALKEY_DIR}/src/command.c"
    "${_LIBVALKEY_DIR}/src/conn.c"
    "${_LIBVALKEY_DIR}/src/crc16.c"
    "${_LIBVALKEY_DIR}/src/net.c"
    "${_LIBVALKEY_DIR}/src/read.c"
    "${_LIBVALKEY_DIR}/src/sockcompat.c"
    "${_LIBVALKEY_DIR}/src/valkey.c"
    "${_LIBVALKEY_DIR}/src/vkutil.c"
)
if(EXISTS "${VALKEY_SOURCE_DIR}/src/dict.c")
    set(_LIBVALKEY_TRANSFORM_INCLUDES
        "${_LIBVALKEY_DIR}/include"
        "${_LIBVALKEY_DIR}/include/valkey"
        "${VALKEY_SOURCE_DIR}/src"
        "${_LIBVALKEY_DIR}/src"
    )
else()
    list(APPEND _LIBVALKEY_SRCS "${_LIBVALKEY_DIR}/src/dict.c")
    set(_LIBVALKEY_TRANSFORM_INCLUDES
        "${_LIBVALKEY_DIR}/include"
        "${_LIBVALKEY_DIR}/include/valkey"
        "${_LIBVALKEY_DIR}/src"
        "${VALKEY_SOURCE_DIR}/src"
    )
endif()
set(_LIBVALKEY_PRIVATE_INCLUDES
    "${VALKEY_TRANSFORM_DIR}/src"
    "${VALKEY_SOURCE_DIR}/src"
    "${VALKEY_TRANSFORM_DIR}/deps/libvalkey/src"
    "${_LIBVALKEY_DIR}/src"
)
if(WIN32 OR MSVC)
    auto_win_msvc_transform_sources(
        SOURCES ${_LIBVALKEY_SRCS}
        SOURCE_ROOT "${VALKEY_SOURCE_DIR}"
        INCLUDE_DIRS ${_LIBVALKEY_TRANSFORM_INCLUDES}
        TRANSFORM_HEADERS
        OUTPUT_DIR "${VALKEY_TRANSFORM_DIR}"
        OUTPUT_VAR _LIBVALKEY_GEN_SRCS
    )
else()
    set(_LIBVALKEY_GEN_SRCS ${_LIBVALKEY_SRCS})
endif()
add_library(valkey STATIC ${_LIBVALKEY_GEN_SRCS})
add_library(valkey::valkey ALIAS valkey)
add_library(libvalkey ALIAS valkey)
target_compile_features(valkey PRIVATE c_std_99)
target_include_directories(valkey
    PUBLIC
        "${VALKEY_TRANSFORM_DIR}/deps/libvalkey/include"
        "${VALKEY_TRANSFORM_DIR}/deps/libvalkey/include/valkey"
        "${_LIBVALKEY_DIR}/include"
        "${_LIBVALKEY_DIR}/include/valkey"
    PRIVATE
        ${_LIBVALKEY_PRIVATE_INCLUDES}
        "${auto_win_msvc_SOURCE_DIR}/include"
)
target_compile_definitions(valkey PRIVATE VALKEY_USE_THREADS)
if(WIN32 OR MSVC)
    target_compile_definitions(valkey PRIVATE
        _CRT_SECURE_NO_WARNINGS
        _CRT_NONSTDC_NO_WARNINGS
        _WINSOCK_DEPRECATED_NO_WARNINGS
        WIN32_LEAN_AND_MEAN
        AUTO_WIN_MSVC_NO_FUNCTION_MACROS
    )
    target_link_libraries(valkey PUBLIC ws2_32 crypt32)
    target_link_libraries(valkey PRIVATE auto-win-msvc)
    if(MSVC)
        target_compile_options(valkey PRIVATE /Z7 /std:c11)
    endif()
else()
    find_package(Threads REQUIRED)
    target_link_libraries(valkey PUBLIC Threads::Threads)
endif()

# 6. fast_float (C single-header ffc in 9.1+, C++ bridge if deps/fast_float_c_interface)
if(EXISTS "${VALKEY_SOURCE_DIR}/deps/fast_float/ffc.h")
    if(WIN32 OR MSVC)
        auto_win_msvc_transform_sources(
            SOURCE_ROOT "${VALKEY_SOURCE_DIR}"
            INCLUDE_DIRS "${VALKEY_SOURCE_DIR}/deps/fast_float"
            TRANSFORM_HEADERS
            OUTPUT_DIR "${VALKEY_TRANSFORM_DIR}"
            OUTPUT_VAR _FFC_HDR_OUT
        )
    endif()
    add_library(ffc INTERFACE)
    target_include_directories(ffc INTERFACE
        "${VALKEY_TRANSFORM_DIR}/deps/fast_float"
        "${VALKEY_SOURCE_DIR}/deps/fast_float"
    )
elseif(EXISTS "${VALKEY_SOURCE_DIR}/deps/fast_float_c_interface/fast_float_strtod.cpp")
    enable_language(CXX)
    add_library(ffc STATIC "${VALKEY_SOURCE_DIR}/deps/fast_float_c_interface/fast_float_strtod.cpp")
    target_compile_features(ffc PRIVATE cxx_std_17)
    target_include_directories(ffc PUBLIC "${VALKEY_SOURCE_DIR}/deps/fast_float_c_interface")
else()
    add_library(ffc INTERFACE)
endif()

# 7. Optional lz4 (present in Valkey 9.2+)
if(EXISTS "${VALKEY_SOURCE_DIR}/deps/lz4/lz4.c")
    set(_LZ4_DIR "${VALKEY_SOURCE_DIR}/deps/lz4")
    set(_LZ4_SRCS
        "${_LZ4_DIR}/lz4.c"
        "${_LZ4_DIR}/lz4hc.c"
        "${_LZ4_DIR}/lz4frame.c"
        "${_LZ4_DIR}/xxhash.c"
    )
    if(WIN32 OR MSVC)
        auto_win_msvc_transform_sources(
            SOURCES ${_LZ4_SRCS}
            SOURCE_ROOT "${VALKEY_SOURCE_DIR}"
            INCLUDE_DIRS "${_LZ4_DIR}"
            TRANSFORM_HEADERS
            OUTPUT_DIR "${VALKEY_TRANSFORM_DIR}"
            OUTPUT_VAR _LZ4_GEN_SRCS
        )
    else()
        set(_LZ4_GEN_SRCS ${_LZ4_SRCS})
    endif()
    add_library(lz4 STATIC ${_LZ4_GEN_SRCS})
    target_compile_features(lz4 PRIVATE c_std_11)
    target_include_directories(lz4 PUBLIC
        "${VALKEY_TRANSFORM_DIR}/deps/lz4"
        "${_LZ4_DIR}"
    )
    target_compile_definitions(lz4 PRIVATE XXH_NAMESPACE=VALKEY_LZ4_)
    target_link_libraries(lz4 PRIVATE valkey_platform_compat)
    set_target_properties(lz4 PROPERTIES POSITION_INDEPENDENT_CODE ON)
endif()
