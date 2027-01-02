"""Pinned, offline U1 Audio package and Paxx12 Firmware Config integration."""
import argparse
import gzip
import hashlib
import io
from build_service import service_bytes
from pathlib import Path
import tarfile


VERSION = '2.0.1'
NAME = f'u1-audio-{VERSION}.tar.gz'
DEFINITION = 'usr/local/share/extended-pkg/u1-audio'
ACTION = 'usr/local/bin/u1-audio-package'
PANEL = 'usr/local/share/firmware-config/functions/91_actions_u1_audio.yaml'
WEB_ROUTE = 'etc/nginx/fluidd.d/u1-audio.conf'

# Open the service directly so its API stays on the panel's own origin.
NGINX = """location ~ ^/audio/?$ {
    return 302 http://$server_addr:8766/;
}
"""

INSTALL = """#!/bin/sh
set -eu
pkg=/usr/local/bin/extended-pkg
case "${1:-}" in
    install)
        umask 077
        mkdir -p /var/run/u1-audio-input
        trap 'rm -f /var/run/u1-audio-input/@ARCHIVE@' EXIT
        for disk in /media/udisk[0-3] /media/storage[0-3]; do
            file="$disk/@ARCHIVE@"
            if [ -f "$file" ] && [ "$(sha256sum "$file" | cut -d ' ' -f 1)" = '@SHA256@' ]; then
                cp "$file" /var/run/u1-audio-input/@ARCHIVE@
                if "$pkg" u1-audio needs_upgrade; then
                    "$pkg" u1-audio upgrade
                else
                    "$pkg" u1-audio download
                fi
                /etc/init.d/S98u1-audio restart
                exit 0
            fi
        done
        echo "Insert a USB drive with the original @ARCHIVE@ in its root." >&2
        exit 1
        ;;
    remove)
        /etc/init.d/S98u1-audio stop
        app=/oem/apps/u1-audio/latest/u1-audio.py
        if [ -f "$app" ] && [ -f /home/lava/fluidd/index.html ]; then
            /usr/bin/python3 "$app" --fluidd-root /home/lava/fluidd --remove-fluidd-shortcut
        fi
        "$pkg" u1-audio clean
        ;;
    *)
        exit 2
        ;;
esac
"""

YAML = """links:
  u1-audio:
    label: Audio
    icon: "🎵"
    url: /audio/
    condition: null
quick_actions:
  u1-audio:
    label: U1 Audio
    items:
      u1-audio-install:
        label: Install or update U1 Audio from USB
        description: Install or update the verified Audio package from the root of a USB drive.
        confirm: "Install U1 Audio from USB?"
        cmd: [/usr/local/bin/u1-audio-package, install]
        message: "Installing U1 Audio..."
      u1-audio-remove:
        label: Remove U1 Audio
        description: Stop and remove Audio. Settings and favorites are retained.
        if_cmd: /usr/local/bin/extended-pkg u1-audio check
        confirm: "Remove U1 Audio?"
        cmd: [/usr/local/bin/u1-audio-package, remove]
        message: "Removing U1 Audio..."
"""


def make_archive(source, target):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as archive:
        data = service_bytes(source)
        member = tarfile.TarInfo(f'u1-audio-{VERSION}/u1-audio.py')
        member.mode = 0o755
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))
    target.write_bytes(gzip.compress(stream.getvalue(), compresslevel=9, mtime=0))
    with tarfile.open(target) as archive:
        assert archive.getnames() == [member.name]
        assert archive.getmember(member.name).mode == 0o755
        assert archive.extractfile(member.name).read() == data


def bootstrap_payload(source, archive, init_path):
    if archive.name != NAME:
        raise ValueError(f'Expected {NAME}')
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    definition = f"""PKG_LABEL="U1 Audio"
PKG_VERSION={VERSION}
PKG_URL=file:///var/run/u1-audio-input/{NAME}
PKG_SHA256={sha}
PKG_BINARIES=u1-audio.py
"""
    init = (source / 'S98u1-audio').read_text().replace(
        'service=/usr/share/fluid/u1-audio.py', 'service=/oem/apps/u1-audio/latest/u1-audio.py')
    init = init.replace('    start)\n', '    start)\n        [ -x "$service" ] || exit 0\n')
    install = INSTALL.replace('@ARCHIVE@', NAME).replace('@SHA256@', sha)
    return {DEFINITION: (definition.encode(), 0o644),
            ACTION: (install.encode(), 0o755),
            PANEL: (YAML.encode(), 0o644),
            WEB_ROUTE: (NGINX.encode(), 0o644),
            init_path: (init.encode(), 0o755)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    make_archive(Path(__file__).resolve().parent, args.out / NAME)
    print(args.out / NAME)
