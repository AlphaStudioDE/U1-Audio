"""Build the single-file service used by every distribution."""
import base64
import gzip
from pathlib import Path


def service_bytes(source: Path) -> bytes:
    code = (source / 'u1-audio.py').read_bytes().replace(b'\r\n', b'\n')
    assets = {p.name: base64.b85encode(gzip.compress(p.read_bytes().replace(b'\r\n', b'\n'), compresslevel=9, mtime=0))
              for p in sorted((source / 'skins').iterdir()) if p.is_file()}
    marker = b'SKIN_ASSETS = None'
    if not assets or code.count(marker) != 1:
        raise ValueError('Missing skin assets or service packaging marker')
    return code.replace(marker, b'SKIN_ASSETS = ' + repr(assets).encode('ascii'))
