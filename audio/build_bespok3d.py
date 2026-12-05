from build_service import service_bytes
from pathlib import Path
import argparse
import hashlib
import json
import os
import stat
from zipfile import ZipFile
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('builder', type=Path, help='b3-builder CLI main.js')
    parser.add_argument('--out', type=Path, default=Path('build/audio/bespok3d'))
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    output = args.out.resolve()
    stage = output / 'u1-audio'
    executable = stage / 'files/bin/u1-audio'
    executable.parent.mkdir(parents=True, exist_ok=True)
    docs = stage / 'doc'
    docs.mkdir(exist_ok=True)
    shutil.copyfile(source / 'bespok3d.json', stage / 'manifest.json')
    shutil.copyfile(source / 'README.md', docs / 'README.md')
    executable.write_bytes(service_bytes(source))
    executable.chmod(0o755)
    subprocess.run(['node', str(args.builder.resolve()), 'build', '--source', str(stage),
                    '--out', str(output), '--atom-repo', 'AlphaStudioDE/u1-audio'], check=True)
    if os.name == 'nt':
        # The builder reads POSIX mode from stat and emits host-native paths.
        manifest = json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
        package = output / f"u1-audio-{manifest['version']}.b3"
        temporary = package.with_suffix('.tmp')
        with ZipFile(package) as original, ZipFile(temporary, 'w') as target:
            content = json.loads(original.read('manifest.json'))
            for item in content['files']:
                item['path'] = item['path'].replace('\\', '/')
                data = original.read(item['path'])
                if hashlib.sha256(data).hexdigest() != item['sha256']:
                    raise ValueError(f"Corrupt package member: {item['path']}")
                entry = original.getinfo(item['path'])
                if item['path'] == 'files/bin/u1-audio':
                    item['mode'] = '755'
                    entry.external_attr = (stat.S_IFREG | 0o755) << 16
                target.writestr(entry, data)
            target.writestr('manifest.json', json.dumps(content))
        temporary.replace(package)
        # The upstream index metadata refers to the pre-normalization archive.
        (output / 'u1-audio.live.atom.json').unlink(missing_ok=True)


if __name__ == '__main__':
    main()
