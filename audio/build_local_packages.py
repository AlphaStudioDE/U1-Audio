"""Build the three local-install release packages from the same service."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile
from zipfile import ZIP_DEFLATED, ZipInfo

from build_service import PackageZip, service_bytes
from paxx_addon import VERSION, NAME, bootstrap_payload, make_archive


def tar_bytes(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for path, (data, mode) in files.items():
            entry = tarfile.TarInfo(path)
            entry.mode, entry.size = mode, len(data)
            archive.addfile(entry, io.BytesIO(data))
    return gzip.compress(stream.getvalue(), compresslevel=9, mtime=0)


def build(out):
    source = Path(__file__).resolve().parent
    out.mkdir(parents=True, exist_ok=True)
    service = service_bytes(source)
    boot = "etc/init.d/S98u1-audio"
    fluid = {"usr/share/fluid/u1-audio.py": (service, 0o755),
             boot: ((source / "S98u1-audio").read_bytes().replace(b"\r\n", b"\n"), 0o755)}
    (out / f"FluidU1-Audio-{VERSION}-overlay.tar.gz").write_bytes(tar_bytes(fluid))
    payload = out / NAME
    make_archive(source, payload)
    overlay = bootstrap_payload(source, payload, boot)
    base = "overlays/mods/alphastudiode/90-u1-audio/root/"
    with PackageZip(out / f"Paxx12-U1-Audio-{VERSION}-integracja.zip", "w", ZIP_DEFLATED) as archive:
        archive.writestr(NAME, payload.read_bytes())
        archive.writestr("Paxx12-U1-Audio-overlay.tar.gz", tar_bytes({base+k:v for k,v in overlay.items()}))
        archive.writestr("README.md", f"Extract the overlay at the Paxx12 checkout root. Build the extended-alphastudiode profile. Place {NAME} at the root of a USB drive and select Install in Firmware Config.\n")
    manifest = json.loads((source / "bespok3d.json").read_text(encoding="utf-8"))
    if manifest["version"] != VERSION:
        raise ValueError("Paxx12 and Bespok3D versions differ")
    with PackageZip(out / f"u1-audio-{VERSION}.b3", "w") as archive:
        for path, data, mode in [("doc/README.md", (source / "README.md").read_bytes().replace(b"\r\n", b"\n"), 0o644),
                                  ("files/bin/u1-audio", service, 0o755)]:
            entry = ZipInfo(path)
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode) << 16
            archive.writestr(entry, data, ZIP_DEFLATED)
            manifest["files"].append(dict(path=path, sha256=hashlib.sha256(data).hexdigest(), mode=format(mode, "o")))
        archive.writestr("manifest.json", json.dumps(manifest), ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    build(parser.parse_args().out)
