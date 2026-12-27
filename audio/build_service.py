"""Build the single-file service used by every distribution."""
import ast
import base64
import gzip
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
    marker = b'SKIN_ASSETS = None'
    if not assets or code.count(marker) != 1:
        raise ValueError('Missing skin assets or service packaging marker')
    return code.replace(marker, b'SKIN_ASSETS = ' + repr(assets).encode('ascii'))
