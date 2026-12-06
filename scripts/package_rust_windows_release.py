"""Assemble and verify the Windows x64 Yuna transport preview and Python wheels."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import struct
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


TRANSPORT = "yuna-transport.exe"
MANIFEST = "manifest.json"
WHEELS = {"streaming_rs", "temporal_rs", "sync_rs", "yuna_autonomy_rs", "yuna_memory_rs", "yuna_voice_rs"}
WINDOWS = "cp39-abi3-win_amd64.whl"


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def windows_wheels(names):
    found = set()
    for name in names:
        match = re.fullmatch(rf"([a-z_]+)-[^-]+-{re.escape(WINDOWS)}", name)
        if not match or match[1] not in WHEELS or match[1] in found:
            raise ValueError(f"Unexpected Windows wheel {name}")
        found.add(match[1])
    if found != WHEELS:
        raise ValueError(f"Missing Windows wheels: {', '.join(sorted(WHEELS - found))}")


def verify_executable(stream):
    dos_header = stream.read(64)
    if len(dos_header) != 64 or dos_header[:2] != b"MZ":
        raise ValueError("Expected a Windows executable")
    pe_offset = struct.unpack_from("<I", dos_header, 60)[0]
    if not 64 <= pe_offset <= 65536:
        raise ValueError("Unexpected Windows executable header")
    stream.seek(pe_offset)
    if stream.read(6) != b"PE\0\0\x64\x86":
        raise ValueError("Expected an x64 Windows executable")


def verify(archive):
    with ZipFile(archive) as bundle:
        members = bundle.namelist()
        metadata = bundle.getinfo(MANIFEST)
        if len(members) != len(WHEELS) + 2 or len(members) != len(set(members)) or metadata.file_size > 16384:
            raise ValueError("Unexpected archive entries")
        info = json.loads(bundle.read(MANIFEST))
        if info["format"] != 1 or info["platform"] != "windows-x64" or not re.fullmatch(r"[a-f0-9]{40}", info["commit"]):
            raise ValueError("Invalid Yuna bundle manifest")
        files = info["sha256"]
        if set(members) != {*files, MANIFEST} or TRANSPORT not in files:
            raise ValueError("Archive and manifest disagree")
        with bundle.open(TRANSPORT) as stream:
            verify_executable(stream)
        wheel_paths = [PurePosixPath(name) for name in files if name != TRANSPORT]
        if any(path.parent != PurePosixPath("wheels") for path in wheel_paths):
            raise ValueError("Unexpected wheel location")
        windows_wheels([path.name for path in wheel_paths])
        for name, expected in files.items():
            with bundle.open(name) as stream:
                if digest(stream) != expected:
                    raise ValueError(f"Checksum mismatch for {name}")
        return info


def package(binary, wheel_directory, archive):
    if archive.exists():
        raise FileExistsError(archive)
    wheels = sorted(wheel_directory.glob("*.whl"))
    windows_wheels([wheel.name for wheel in wheels])
    files = {TRANSPORT: binary, **{f"wheels/{wheel.name}": wheel for wheel in wheels}}
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    checksums = {}
    for name, path in files.items():
        with path.open("rb") as stream:
            checksums[name] = digest(stream)
    info = {"format": 1, "platform": "windows-x64", "commit": commit, "sha256": checksums}
    with TemporaryDirectory(dir=archive.parent) as directory:
        stage = Path(directory) / "verified.zip"
        with ZipFile(stage, "x", compression=ZIP_DEFLATED) as bundle:
            for name, path in files.items():
                bundle.write(path, name)
            bundle.writestr(MANIFEST, json.dumps(info, indent=2, sort_keys=True) + "\n")
        verify(stage)
        # Publish the verified file in one operation and refuse to
        # overwrite a bundle created by another process in the meantime.
        archive.hardlink_to(stage)
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("package")
    build.add_argument("binary", type=Path)
    build.add_argument("wheel_directory", type=Path)
    build.add_argument("archive", type=Path)
    check = sub.add_parser("verify")
    check.add_argument("archive", type=Path)
    args = parser.parse_args()
    if args.command == "package":
        info = package(args.binary, args.wheel_directory, args.archive.resolve())
    else:
        info = verify(args.archive)
    print(json.dumps(info, sort_keys=True))


if __name__ == "__main__":
    main()
