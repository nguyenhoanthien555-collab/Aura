"""Check 16 KiB ELF alignment of shipped Android native libraries."""

import argparse
from pathlib import Path, PurePosixPath
from struct import Struct, error as StructError, unpack_from
from zipfile import BadZipFile, ZipFile


PAGE_SIZE = 16 * 1024
ELF_PROGRAM_HEADER = Struct("<IIQQQQQQ")
PT_LOAD = 1
PT_GNU_RELRO = 0x6474E552
PF_WRITE = 2
SUPPORTED_ABIS = {"arm64-v8a": 183, "x86_64": 62}


def alignment_error(image: bytes, machine: int) -> str | None:
    if len(image) < 64 or not image.startswith(b"\x7fELF\x02\x01"):
        return "expected a 64-bit little-endian ELF"
    if unpack_from("<H", image, 18)[0] != machine:
        return "ELF machine does not match the ABI directory"

    offset = unpack_from("<Q", image, 32)[0]
    size, count = unpack_from("<HH", image, 54)
    if size < ELF_PROGRAM_HEADER.size or offset + size * count > len(image):
        return "invalid ELF program header table"

    loads = []
    relro_segments = []
    for index in range(count):
        kind, flags, file_offset, address, _, _, mem_size, alignment = (
            ELF_PROGRAM_HEADER.unpack_from(image, offset + size * index)
        )
        if kind == PT_LOAD:
            if alignment < PAGE_SIZE or (address - file_offset) % PAGE_SIZE:
                return f"LOAD has alignment {alignment} or incongruent 16 KiB offsets"
            loads.append((flags, address, address + mem_size))
        elif kind == PT_GNU_RELRO:
            relro_segments.append((address, address + mem_size))

    if not loads:
        return "no loadable ELF segments"
    for start, end in relro_segments:
        if end % PAGE_SIZE and any(
            flags & PF_WRITE and load_start <= start < end < load_end
            for flags, load_start, load_end in loads
        ):
            return "RELRO shares the last 16 KiB page with writable data"
    return None


def check_archive(path: Path) -> bool:
    failures = []
    abis = set()
    checked = 0
    with ZipFile(path) as archive:
        for member in archive.infolist():
            parts = PurePosixPath(member.filename).parts
            if len(parts) < 3 or parts[-3] != "lib" or not parts[-1].endswith(".so"):
                continue
            abi = parts[-2]
            if abi not in SUPPORTED_ABIS:
                failures.append(f"{member.filename}: unexpected ABI")
                continue
            checked += 1
            abis.add(abi)
            result = alignment_error(archive.read(member), SUPPORTED_ABIS[abi])
            if result:
                failures.append(f"{member.filename}: {result}")

    for abi in sorted(SUPPORTED_ABIS.keys() - abis):
        failures.append(f"no native libraries for {abi}")
    for failure in failures:
        print(f"{path.name}: {failure}")
    if not failures:
        print(f"{path.name}: {checked} native libraries passed the 16 KiB ELF checks")
    return not failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        results = [check_archive(path) for path in args.archives]
    except (BadZipFile, OSError, ValueError, StructError) as error:
        parser.exit(1, f"{error}\n")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
