"""Prepare pinned, offline Vietnamese wake assets. No keys or runtime download."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MODEL = "vosk-model-small-vn-0.4"
URL = "https://alphacephei.com/vosk/models/" + MODEL + ".zip"
SHA256 = "efe5c8494212110471a79befc48c79da679e5b1fc52a4ffb500222ff86d622e5"


def unpack_model(archive, destination, prefix=MODEL):
    destination = Path(destination).resolve()
    with zipfile.ZipFile(archive) as source:
        plan = []
        if len(source.infolist()) > 200 or sum(x.file_size for x in source.infolist()) > 200*1024*1024:
            raise ValueError("Model archive exceeds the extraction budget")
        for info in source.infolist():
            parts = PurePosixPath(info.filename).parts
            if not parts or parts[0] != prefix or ".." in parts or any(":" in x or "\\" in x for x in parts):
                raise ValueError("Unexpected model archive path")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("Model symlinks are not supported")
            if info.is_dir():
                continue
            target = destination.joinpath(*parts[1:]).resolve()
            if not target.is_relative_to(destination) or target == destination:
                raise ValueError("Model path escapes asset directory")
            plan.append((info, target))
        for info, target in plan:
            if target.exists() and (not target.is_file() or hashlib.sha256(target.read_bytes()).digest() != hashlib.sha256(source.read(info)).digest()):
                raise ValueError("Refusing to overwrite an existing different model asset")
        for info, target in plan:
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(info) as original, target.open("xb") as output:
                shutil.copyfileobj(original, output, 256*1024)


def prepare(archive=None):
    archive = Path(archive) if archive else ROOT/"android/app/build/downloads"/(MODEL+".zip")
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        temporary = archive.with_suffix(".download")
        started = time.monotonic()
        size = 0
        with urllib.request.urlopen(URL, timeout=25) as response, temporary.open("wb") as output:
            while block := response.read(256*1024):
                size += len(block)
                if size > 50*1024*1024 or time.monotonic()-started > 120:
                    raise ValueError("Model download budget exceeded")
                output.write(block)
        if hashlib.sha256(temporary.read_bytes()).hexdigest() != SHA256:
            raise ValueError("Downloaded model checksum mismatch")
        temporary.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise ValueError("Model checksum mismatch")
    destination = ROOT/"android/app/src/main/assets/wake-vn"
    unpack_model(archive, destination)
    files = {str(p.relative_to(destination)).replace("\\", "/"):
             {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": p.stat().st_size}
             for p in destination.rglob("*") if p.is_file() and p.name not in {"model_manifest.json", "NOTICE"}}
    metadata = {"source_url": URL, "archive_sha256": SHA256, "license": "Apache-2.0", "files": files}
    (destination/"model_manifest.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (destination/"NOTICE").write_text("Vosk Vietnamese model " + MODEL + "\nSource: " + URL +
        "\nApache License 2.0: https://www.apache.org/licenses/LICENSE-2.0\nModel SHA-256: " + SHA256 + "\n", encoding="utf-8")
    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    result = prepare(args.archive)
    print(json.dumps({"archive_sha256": result["archive_sha256"], "files": len(result["files"])}))
