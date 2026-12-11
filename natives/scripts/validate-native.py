#!/usr/bin/env python3
"""
Static binary validator for compiled lavaplayer native connector libraries.

Validates ELF (Linux glibc, Linux musl, Android), Mach-O thin & universal Fat
(macOS x86_64 / arm64), and PE/COFF (Windows x86_64 / x86 / arm64) binaries
purely from binary headers without requiring target-OS tools.

Usage:
    validate-native.py --target <target> [--jni-prefix <prefix>] <binary-path>
"""

import argparse
import hashlib
import re
import struct
import sys

CORE_JNI_SUFFIXES = [
    "_natives_aac_AacDecoderLibrary_configure",
    "_natives_aac_AacDecoderLibrary_create",
    "_natives_aac_AacDecoderLibrary_decode",
    "_natives_aac_AacDecoderLibrary_destroy",
    "_natives_aac_AacDecoderLibrary_fill",
    "_natives_aac_AacDecoderLibrary_getStreamInfo",
    "_natives_mp3_Mp3DecoderLibrary_create",
    "_natives_mp3_Mp3DecoderLibrary_decode",
    "_natives_mp3_Mp3DecoderLibrary_destroy",
    "_natives_opus_OpusDecoderLibrary_create",
    "_natives_opus_OpusDecoderLibrary_decode",
    "_natives_opus_OpusDecoderLibrary_destroy",
    "_natives_opus_OpusEncoderLibrary_create",
    "_natives_opus_OpusEncoderLibrary_destroy",
    "_natives_opus_OpusEncoderLibrary_encode",
    "_natives_samplerate_SampleRateLibrary_create",
    "_natives_samplerate_SampleRateLibrary_destroy",
    "_natives_samplerate_SampleRateLibrary_process",
    "_natives_samplerate_SampleRateLibrary_reset",
    "_natives_vorbis_VorbisDecoderLibrary_create",
    "_natives_vorbis_VorbisDecoderLibrary_destroy",
    "_natives_vorbis_VorbisDecoderLibrary_getChannelCount",
    "_natives_vorbis_VorbisDecoderLibrary_initialise",
    "_natives_vorbis_VorbisDecoderLibrary_input",
    "_natives_vorbis_VorbisDecoderLibrary_output",
]

STATS_JNI_SUFFIX = "_natives_statistics_CpuStatisticsLibrary_getSystemTimes"


def fail(msg: str) -> None:
    print(f"VALIDATION ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def read_cstr(data: bytes, offset: int) -> str:
    end = data.find(b"\x00", offset)
    if end == -1:
        return data[offset:].decode("utf-8", "replace")
    return data[offset:end].decode("utf-8", "replace")


def parse_version_tuple(ver: str) -> tuple[int, ...]:
    return tuple(int(p) for p in ver.split("."))


# ---------------------------------------------------------------------------
# ELF validation (Linux glibc, Linux musl, Android)
# ---------------------------------------------------------------------------
ELF_TARGETS = {
    "linux-x86-64":      (2, 62,  None,   "glibc",   (2, 17)),
    "linux-x86":         (1, 3,   None,   "glibc",   (2, 17)),
    "linux-arm":         (1, 40,  "soft", "glibc",   (2, 17)),
    "linux-armhf":       (1, 40,  "hard", "glibc",   (2, 17)),
    "linux-aarch32":     (1, 40,  "hard", "glibc",   (2, 17)),
    "linux-aarch64":     (2, 183, None,   "glibc",   (2, 17)),
    "linux-musl-x86-64": (2, 62,  None,   "musl",    None),
    "linux-musl-aarch64":(2, 183, None,   "musl",    None),
    "android-x86-64":    (2, 62,  None,   "android", None),
    "android-x86":       (1, 3,   None,   "android", None),
    "android-armhf":     (1, 40,  None,   "android", None),
    "android-aarch64":   (2, 183, None,   "android", None),
}


def validate_elf(data: bytes, target: str, jni_prefix: str) -> None:
    if len(data) < 64 or data[:4] != b"\x7fELF":
        fail(f"{target}: not an ELF binary")

    ei_class = data[4]
    ei_data = data[5]
    if ei_data != 1:
        fail(f"{target}: expected little-endian ELF, got ei_data={ei_data}")

    exp_class, exp_machine, exp_arm_abi, libc_kind, max_glibc = ELF_TARGETS[target]
    if ei_class != exp_class:
        fail(f"{target}: expected ELF class {exp_class}, got {ei_class}")

    is64 = (ei_class == 2)
    if is64:
        e_type, e_machine, _, _, _, e_shoff, e_flags, _, _, _, e_shentsize, e_shnum, _ = struct.unpack_from("<HHIQQQIHHHHHH", data, 16)
    else:
        e_type, e_machine, _, _, _, e_shoff, e_flags, _, _, _, e_shentsize, e_shnum, _ = struct.unpack_from("<HHIIIIIHHHHHH", data, 16)

    if e_type != 3:  # ET_DYN
        fail(f"{target}: expected ET_DYN shared object (3), got {e_type}")
    if e_machine != exp_machine:
        fail(f"{target}: expected e_machine={exp_machine}, got {e_machine}")

    if exp_arm_abi == "soft":
        if not (e_flags & 0x00000200):
            fail(f"{target}: expected ARM soft-float ABI flag (0x200), got e_flags={hex(e_flags)}")
    elif exp_arm_abi == "hard":
        if not (e_flags & 0x00000400):
            fail(f"{target}: expected ARM hard-float ABI flag (0x400), got e_flags={hex(e_flags)}")

    # Parse section headers
    sections = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        if is64:
            sh_name, sh_type, _, _, sh_offset, sh_size, sh_link, _, _, sh_entsize = struct.unpack_from("<IIQQQQIIQQ", data, off)
        else:
            sh_name, sh_type, _, _, sh_offset, sh_size, sh_link, _, _, sh_entsize = struct.unpack_from("<IIIIIIIIII", data, off)
        sections.append((sh_type, sh_offset, sh_size, sh_link, sh_entsize))

    # DT_NEEDED from SHT_DYNAMIC (6)
    needed = []
    for sh_type, sh_offset, sh_size, sh_link, sh_entsize in sections:
        if sh_type == 6 and sh_entsize > 0:
            strtab_off = sections[sh_link][1]
            for off in range(sh_offset, sh_offset + sh_size, sh_entsize):
                tag, val = struct.unpack_from("<QQ" if is64 else "<II", data, off)
                if tag == 0:
                    break
                if tag == 1:  # DT_NEEDED
                    needed.append(read_cstr(data, strtab_off + val))

    # Exported symbols from SHT_DYNSYM (11)
    exports = set()
    for sh_type, sh_offset, sh_size, sh_link, sh_entsize in sections:
        if sh_type == 11 and sh_entsize > 0:
            strtab_off = sections[sh_link][1]
            for off in range(sh_offset, sh_offset + sh_size, sh_entsize):
                if is64:
                    st_name, st_info, _, st_shndx, _, _ = struct.unpack_from("<IBBHQQ", data, off)
                else:
                    st_name, _, _, st_info, _, st_shndx = struct.unpack_from("<IIIBBH", data, off)
                bind = st_info >> 4
                if bind in (1, 2) and st_shndx != 0:  # STB_GLOBAL / STB_WEAK and defined
                    exports.add(read_cstr(data, strtab_off + st_name))

    # GLIBC symbol version requirements from SHT_GNU_verneed (0x6ffffffe)
    glibc_versions = []
    for sh_type, sh_offset, sh_size, sh_link, _ in sections:
        if sh_type == 0x6FFFFFFE:
            strtab_off = sections[sh_link][1]
            cur = sh_offset
            while cur < sh_offset + sh_size:
                _, vn_cnt, vn_file, vn_aux, vn_next = struct.unpack_from("<HHIII", data, cur)
                aux = cur + vn_aux
                for _ in range(vn_cnt):
                    _, _, _, vna_name, vna_next = struct.unpack_from("<IHHII", data, aux)
                    vname = read_cstr(data, strtab_off + vna_name)
                    m = re.fullmatch(r"GLIBC_([0-9]+(?:\.[0-9]+)*)", vname)
                    if m:
                        glibc_versions.append(m.group(1))
                    if vna_next == 0:
                        break
                    aux += vna_next
                if vn_next == 0:
                    break
                cur += vn_next

    # Validate libc / linkage rules
    for lib in needed:
        if "libstdc++" in lib:
            fail(f"{target}: unexpected dynamic C++ runtime dependency: {needed}")

    if libc_kind == "glibc":
        if "libc.so.6" not in needed:
            fail(f"{target}: expected libc.so.6 in DT_NEEDED, got {needed}")
        if max_glibc is not None:
            too_new = [v for v in glibc_versions if parse_version_tuple(v) > max_glibc]
            if too_new:
                fail(f"{target}: requires GLIBC versions newer than {'.'.join(map(str, max_glibc))}: {sorted(set(too_new))}")
    elif libc_kind == "musl":
        if any("libc.so.6" in lib or "ld-linux" in lib for lib in needed):
            fail(f"{target}: musl binary must not link glibc: {needed}")
        if glibc_versions:
            fail(f"{target}: musl binary has GLIBC symbol versions: {sorted(set(glibc_versions))}")
    elif libc_kind == "android":
        if "libc.so.6" in needed:
            fail(f"{target}: Android binary must not link glibc libc.so.6: {needed}")
        if "libc.so" not in needed:
            fail(f"{target}: Android binary must link Bionic libc.so: {needed}")

    expected = [f"Java_{jni_prefix}{s}" for s in CORE_JNI_SUFFIXES + [STATS_JNI_SUFFIX]]
    missing = [sym for sym in expected if sym not in exports]
    if missing:
        fail(f"{target}: missing {len(missing)} expected JNI exports, e.g. {missing[:3]}")

    max_v = max(glibc_versions, key=parse_version_tuple) if glibc_versions else "none"
    print(f"OK [{target}] ELF class={ei_class} machine={e_machine} needed={needed} max_glibc={max_v} jni_exports={len(expected)}")


# ---------------------------------------------------------------------------
# Mach-O thin & Universal Fat validation (macOS)
# ---------------------------------------------------------------------------
CPU_TYPE_X86_64 = 0x01000007
CPU_TYPE_ARM64 = 0x0100000C


def verify_macho_code_signature(slice_data: bytes, cs_off: int, cs_size: int, label: str) -> int:
    if cs_off == 0 or cs_size == 0 or cs_off + cs_size > len(slice_data):
        fail(f"{label}: invalid LC_CODE_SIGNATURE range off={cs_off} size={cs_size}")

    sb_magic, sb_len, sb_count = struct.unpack_from(">III", slice_data, cs_off)
    if sb_magic != 0xFADE0CC0:
        fail(f"{label}: bad SuperBlob magic {hex(sb_magic)}")

    verified_pages = 0
    found_cd = False
    for i in range(sb_count):
        btype, boff = struct.unpack_from(">II", slice_data, cs_off + 12 + i * 8)
        if btype != 0:  # CSSLOT_CODEDIRECTORY
            continue
        found_cd = True
        cd = cs_off + boff
        cd_magic, _, _, flags, hash_off, _, _, n_code, code_limit, hash_size, hash_type, _, page_log2, _ = struct.unpack_from(
            ">IIIIIIIIIbbbbI", slice_data, cd
        )
        if cd_magic != 0xFADE0C02:
            fail(f"{label}: bad CodeDirectory magic {hex(cd_magic)}")
        if not (flags & 0x0002):  # CS_ADHOC
            fail(f"{label}: CodeDirectory missing CS_ADHOC flag (flags={hex(flags)})")
        if hash_type != 2 or hash_size != 32:
            fail(f"{label}: expected SHA-256 (type=2, size=32), got type={hash_type} size={hash_size}")
        if code_limit != cs_off:
            fail(f"{label}: CodeDirectory code_limit ({code_limit}) != LC_CODE_SIGNATURE offset ({cs_off})")

        page_size = 1 << page_log2
        for p in range(n_code):
            start = p * page_size
            end = min(start + page_size, code_limit)
            actual = hashlib.sha256(slice_data[start:end]).digest()
            expected = slice_data[cd + hash_off + p * 32 : cd + hash_off + (p + 1) * 32]
            if actual != expected:
                fail(f"{label}: code signature SHA-256 mismatch on page {p}")
        verified_pages = n_code

    if not found_cd or verified_pages == 0:
        fail(f"{label}: no valid CodeDirectory found in LC_CODE_SIGNATURE")
    return verified_pages


def validate_macho_thin(slice_data: bytes, expected_cputype: int, label: str, jni_prefix: str) -> None:
    if len(slice_data) < 32:
        fail(f"{label}: truncated Mach-O slice")
    magic, cputype, _, filetype, ncmds, _, _, _ = struct.unpack_from("<IIIIIIII", slice_data, 0)
    if magic != 0xFEEDFACF:
        fail(f"{label}: expected MH_MAGIC_64 (0xfeedfacf), got {hex(magic)}")
    if cputype != expected_cputype:
        fail(f"{label}: expected cputype {hex(expected_cputype)}, got {hex(cputype)}")
    if filetype != 6:  # MH_DYLIB
        fail(f"{label}: expected MH_DYLIB (6), got {filetype}")

    off = 32
    dylibs = []
    symtab = None
    cs_info = None
    minos = None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", slice_data, off)
        if cmd == 0x0C:  # LC_LOAD_DYLIB
            str_off = struct.unpack_from("<I", slice_data, off + 8)[0]
            dylibs.append(read_cstr(slice_data, off + str_off))
        elif cmd == 0x02:  # LC_SYMTAB
            symtab = struct.unpack_from("<IIII", slice_data, off + 8)
        elif cmd == 0x1D:  # LC_CODE_SIGNATURE
            cs_info = struct.unpack_from("<II", slice_data, off + 8)
        elif cmd == 0x32:  # LC_BUILD_VERSION
            platform, minos_raw, _, _ = struct.unpack_from("<IIII", slice_data, off + 8)
            if platform != 1:  # PLATFORM_MACOS
                fail(f"{label}: expected PLATFORM_MACOS (1), got {platform}")
            minos = (minos_raw >> 16, (minos_raw >> 8) & 0xFF, minos_raw & 0xFF)
        off += cmdsize

    if dylibs != ["/usr/lib/libSystem.B.dylib"]:
        fail(f"{label}: expected only /usr/lib/libSystem.B.dylib, got {dylibs}")

    if minos is None or minos > (11, 0, 0):
        fail(f"{label}: expected minos <= 11.0.0, got {minos}")

    if symtab is None:
        fail(f"{label}: missing LC_SYMTAB")
    symoff, nsyms, stroff, _ = symtab
    exports = set()
    for i in range(nsyms):
        n_strx, n_type, _, _, _ = struct.unpack_from("<IBBHQ", slice_data, symoff + i * 16)
        if (n_type & 0xE0) == 0 and (n_type & 0x01) and not (n_type & 0x10) and (n_type & 0x0E) == 0x0E:
            exports.add(read_cstr(slice_data, stroff + n_strx))

    expected = [f"_Java_{jni_prefix}{s}" for s in CORE_JNI_SUFFIXES]
    missing = [sym for sym in expected if sym not in exports]
    if missing:
        fail(f"{label}: missing {len(missing)} expected JNI exports, e.g. {missing[:3]}")

    sig_msg = "none"
    if expected_cputype == CPU_TYPE_ARM64:
        if cs_info is None:
            fail(f"{label}: arm64 Mach-O must contain LC_CODE_SIGNATURE for Apple Silicon")
        pages = verify_macho_code_signature(slice_data, cs_info[0], cs_info[1], label)
        sig_msg = f"valid(sha256,{pages}p)"

    print(
        f"OK [{label}] Mach-O cputype={hex(cputype)} minos={'.'.join(map(str, minos))} "
        f"dylibs={dylibs} jni_exports={len(expected)} codesig={sig_msg}"
    )


def validate_darwin_universal(data: bytes, jni_prefix: str) -> None:
    if len(data) < 8:
        fail("darwin: file too short")
    magic, nfat = struct.unpack_from(">II", data, 0)
    if magic != 0xCAFEBABE:
        fail(f"darwin: expected FAT_MAGIC (0xcafebabe), got {hex(magic)}")
    if nfat != 2:
        fail(f"darwin: expected 2 slices (x86_64 + arm64), got {nfat}")

    seen = {}
    for i in range(nfat):
        cputype, _, offset, size, align = struct.unpack_from(">IIIII", data, 8 + i * 20)
        if offset + size > len(data):
            fail(f"darwin: fat slice {i} extends past EOF")
        required_align = 16384 if cputype == CPU_TYPE_ARM64 else 4096
        if offset % required_align != 0:
            fail(f"darwin: slice {hex(cputype)} offset {offset} not aligned to {required_align}")
        seen[cputype] = (offset, size, align)

    for cpu, name in ((CPU_TYPE_X86_64, "darwin:x86_64"), (CPU_TYPE_ARM64, "darwin:arm64")):
        if cpu not in seen:
            fail(f"darwin: missing slice {name} ({hex(cpu)})")
        off, size, _ = seen[cpu]
        validate_macho_thin(data[off : off + size], cpu, name, jni_prefix)


# ---------------------------------------------------------------------------
# PE / COFF validation (Windows)
# ---------------------------------------------------------------------------
PE_TARGETS = {
    "win-x86-64":  (0x8664, True),
    "win-x86":     (0x014C, False),
    "win-aarch64": (0xAA64, True),
}

ALLOWED_WIN_DLL_RE = re.compile(
    r"^(kernel32|shlwapi|msvcrt|ucrtbase|advapi32|user32|api-ms-win-crt-[a-z0-9-]+)\.dll$",
    re.IGNORECASE,
)


def validate_pe(data: bytes, target: str, jni_prefix: str) -> None:
    if len(data) < 0x40 or data[:2] != b"MZ":
        fail(f"{target}: not a PE/MZ binary")
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe_off : pe_off + 4] != b"PE\x00\x00":
        fail(f"{target}: invalid PE signature")

    machine, nsects, _, _, _, opt_size, chars = struct.unpack_from("<HHIIIHH", data, pe_off + 4)
    exp_machine, exp_pe32_plus = PE_TARGETS[target]
    if machine != exp_machine:
        fail(f"{target}: expected PE machine {hex(exp_machine)}, got {hex(machine)}")
    if not (chars & 0x2000):  # IMAGE_FILE_DLL
        fail(f"{target}: PE binary does not have IMAGE_FILE_DLL flag")

    opt_off = pe_off + 24
    opt_magic = struct.unpack_from("<H", data, opt_off)[0]
    is_pe32_plus = (opt_magic == 0x20B)
    if is_pe32_plus != exp_pe32_plus:
        fail(f"{target}: expected PE32+={exp_pe32_plus}, got {is_pe32_plus}")

    dd_off = opt_off + (112 if is_pe32_plus else 96)
    exp_rva, _ = struct.unpack_from("<II", data, dd_off)
    imp_rva, _ = struct.unpack_from("<II", data, dd_off + 8)

    sects = []
    sec_off = opt_off + opt_size
    for i in range(nsects):
        _, vsz, va, rsz, roff = struct.unpack_from("<8sIIII", data, sec_off + i * 40)
        sects.append((va, max(vsz, rsz), roff))

    def rva_to_off(rva: int) -> int:
        for va, sz, roff in sects:
            if va <= rva < va + sz:
                return roff + (rva - va)
        fail(f"{target}: RVA {hex(rva)} outside any PE section")

    dlls = []
    if imp_rva:
        off = rva_to_off(imp_rva)
        while True:
            _, _, _, name_rva, _ = struct.unpack_from("<IIIII", data, off)
            if name_rva == 0:
                break
            dlls.append(read_cstr(data, rva_to_off(name_rva)))
            off += 20

    disallowed = [d for d in dlls if not ALLOWED_WIN_DLL_RE.match(d)]
    if disallowed:
        fail(f"{target}: disallowed external DLL imports: {disallowed} (all: {dlls})")

    exports = set()
    if exp_rva:
        off = rva_to_off(exp_rva)
        _, _, _, _, _, _, _, nnames, _, names_rva, _ = struct.unpack_from("<IIHHIIIIIII", data, off)
        noff = rva_to_off(names_rva)
        for i in range(nnames):
            nrva = struct.unpack_from("<I", data, noff + i * 4)[0]
            exports.add(read_cstr(data, rva_to_off(nrva)))

    expected = [f"Java_{jni_prefix}{s}" for s in CORE_JNI_SUFFIXES + [STATS_JNI_SUFFIX]]
    missing = [sym for sym in expected if sym not in exports]
    if missing:
        fail(f"{target}: missing {len(missing)} undecorated JNI exports, e.g. {missing[:3]}")

    if target == "win-x86":
        # Verify HotSpot win32 primary lookup symbols (_Java_...@N) are also present.
        missing_stdcall = [
            sym for sym in expected if not any(e.startswith(f"_{sym}@") for e in exports)
        ]
        if missing_stdcall:
            fail(f"{target}: missing {len(missing_stdcall)} _Java_...@N stdcall aliases, e.g. {missing_stdcall[:3]}")

    print(f"OK [{target}] PE machine={hex(machine)} dlls={dlls} jni_exports={len(expected)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Static validator for lavaplayer native libraries")
    parser.add_argument("--target", required=True, help="Target name (e.g. linux-x86-64, darwin-aarch64, darwin, win-x86)")
    parser.add_argument("--jni-prefix", default="org_lolicode_lavaplayer", help="JNI package prefix")
    parser.add_argument("binary", help="Path to native library file")
    args = parser.parse_args()

    with open(args.binary, "rb") as f:
        data = f.read()

    if args.target in ELF_TARGETS:
        validate_elf(data, args.target, args.jni_prefix)
    elif args.target == "darwin-x86-64":
        validate_macho_thin(data, CPU_TYPE_X86_64, args.target, args.jni_prefix)
    elif args.target == "darwin-aarch64":
        validate_macho_thin(data, CPU_TYPE_ARM64, args.target, args.jni_prefix)
    elif args.target == "darwin":
        validate_darwin_universal(data, args.jni_prefix)
    elif args.target in PE_TARGETS:
        validate_pe(data, args.target, args.jni_prefix)
    else:
        fail(f"Unknown target: {args.target}")


if __name__ == "__main__":
    main()
