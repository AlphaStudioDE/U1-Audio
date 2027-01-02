"""Build the single-file service used by every distribution."""
import ast
import base64
import gzip
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


class PackageZip(ZipFile):
    """Keep local release files byte-stable when rebuilt with the same toolchain."""
    def writestr(self, name, data, *args, **kwargs):
        if isinstance(name, str):
            name = ZipInfo(name)
            name.create_system = 3
            name.external_attr = 0o100644 << 16
            name.compress_type = ZIP_DEFLATED
        super().writestr(name, data, *args, **kwargs)


def service_bytes(source: Path) -> bytes:
    code = (source / 'u1-audio.py').read_bytes().replace(b'\r\n', b'\n')
    declarations = {node.targets[0].id: node.value for node in ast.parse(code).body
                    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    files = ast.literal_eval(declarations['SKIN_FILES'].args[0])
    manifest = (source / 'bespok3d.json').read_text(encoding='utf8')
    if ast.literal_eval(declarations['VERSION']) != json.loads(manifest)['version']:
        raise ValueError('Service and Bespok3D versions differ')
    assets = {}
    for name in sorted(files):
        content = (source / 'skins' / name).read_bytes().replace(b'\r\n', b'\n')
        if not content:
            raise ValueError(f'Empty skin asset: {name}')
        assets[name] = base64.b85encode(gzip.compress(content, compresslevel=9, mtime=0))
    # Keep Realtek's notice in every packaged executable, including offline bundles.
    vendor = source / 'realtek'
    hashes = {
        'rtl8761bu_config.bin': '6c28a3f07c6a30ed208c4b64862a23f02b7d93543ea980edd24df16bab45095f',
        'rtl8761bu_fw.bin': '1d7a9597349ad89344fa16c1913d3e39e9a12e966e417ca16871bc79bbe59edb',
    }
    blobs = {}
    for name, digest in hashes.items():
        data = (vendor / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Bad UB500 payload: ' + name)
        blobs[name] = (digest, base64.b85encode(data))
    notice = (vendor / 'LICENCE.rtlwifi-firmware.txt').read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(notice).hexdigest() != 'a61351665b4f264f6c631364f85b907d8f8f41f8b369533ef4021765f9f3b62e':
        raise ValueError('Unexpected Realtek licence')
    if code.count(b'UB500_FILES = None') != 1:
        raise ValueError('Missing UB500 marker')
    code = code.replace(b'UB500_FILES = None', b'\n'.join(b'# ' + line for line in notice.splitlines()) +
                        b'\nUB500_FILES = ' + repr(blobs).encode('ascii'))
    marker = b'SKIN_ASSETS = None'
    if not assets or code.count(marker) != 1:
        raise ValueError('Missing skin assets or service packaging marker')
    return code.replace(marker, b'SKIN_ASSETS = ' + repr(assets).encode('ascii'))
