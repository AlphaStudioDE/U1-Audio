"""Build a USB update while preserving all partitions except the Linux rootfs."""
import argparse
import hashlib
import io
import json
from build_service import service_bytes
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from zipfile import ZipFile


AUDIO_PATH = 'usr/share/fluid/u1-audio.py'
INIT_PATH = 'etc/init.d/S98u1-audio'
GUI_PATH = 'usr/bin/gui'
ZIP_PATH = 'usr/share/fluid/Fluid-U1.zip'


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def run(*args, cwd=None, stdin=None, stdout=None):
    subprocess.run(args, cwd=cwd, stdin=stdin, stdout=stdout, check=True)


def make_fluid_zip(old, new, gui):
    entry = 'gui-2.1.2.159-native'
    prefix = 'Fluid/'
    with ZipFile(old) as original, ZipFile(new, 'w', compression=8) as output:
        manifest = json.loads(original.read(prefix + 'payload.json'))
        for name, expected in manifest['files'].items():
            if hash_bytes(original.read(prefix + name)) != expected:
                raise ValueError(f'Input FluidU1 ZIP checksum mismatch: {name}')
        replacements = {entry: gui, entry + '.sha256': (hash_bytes(gui) + '  ' + entry + '\n').encode()}
        manifest['files'].update({name: hash_bytes(data) for name, data in replacements.items()})
        manifest['source_commit'] = subprocess.check_output(
            ['git', 'rev-parse', 'HEAD'], cwd=Path(__file__).resolve().parent.parent, text=True).strip()
        replacements['payload.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
        for member in original.namelist():
            name = member.removeprefix(prefix)
            output.writestr(member, replacements[name] if name in replacements else original.read(member))
    run(sys.executable, new, 'verify')


def make_fluid_rootfs(source, output, payload, tools, work):
    archive = work / 'root.tar'
    remaining = payload.copy()
    with tarfile.open(source) as old, tarfile.open(archive, 'w') as new:
        for entry in old:
            name = entry.name.removeprefix('./')
            if name in remaining:
                data, mode = remaining.pop(name)
                if not entry.isreg() or entry.mode != mode:
                    raise ValueError(f'Unexpected input tar metadata: {name}')
                entry.size = len(data)
                new.addfile(entry, io.BytesIO(data))
            else:
                new.addfile(entry, old.extractfile(entry) if entry.isreg() else None)
        for name, (data, mode) in remaining.items():
            entry = tarfile.TarInfo('./' + name)
            entry.mode = mode
            entry.size = len(data)
            entry.mtime = 1794281449
            new.addfile(entry, io.BytesIO(data))
    with archive.open('rb') as stream:
        run(tools / 'sqfstar.exe', '-comp', 'zstd', '-b', '65536', '-exports',
            '-root-uid', '0', '-root-gid', '0', '-root-mode', '0755',
            '-no-progress', '-processors', '4', output, stdin=stream)


def make_paxx_rootfs(source, output, payload, tools, work):
    pseudo = work / 'base.pseudo'
    run(tools / 'unsquashfs.exe', '-no-progress', '-pf', pseudo, source)
    definitions = []
    for index, (path, (data, mode)) in enumerate(payload.items()):
        name = f'payload-{index}'
        (work / name).write_bytes(data)
        definitions.extend(('-p', f'{path} f {mode:o} 0 0 cat {name}'))
    with pseudo.open('rb') as stream:
        root, marker, mtime, mode, uid, gid = stream.readline().decode().split()
        if (root, marker) != ('/', 'D'):
            raise ValueError('Unexpected original SquashFS root metadata')
        for line in stream:
            if line.startswith(b'#'):
                break
            name = line.split(b' ', 1)[0].decode(errors='replace')
            if name in payload:
                raise ValueError(f'Input firmware already contains {name}')
    empty = work / 'empty'
    empty.mkdir()
    run(tools / 'mksquashfs.exe', empty, output, '-noappend', '-comp', 'zstd', '-b', '65536',
        '-exports', '-no-progress', '-processors', '4', '-pf', pseudo,
        '-root-time', mtime, '-root-mode', '0' + mode, '-root-uid', uid, '-root-gid', gid,
        '-pd', 'd 755 0 0', *definitions, cwd=work)


def rkaf(path):
    with path.open('rb') as stream:
        data = stream.read(2048)
    count, = struct.unpack_from('<I', data, 136)
    if data[:4] != b'RKAF' or not 0 < count <= 16:
        raise ValueError('Invalid Rockchip partition table')
    rows = [struct.unpack_from('<32s60s5I', data, 140 + i * 112) for i in range(count)]
    return data[:4] + data[8:140], rows


def unpack(update, dest, container):
    dest.mkdir()
    tools = container / 'rk2918_tools'
    run(container / 'upfile/upfile.exe', 'unpack', update, cwd=dest)
    run(tools / 'img_unpack.exe', 'update.img', 'rk-loader.img', 'rk-rom.img', 'stock-rkfw.txt', cwd=dest)
    run(tools / 'afptool.exe', '-unpack', 'rk-rom.img', 'rk-unpacked', cwd=dest)


def verify_payload(rootfs, payload, squash):
    for path, (data, _) in payload.items():
        obtained = subprocess.check_output([squash / 'unsquashfs.exe', '-cat', rootfs, path])
        if obtained != data:
            raise ValueError(f'Embedded payload mismatch: {path}')
    listing = subprocess.check_output(
        [squash / 'unsquashfs.exe', '-ll', rootfs, INIT_PATH], text=True)
    if not any(line.startswith('-rwxr-xr-x') and line.rstrip().endswith('/' + INIT_PATH)
               for line in listing.splitlines()):
        raise ValueError('Audio startup script is not executable')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('variant', choices=('fluid', 'paxx'))
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--container', type=Path, required=True)
    parser.add_argument('--squash', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--fluid-tar', type=Path)
    parser.add_argument('--fluid-zip', type=Path)
    parser.add_argument('--gui', type=Path)
    parser.add_argument('--paxx-addon', type=Path)
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, value.resolve())
    if args.variant == 'fluid' and not all((args.fluid_tar, args.fluid_zip, args.gui)):
        parser.error('FluidU1 requires --fluid-tar, --fluid-zip and --gui')
    if args.out.exists():
        parser.error('Output file already exists')
    source = Path(__file__).resolve().parent
    args.out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=args.variant + '-repack-', dir=args.out.parent))
    stage = work / 'stage'
    unpack(args.base, stage, args.container)
    parts = stage / 'rk-unpacked'
    partition_hashes = {p.name: digest(p) for p in parts.iterdir() if p.name != 'rootfs.img'}
    envelope_hashes = {p.name: digest(p) for p in stage.iterdir()
                       if p.is_file() and p.name not in ('update.img', 'rk-rom.img', 'stock-rkfw.txt')}
    old_header, old_rows = rkaf(stage / 'rk-rom.img')
    payload = {AUDIO_PATH: (service_bytes(source), 0o644),
                INIT_PATH: ((source / 'S98u1-audio').read_bytes().replace(b'\r\n', b'\n'), 0o755)}
    if args.paxx_addon:
        if args.variant != 'paxx':
            parser.error('--paxx-addon requires the paxx variant')
        from paxx_addon import bootstrap_payload
        payload = bootstrap_payload(source, args.paxx_addon, INIT_PATH)
    rootfs = work / 'rootfs.img'
    if args.variant == 'fluid':
        gui = args.gui.read_bytes()
        archive = work / 'Fluid-U1.zip'
        make_fluid_zip(args.fluid_zip, archive, gui)
        payload.update({
            GUI_PATH: (gui, 0o755),
            ZIP_PATH: (archive.read_bytes(), 0o644),
            ZIP_PATH + '.sha256': ((digest(archive) + '\n').encode(), 0o644),
        })
        make_fluid_rootfs(args.fluid_tar, rootfs, payload, args.squash, work)
    else:
        make_paxx_rootfs(parts / 'rootfs.img', rootfs, payload, args.squash, work)
    verify_payload(rootfs, payload, args.squash)
    root_hash = digest(rootfs)
    shutil.copyfile(rootfs, parts / 'rootfs.img')
    rk = args.container / 'rk2918_tools'
    run(rk / 'afptool.exe', '-pack', 'rk-unpacked', 'rk-rom.img', cwd=stage)
    run(rk / 'img_maker.exe', 'rk-loader.img', 'rk-rom.img', 'update.img', 'stock-rkfw.txt', cwd=stage)
    pending = work / 'verified-update.bin'
    run(args.container / 'upfile/upfile.exe', 'pack', pending, cwd=stage)
    recheck = work / 'recheck'
    unpack(pending, recheck, args.container)
    new_header, new_rows = rkaf(recheck / 'rk-rom.img')
    if old_header != new_header or len(old_rows) != len(new_rows):
        raise ValueError('Rockchip partition layout changed')
    systems = []
    for old, new in zip(old_rows, new_rows, strict=True):
        if old[:3] != new[:3] or old[4] != new[4]:
            raise ValueError('Partition address changed')
        if new[1].rstrip(b'\0') == b'rootfs.img':
            systems.append(new[0].rstrip(b'\0'))
            if new[6] != rootfs.stat().st_size or new[6] > new[2] * 512:
                raise ValueError('Audio rootfs does not fit the target partition')
        elif old[5:] != new[5:]:
            raise ValueError('Unrelated partition size changed')
    if systems != [b'system_a', b'system_b']:
        raise ValueError('Expected system_a and system_b')
    for name, expected in envelope_hashes.items():
        if digest(recheck / name) != expected:
            raise ValueError(f'Firmware envelope payload changed: {name}')
    final_parts = recheck / 'rk-unpacked'
    for name, expected in partition_hashes.items():
        if digest(final_parts / name) != expected:
            raise ValueError(f'Unrelated partition changed: {name}')
    if digest(final_parts / 'rootfs.img') != root_hash:
        raise ValueError('Repacked rootfs hash mismatch')
    pending.replace(args.out)
    args.out.with_suffix('.bin.sha256').write_text(f'{digest(args.out)}  {args.out.name}\n')
    print('Verified USB image:', args.out, flush=True)


if __name__ == '__main__':
    main()
