#!/usr/bin/env bash
# setup-zig-toolchain.sh — Generate Zig compiler wrapper scripts for cross-compilation.
#
# Usage:
#   ./setup-zig-toolchain.sh <output-bin-dir> <zig-target> [extra-zig-flags]
#
# Example:
#   ./setup-zig-toolchain.sh /tmp/zig-bin arm-linux-gnueabihf.2.17 "-mcpu=generic+v8a+neon+fp_armv8"
#
# Outputs cc, cxx, ar, ranlib, rc, and strip executable wrappers in <output-bin-dir>.

set -euo pipefail

if [ "$#" -lt 2 ]; then
    echo "Usage: $0 <output-bin-dir> <zig-target> [extra-zig-flags]" >&2
    exit 1
fi

OUT_DIR="$1"
ZIG_TARGET="$2"
EXTRA_FLAGS="${3:-}"
ZIG_BIN="${ZIG_BIN:-$(command -v zig)}"

if [ -z "$ZIG_BIN" ] || [ ! -x "$ZIG_BIN" ]; then
    echo "ERROR: zig executable not found (set ZIG_BIN or add zig to PATH)" >&2
    exit 1
fi

mkdir -p "$OUT_DIR"

# Quote ZIG_BIN and ZIG_TARGET; EXTRA_FLAGS is intentionally word-split into compiler flags.
cat > "$OUT_DIR/cc" <<EOF
#!/bin/sh
exec "$ZIG_BIN" cc -target "$ZIG_TARGET" $EXTRA_FLAGS "\$@"
EOF

cat > "$OUT_DIR/cxx" <<EOF
#!/bin/sh
exec "$ZIG_BIN" c++ -target "$ZIG_TARGET" $EXTRA_FLAGS "\$@"
EOF

cat > "$OUT_DIR/ar" <<EOF
#!/bin/sh
exec "$ZIG_BIN" ar "\$@"
EOF

cat > "$OUT_DIR/ranlib" <<EOF
#!/bin/sh
exec "$ZIG_BIN" ranlib "\$@"
EOF

cat > "$OUT_DIR/rc" <<EOF
#!/bin/sh
exec "$ZIG_BIN" rc "\$@"
EOF

# Stripping is performed at link time (-Wl,--strip-all / -Wl,-x); post-link strip
# would invalidate Zig's ad-hoc LC_CODE_SIGNATURE on arm64 Mach-O binaries.
cat > "$OUT_DIR/strip" <<'EOF'
#!/bin/sh
exec true
EOF

chmod +x "$OUT_DIR/cc" "$OUT_DIR/cxx" "$OUT_DIR/ar" "$OUT_DIR/ranlib" "$OUT_DIR/rc" "$OUT_DIR/strip"
