#!/usr/bin/env bash
# build-deps.sh — Cross-compile external static dependencies for lavaplayer natives.
#
# Builds libogg, libvorbis, libopus, and libmpg123 into <natives-dir>/libs/64/.
# (libsamplerate and fdk-aac are built directly by natives/CMakeLists.txt.)
#
# Usage:
#   ./build-deps.sh <configure-host> [cmake-toolchain-file]
#
# Arguments:
#   configure-host        autotools --host triplet (e.g. aarch64-apple-darwin, x86_64-w64-mingw32),
#                         or "native" to build without cross-compilation.
#   cmake-toolchain-file  optional path to a CMake toolchain file for CMake-based libraries.
#
# Optional env vars:
#   NATIVES_DIR       absolute path to natives/ directory (defaults to parent of scripts/)
#   CC/CXX/AR/RANLIB/STRIP  explicit toolchain binaries (derived from configure-host if unset)
#   CCACHE            optional ccache command (e.g. ccache)
#   CMAKE_EXTRA_ARGS  additional CMake arguments, one per line

set -euo pipefail

CONFIGURE_HOST="${1:-native}"
TOOLCHAIN_FILE="${2:-}"

: "${NATIVES_DIR:=$(cd "$(dirname "$0")/.." && pwd)}"

LIBS_DIR="$NATIVES_DIR/libs/64"
mkdir -p "$LIBS_DIR" "$NATIVES_DIR/build"

# ---------------------------------------------------------------------------
# Derive cross-compilation tools from the host triplet when not pre-set
# ---------------------------------------------------------------------------
if [ "$CONFIGURE_HOST" = "native" ]; then
    CC="${CC:-gcc}"
    CXX="${CXX:-g++}"
    AR="${AR:-ar}"
    RANLIB="${RANLIB:-ranlib}"
    STRIP="${STRIP:-strip}"
    HOST_FLAG=""
else
    CC="${CC:-${CONFIGURE_HOST}-gcc}"
    CXX="${CXX:-${CONFIGURE_HOST}-g++}"
    AR="${AR:-${CONFIGURE_HOST}-ar}"
    RANLIB="${RANLIB:-${CONFIGURE_HOST}-ranlib}"
    STRIP="${STRIP:-${CONFIGURE_HOST}-strip}"
    HOST_FLAG="--host=${CONFIGURE_HOST}"
fi

export CC CXX AR RANLIB STRIP

case "$CONFIGURE_HOST" in
    *-mingw32*|*-windows*)
        DEFAULT_COMMON_FLAGS="-O3 -fdata-sections -ffunction-sections"
        ;;
    *)
        DEFAULT_COMMON_FLAGS="-fPIC -fvisibility=hidden -O3 -fdata-sections -ffunction-sections"
        ;;
esac
COMMON_FLAGS="${COMMON_FLAGS:-$DEFAULT_COMMON_FLAGS}"
export CFLAGS="${CFLAGS:-$COMMON_FLAGS}"
export CXXFLAGS="${CXXFLAGS:-$COMMON_FLAGS}"

JOBS="$(nproc 2>/dev/null || sysctl -n hw.logicalcpu 2>/dev/null || echo 4)"

# ---------------------------------------------------------------------------
# Optional ccache support
# ---------------------------------------------------------------------------
# Route autotools-based libraries through ccache via wrapped CC/CXX.
# CMake-based libraries pick up CMAKE_<LANG>_COMPILER_LAUNCHER automatically.
# Keep bare CC/CXX intact for compiler capability probes below.
CCACHE="${CCACHE:-}"
CONFIGURE_CC="${CCACHE:+$CCACHE }$CC"
CONFIGURE_CXX="${CCACHE:+$CCACHE }$CXX"

CMAKE_PLATFORM_ARGS=()
CMAKE_PLATFORM_ARGS_COUNT=0

append_cmake_platform_arg() {
    CMAKE_PLATFORM_ARGS_COUNT=$((CMAKE_PLATFORM_ARGS_COUNT + 1))
    CMAKE_PLATFORM_ARGS+=("$1")
}

cmake_with_platform_args() {
    if [ "$CMAKE_PLATFORM_ARGS_COUNT" -gt 0 ]; then
        cmake "$@" "${CMAKE_PLATFORM_ARGS[@]}"
    else
        cmake "$@"
    fi
}

build_cmake_static_lib() {
    local name="$1" src="$2" artifact="$3"
    shift 3
    [ -f "$LIBS_DIR/$artifact" ] && return 0
    echo "==> Building ${name}..."
    local build_dir="$NATIVES_DIR/build/${name}-build-${CONFIGURE_HOST//\//-}"
    mkdir -p "$build_dir"
    pushd "$build_dir" >/dev/null
    local pic_flag="-DCMAKE_POSITION_INDEPENDENT_CODE=ON"
    case "$CONFIGURE_HOST" in
        *-mingw32*|*-windows*) pic_flag="-DCMAKE_POSITION_INDEPENDENT_CODE=OFF" ;;
    esac
    cmake_with_platform_args "$src" \
        -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_SHARED_LIBS=OFF \
        "$pic_flag" \
        -DCMAKE_C_FLAGS="$CFLAGS" \
        "$@"
    cmake --build . -j"$JOBS"
    find . -name "$artifact" -exec cp {} "$LIBS_DIR/" \;
    popd >/dev/null
}

if [ -n "$TOOLCHAIN_FILE" ]; then
    append_cmake_platform_arg "-DCMAKE_TOOLCHAIN_FILE=$TOOLCHAIN_FILE"
fi
if [ -n "${CMAKE_EXTRA_ARGS:-}" ]; then
    while IFS= read -r cmake_arg || [ -n "$cmake_arg" ]; do
        [ -n "$cmake_arg" ] && append_cmake_platform_arg "$cmake_arg"
    done <<< "$CMAKE_EXTRA_ARGS"
fi

echo "==> CC=$CC  HOST=$CONFIGURE_HOST"
echo "==> LIBS_DIR=$LIBS_DIR"

# ---------------------------------------------------------------------------
# 1. libogg
# ---------------------------------------------------------------------------
OGG_INSTALL="$NATIVES_DIR/build/ogg-install-${CONFIGURE_HOST//\//-}"
OGG_SRC="$NATIVES_DIR/vorbis/libogg"
if [ ! -f "$OGG_INSTALL/lib/libogg.la" ]; then
    echo "==> Configuring, building, and installing libogg..."
    pushd "$OGG_SRC"
    ./configure --enable-static --disable-shared --with-pic \
        --disable-maintainer-mode \
        --prefix="$OGG_INSTALL" \
        $HOST_FLAG \
        CC="$CONFIGURE_CC" \
        CFLAGS="$CFLAGS"
    make -j"$JOBS"
    make install
    popd
fi
if [ ! -f "$LIBS_DIR/libogg.a" ]; then
    cp "$OGG_INSTALL/lib/libogg.a" "$LIBS_DIR/"
fi

# ---------------------------------------------------------------------------
# 2. libvorbis
# ---------------------------------------------------------------------------
VORBIS_SRC="$NATIVES_DIR/vorbis/libvorbis"
if [ ! -f "$LIBS_DIR/libvorbis.a" ]; then
    echo "==> Configuring and building libvorbis..."
    pushd "$VORBIS_SRC"
    PKG_CONFIG_PATH="$OGG_INSTALL/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}" \
    ./configure --enable-static --disable-shared --with-pic \
        --disable-maintainer-mode \
        --disable-examples \
        $HOST_FLAG \
        --with-ogg="$OGG_INSTALL" \
        CC="$CONFIGURE_CC" \
        CFLAGS="$CFLAGS" \
        LDFLAGS="-L$OGG_INSTALL/lib"
    # libvorbis configure injects -mno-ieee-fp on *86-*-linux*, which Clang/Zig rejects.
    # That rejected flag also causes AC_TYPE_SIZE_T to fail and define a broken size_t macro.
    if ! "$CC" -x c -c /dev/null -mno-ieee-fp -o "$NATIVES_DIR/build/mno-ieee-fp-test-${CONFIGURE_HOST//\//-}.o" >/dev/null 2>&1; then
        sed 's/=-mno-ieee-fp[[:space:]]*/=/g; s/[[:space:]]-mno-ieee-fp//g; s/^-mno-ieee-fp[[:space:]]*//g' lib/Makefile > lib/Makefile.tmp
        mv lib/Makefile.tmp lib/Makefile
        sed '/^#define size_t /d' config.h > config.h.tmp
        mv config.h.tmp config.h
    fi
    # Build libvorbis.la explicitly to skip noinst_PROGRAMS (test_sharedbook)
    # which fails on newer Darwin linkers (-force_cpusubtype_ALL removed).
    make -C lib libvorbis.la -j"$JOBS"
    cp lib/.libs/libvorbis.a "$LIBS_DIR/"
    popd
fi

# ---------------------------------------------------------------------------
# 3. opus
# ---------------------------------------------------------------------------
OPUS_SRC="$NATIVES_DIR/opus/opus"
if [ ! -f "$LIBS_DIR/libopus.a" ]; then
    echo "==> Configuring and building opus..."
    pushd "$OPUS_SRC"
    # Soft-float ABI (arm-linux-gnueabi) cannot use NEON intrinsics; disable them
    # to prevent opus from enabling them based on the x86_64 build host's FPU.
    OPUS_EXTRA_FLAGS=""
    if [ "$CONFIGURE_HOST" = "arm-linux-gnueabi" ]; then
        OPUS_EXTRA_FLAGS="--disable-intrinsics"
    fi
    ./configure --enable-static --disable-shared --with-pic \
        --disable-maintainer-mode \
        --disable-extra-programs \
        --disable-doc \
        $HOST_FLAG \
        $OPUS_EXTRA_FLAGS \
        CC="$CONFIGURE_CC" CXX="$CONFIGURE_CXX" \
        CFLAGS="$CFLAGS" CXXFLAGS="$CXXFLAGS"
    make clean
    make -j"$JOBS"
    cp .libs/libopus.a "$LIBS_DIR/"
    popd
fi

# ---------------------------------------------------------------------------
# 4. mpg123
# ---------------------------------------------------------------------------
# Upstream mpg123 getcpuflags_arm.c checks only `#ifndef _M_ARM` (32-bit Windows ARM)
# and forgets `_WIN32` / `_M_ARM64`, causing it to include POSIX sigaction on Windows ARM64.
MPG123_CPUFLAGS_ARM="$NATIVES_DIR/mp3/mpg123/src/libmpg123/getcpuflags_arm.c"
if [ -f "$MPG123_CPUFLAGS_ARM" ] && grep -q '#ifndef _M_ARM$' "$MPG123_CPUFLAGS_ARM"; then
    sed 's/#ifndef _M_ARM$/#if !defined(_M_ARM) \&\& !defined(_WIN32)/g' "$MPG123_CPUFLAGS_ARM" > "${MPG123_CPUFLAGS_ARM}.tmp"
    mv "${MPG123_CPUFLAGS_ARM}.tmp" "$MPG123_CPUFLAGS_ARM"
fi

# Use CMake (available since mpg123 1.32) to avoid autotools regeneration issues:
# mpg123 1.33.x tarballs have m4/ files with newer mtimes than configure.
build_cmake_static_lib mpg123 "$NATIVES_DIR/mp3/mpg123/ports/cmake" libmpg123.a \
    -DBUILD_LIBOUT123=OFF \
    -DBUILD_PROGRAMS=OFF

echo "==> All external deps built successfully."
ls -lh "$LIBS_DIR/"
