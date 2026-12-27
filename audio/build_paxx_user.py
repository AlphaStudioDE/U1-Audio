"""Build the U1 Audio desktop installer for standalone or Paxx installations."""
import argparse
import base64
import gzip
import hashlib
from build_service import PackageZip, service_bytes
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import textwrap
from zipfile import ZIP_DEFLATED, ZipFile

from paxx_addon import VERSION


SETUP = """#!/bin/sh
set -eu
test -x /usr/local/bin/extended-pkg || {
    echo 'Paxx Extended Firmware with extended-pkg is required.' >&2
    exit 1
}
exec /usr/bin/python3 - @ACTION@ <<'U1_AUDIO_INSTALL'
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

init = Path('/etc/init.d/S98u1-audio-standalone')
data = Path('/userdata/u1-audio')
app = data / 'standalone.py'
marker = b'# Managed by U1 Audio Paxx standalone installer'
script = @INIT@
remove = sys.argv[1] == 'remove'


def replace(path, content, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temp = Path(temporary.name)
        try:
            temporary.write(content)
            temporary.close()
            temp.chmod(mode)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def service(action):
    subprocess.run(['/bin/sh', str(init), action], check=True, timeout=10)
    if action == 'stop':
        # Older init scripts returned before the previous listener closed.
        for _ in range(32):
            try:
                with socket.create_connection(('127.0.0.1', 8766), timeout=.25):
                    pass
            except ConnectionRefusedError:
                return
            time.sleep(.25)
        raise OSError('U1 Audio is still listening on port 8766.')


def request(path, port):
    with urllib.request.urlopen('http://127.0.0.1:' + str(port) + path, timeout=2) as response:
        return json.load(response)


if init.is_symlink() or data.is_symlink() or app.is_symlink():
    sys.exit('Unexpected symlink at an installer path.')
if init.exists() and marker not in init.read_bytes().splitlines():
    sys.exit('The service path is already occupied by a different installation.')
try:
    state = request('/printer/objects/query?print_stats=state', 7125)['result']['status']['print_stats']['state']
except (OSError, ValueError, KeyError):
    sys.exit('Cannot confirm idle printer status through Moonraker.')
if state not in ('standby', 'complete', 'cancelled', 'error'):
    sys.exit('Wait for the print to finish before installing or removing U1 Audio.')
if not os.access(init.parent, os.W_OK):
    sys.exit('The firmware init directory is read-only. No firmware mount was changed.')
if remove:
    if init.exists():
        service('stop')
        init.unlink()
        app.unlink(missing_ok=True)
    print('U1 Audio standalone removed. Settings and sounds were kept.')
    sys.exit(0)

if Path('/etc/init.d/S98u1-audio').exists():
    sys.exit('An integrated U1 Audio installation is present. Use its own updater.')
if not os.access('/usr/bin/ffmpeg', os.X_OK):
    sys.exit('FFmpeg is missing on this firmware.')

payload = gzip.decompress(base64.b64decode(b'''
@PAYLOAD@
'''))
if hashlib.sha256(payload).hexdigest() != '@SHA256@':
    sys.exit('The installer payload is damaged.')
compile(payload, str(app), 'exec')
old_init = init.read_bytes() if init.exists() else None
old_app = app.read_bytes() if app.exists() else None
if old_init is None:
    try:
        with socket.create_connection(('127.0.0.1', 8766), timeout=1):
            pass
    except OSError:
        pass
    else:
        sys.exit('Port 8766 is already in use.')
data.mkdir(mode=0o700, exist_ok=True)
if old_init is not None:
    service('stop')
try:
    replace(init, script, 0o755)
    replace(app, payload, 0o755)
    service('start')
    for _ in range(20):
        try:
            status = request('/state', 8766)
            if isinstance(status, dict) and status.get('version') == '@VERSION@' and 'speaker' in status:
                break
        except (OSError, ValueError):
            pass
        time.sleep(.25)
    else:
        raise OSError('U1 Audio @VERSION@ did not answer on port 8766.')
except Exception:
    if init.exists():
        service('stop')
    for path, previous in ((app, old_app), (init, old_init)):
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            replace(path, previous, 0o755)
    if old_init is not None:
        service('start')
    raise
print('U1 Audio is installed and responding.')
U1_AUDIO_INSTALL
"""


POWERSHELL = r"""$ErrorActionPreference = 'Stop'
$address = Read-Host 'IPv4 address shown on the printer'
$ip = $null
if ($address -notmatch '^([0-9]{1,3}.){3}[0-9]{1,3}$' -or
    -not [Net.IPAddress]::TryParse($address, [ref]$ip) -or
    $ip.ToString() -ne $address) {
    throw 'Enter the printer IPv4 address in dotted decimal form.'
}
$ssh = (Get-Command ssh.exe -CommandType Application).Source
$action = Read-Host 'Enter I to install/update or R to remove'
if ($action -eq 'I') { $action = 'install' }
elseif ($action -eq 'R') { $action = 'remove' }
else { throw 'No action selected.' }
Write-Host 'Authenticate to your printer. If asked about a new SSH host key, verify it before accepting.'
$payload = [IO.File]::ReadAllText((Join-Path $env:U1_AUDIO_SETUP_DIR 'setup.sh'))
$remote = 'tr -d ' + [char]39 + '\015' + [char]39 + ' | /bin/sh'
$payload.Replace('@ACTION@', $action) | & $ssh -T -o ConnectTimeout=8 -o StrictHostKeyChecking=ask ('root@' + $address) $remote
if ($LASTEXITCODE -ne 0) { throw ('Printer setup failed (exit ' + $LASTEXITCODE + ').') }
if ($action -eq 'install') { Start-Process ('http://' + $address + ':8766/') }
"""


def build(source, target, standalone=False):
    code = service_bytes(source)
    init = (source / 'S98u1-audio').read_text(encoding='utf-8')
    init = init.replace('set -eu', '# Managed by U1 Audio Paxx standalone installer\nset -eu')
    init = init.replace('/usr/share/fluid/u1-audio.py', '/userdata/u1-audio/standalone.py')
    init = init.replace('u1-audio.pid', 'u1-audio-standalone.pid')
    init = init.replace('--fluidd-root /home/lava/fluidd', '')
    setup = SETUP.replace('@INIT@', repr(init.encode())).replace('@VERSION@', VERSION)
    if standalone:
        start = setup.index('test -x /usr/local/bin/extended-pkg')
        end = setup.index('exec /usr/bin/python3', start)
        setup = setup[:start] + """test -d /home/lava && grep -qs ' /userdata ' /proc/mounts || {
    echo 'Expected Snapmaker U1 layout with mounted user storage.' >&2
    exit 1
}
""" + setup[end:]
    else:
        setup = setup.replace('exec /usr/bin/python3 - @ACTION@', """grep -qs ' /userdata ' /proc/mounts || {
    echo 'U1 Audio needs mounted user storage.' >&2
    exit 1
}
exec /usr/bin/python3 - @ACTION@""")
    setup = setup.replace('@PAYLOAD@', '\n'.join(textwrap.wrap(
        base64.b64encode(gzip.compress(code, mtime=0)).decode(), 76)))
    setup = setup.replace('@SHA256@', hashlib.sha256(code).hexdigest())
    readme = """U1 Audio for an existing Paxx Extended Firmware installation

1. Unzip all files on a Windows PC with the OpenSSH client.
2. If SSH is off, enable it in the printer's Root Access menu or in Paxx Firmware Config.
3. Double-click U1-Audio-Setup.cmd. Enter the printer's IPv4 address, choose I,
   and authenticate as root when prompted. Verify the printer host key on first use.
4. The installer opens the Audio panel at http://PRINTER_IP:8766/.
5. To remove the service, run setup again and choose R.

Setup uses SSH internally. It does not flash firmware. It adds one boot service
to the writable init directory and stores the app and user data in /userdata/u1-audio.
Removal preserves user sounds and settings. Do not run setup during a print.
If a firmware update replaces the boot service, run setup again.
If desired, turn SSH back off after verifying the panel.
"""
    with PackageZip(target, 'w', ZIP_DEFLATED) as archive:
        command = ' '.join(line.strip() if line.rstrip().endswith('-or') else line.strip() + ';'
                           for line in POWERSHELL.splitlines())
        command = command.replace('{;', '{').replace('; }', ' }').replace('}; elseif', '} elseif').replace('}; else', '} else')
        archive.writestr('U1-Audio-Setup.cmd', '@echo off\r\nsetlocal\r\n'
                         'set "U1_AUDIO_SETUP_DIR=%~dp0"\r\n'
                         f'powershell.exe -NoProfile -Command "{command}"\r\npause\r\n')
        archive.writestr('setup.sh', setup)
        archive.writestr('README.txt', readme.replace('an existing Paxx Extended Firmware installation', 'Snapmaker U1 with root SSH') if standalone else readme)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    parser.add_argument('--standalone', action='store_true', help='Build the firmware-independent SSH installer')
    gui = parser.add_mutually_exclusive_group()
    gui.add_argument('--exe', action='store_true', help='Also build a Windows GUI with PyInstaller')
    gui.add_argument('--linux', action='store_true', help='Also build a Linux x86-64 GUI with PyInstaller')
    gui.add_argument('--macos', action='store_true', help='Build a macOS application bundle')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parent
    prefix = 'U1-Audio-SSH' if args.standalone else 'Paxx12-U1-Audio'
    package = args.out / f'{prefix}-{VERSION}-Windows-Setup.zip'
    build(source, package, args.standalone)
    if args.exe or args.linux or args.macos:
        import platform
        if args.linux and (sys.platform != 'linux' or platform.machine() != 'x86_64'):
            parser.error('--linux requires a Linux x86-64 build host')
        icon = source / ('paxx-speaker.png' if args.linux else 'paxx-speaker.ico')
        name = f'{prefix}-{VERSION}-Setup'
        platform_flags = ['--windowed', '--icon', str(icon)]
        if args.macos:
            if sys.platform != 'darwin':
                parser.error('--macos requires a macOS build host')
            icon = source / 'paxx-speaker.png'
            platform_flags = ['--windowed', '--icon', str(source / 'u1-audio.icns'),
                              '--osx-bundle-identifier', 'de.alphastudio.u1audio.setup']
        if args.linux:
            name += '-Linux-x86_64'
            platform_flags = []
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            with ZipFile(package) as archive:
                (work / 'setup.sh').write_bytes(archive.read('setup.sh'))
            subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onedir' if args.macos else '--onefile', *platform_flags,
                            '--name', name, '--distpath', str(args.out.resolve()),
                            '--workpath', str(work / 'build'), '--specpath', str(work),
                            '--add-data', f'{icon}:.',
                            '--add-data', f'{work / "setup.sh"}:.', str(source / 'paxx_setup_gui.py')],
                           check=True)
        if args.linux:
            with tarfile.open(args.out / f'{name}.tar.gz', 'w:gz') as archive:
                archive.add(args.out / name, arcname=name)
