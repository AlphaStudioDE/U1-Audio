#!/usr/bin/python3
"""Local print chimes and internet radio for the Snapmaker U1."""
import argparse
import asyncio
import base64
import errno
from functools import lru_cache
import gzip
import hashlib
import io
import os
import shutil
import stat
import tempfile
import http.client
import ipaddress
import json
import logging
import math
from pathlib import Path
import re
import select
import signal
import socket
import struct
import subprocess
import tarfile
import threading
import time
import urllib.request
from urllib.parse import unquote, urlencode, urljoin, urlsplit
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = '2.0.1'
VOLUMES = ('volume', 'radio_volume', 'music_volume')
QUIET_LIMIT = 5

SKIN_ASSETS = None  # Populated by build_service.py in standalone packages.
SKIN_FILES = frozenset({'console.js', 'labels.js', 'meter.js', 'instruments.js', 'spatial.js', 'circuit.js', 'three.min.js', 'THREE-LICENSE.txt'})


def skin_asset(name, compressed=False):
    if name not in SKIN_FILES:
        return None
    if SKIN_ASSETS is None:
        try:
            raw = (Path(__file__).with_name('skins') / name).read_bytes()
            return gzip.compress(raw, compresslevel=3, mtime=0) if compressed else raw
        except FileNotFoundError:
            return None
    data = base64.b85decode(SKIN_ASSETS[name])
    return data if compressed else gzip.decompress(data)


@lru_cache(maxsize=1)
def compressed_panel():
    return gzip.compress(WEB.encode('utf8'), compresslevel=3, mtime=0)


EVENTS = ('start', 'complete', 'pause', 'error')
OPTIONAL_CUES = ('reminder', 'cooled')
PAUSE_DELAY = 120
FLUIDD_SHORTCUT_TAG = b'<script defer src="./u1-audio-shortcut.js"></script>'
FLUIDD_SHORTCUT_SCRIPTS = re.compile(
    rb"""<script\b[^>]*\s+src\s*=\s*(["'])(?:\./|/)?u1-audio-(?:shortcut|icon)\.js"""
    rb"""(?:[?#][^"']*)?\1[^>]*>\s*</script\s*>(?:\r?\n)?""", re.I)
FLUIDD_SHORTCUT = b"""(() => {
  const host = location.hostname;
  if (location.protocol !== 'http:' || !/^([0-9]{1,3}[.]){3}[0-9]{1,3}$/.test(host)) return;
  if (window.u1AudioShortcutLoaded) return;
  window.u1AudioShortcutLoaded = true;
  const url = new URL('http://' + host + ':8766/');
  const link = document.createElement('a');
  link.id = 'u1-audio-shortcut';
  link.href = url.href;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.textContent = 'U1 Audio';
  let available = false;
  function place() {
    if (!available) { link.remove(); return; }
    const bar = document.querySelector('.v-app-bar .v-toolbar__content');
    const parent = bar || document.body;
    if (link.parentNode === parent) return;
    link.className = bar ? 'v-btn v-btn--text v-size--small' : '';
    link.style.cssText = bar ? 'margin:0 6px;white-space:nowrap' :
      'position:fixed;right:12px;bottom:12px;z-index:1000;padding:8px 12px;border-radius:8px;background:#283840;color:white';
    parent.append(link);
  }
  new MutationObserver(place).observe(document.body, {childList:true,subtree:true});
  function probe() {
    const image = new Image();
    image.onload = () => { available = true; place(); };
    image.onerror = () => { available = false; place(); };
    image.src = new URL('fluidd-health.svg', url).href + '?t=' + Date.now();
  }
  probe();
  setInterval(probe, 15000);
})();"""


def sync_fluidd_shortcut(root, remove=False):
    # Bespok3D switches this symlink when installing a new Fluidd package.
    # Keep temporary files and replacements inside the same generation.
    target = root.resolve()
    index = target / 'index.html'
    asset = target / 'u1-audio-shortcut.js'
    if index.is_symlink() or asset.is_symlink() or not index.is_file():
        return False
    original = index.read_bytes()
    if not remove and not re.search(rb'<title[^>]*>[^<]*fluidd', original, re.I):
        return False
    updated = FLUIDD_SHORTCUT_SCRIPTS.sub(b'', original)
    if not remove:
        if not re.search(rb'</body\s*>', updated, re.I):
            return False
        updated = re.sub(rb'</body\s*>', lambda m: FLUIDD_SHORTCUT_TAG + b'\n' + m[0],
                         updated, count=1, flags=re.I)
    files = [(index, updated)] if updated != original else []
    if not remove and (not asset.exists() or asset.read_bytes() != FLUIDD_SHORTCUT):
        files.insert(0, (asset, FLUIDD_SHORTCUT))
    for path, content in files:
        metadata = path.stat() if path.exists() else index.stat()
        fd, temporary = tempfile.mkstemp(prefix='.u1-audio-', dir=target)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
            if hasattr(os, 'chown') and os.geteuid() == 0:
                os.chown(temporary, metadata.st_uid, metadata.st_gid)
            os.chmod(temporary, stat.S_IMODE(metadata.st_mode))
            if root.resolve() != target or (path == index and index.read_bytes() != original):
                return False
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    if remove and asset.is_file() and asset.read_bytes() == FLUIDD_SHORTCUT:
        asset.unlink()
    return True
MELODIES = {
    'rise': (523, 659, 784),
    'finish': (523, 659, 784, 1047),
    'double': (740, 740),
    'alarm': (880, 587, 880),
    'call': (587, 440, 587),
    'drops': (784, 659, 523),
}
STATIONS = {
    '357': ('Radio 357', 'https://stream.radio357.pl', 'mp3'),
    'rns': ('Radio Nowy Świat', 'https://stream.rcs.revma.com/ypqt40u0x1zuv', 'mp3'),
    'fip': ('FIP (FR)', 'https://icecast.radiofrance.fr/fip-midfi.mp3', 'mp3'),
    'swiss': ('Radio Swiss Jazz (CH)', 'https://stream.srg-ssr.ch/m/rsj/mp3_128', 'mp3'),
    'kexp': ('KEXP (US)', 'https://kexp.streamguys1.com/kexp64.aac', 'aac'),
}
DEFAULTS = dict(zip(EVENTS, MELODIES), reminder='off', cooled='off', bed_threshold=35)
SOUNDS_DIR = Path('/userdata/u1-audio/sounds')
OBJECTS = 'http://127.0.0.1:7125/printer/objects/'
QUERY = OBJECTS + 'query?print_stats&webhooks=state&virtual_sdcard=progress&heater_bed=temperature,target'
CATALOG_SERVERS = ('de1.api.radio-browser.info', 'nl1.api.radio-browser.info')
PAGE_SIZE = 16
RADIO_AGENT = 'Snapmaker-U1-Fluid-Audio/1.0'
UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
UNAVAILABLE_STREAMS = {
    ('68df3c3b-d0e5-4290-8a5e-364a33e2d334', 'https://stream.zeno.fm/jqhhzffjynbuv'),
    ('dba1b7bc-6b92-409c-a543-8b42eec25636', 'https://streaming.shoutcast.com/100-hip-hop-and-rnb-fm'),
    ('3998f9ae-ed80-4319-8109-0acb29efb256', 'https://playerservices.streamtheworld.com/api/livestream-redirect/BHFMAAC.aac'),
}


def radio_art(item):
    art = {}
    for key in ('favicon', 'homepage'):
        url = item.get(key)
        if not isinstance(url, str) or not url or len(url) > 2048:
            continue
        try:
            address = stream_address(url)
        except ValueError:
            continue
        if address.port not in (None, 80, 443) or '.' not in address.hostname:
            continue
        art[key] = 'https://' + address.hostname + (address.path + ('?' + address.query if address.query else '') if key == 'favicon' else '/')
    return art


def catalog_station(item):
    key, name, url, codec = (item.get(k) for k in ('id', 'name', 'url', 'codec'))
    if not all(isinstance(value, str) for value in (key, name, url, codec)):
        return None
    if not UUID.fullmatch(key) or not name.strip() or len(url) > 2048 or codec not in ('mp3', 'aac'):
        return None
    if (key, url) in UNAVAILABLE_STREAMS:
        return None
    try:
        stream_address(url)
    except ValueError:
        return None
    name = ''.join(char for char in name if char.isprintable()).strip()[:90]
    return {'id': key, 'name': name, 'url': url, 'codec': codec, **radio_art(item)} if name else None


def catalog_page(mode, query, offset, limit=PAGE_SIZE):
    if mode == 'countries':
        limit = 300
    params = {'hidebroken': 'true', 'order': 'clickcount', 'reverse': 'true',
              'limit': limit + 1, 'offset': offset}
    path = 'stations/search'
    if mode == 'countries':
        path = 'countries'
        params.update(order='stationcount')
    elif mode == 'world':
        params.update(order='random', reverse='false')
    elif mode == 'country':
        params['countrycode'] = query
    else:
        params['name'] = query
    options = urlencode(params)
    for host in CATALOG_SERVERS:
        try:
            request = urllib.request.Request(f'https://{host}/json/{path}?{options}',
                                             headers={'User-Agent': RADIO_AGENT})
            with urllib.request.urlopen(request, timeout=4) as response:
                raw = json.loads(response.read(max(128, 6 * limit) * 1024 + 1))
            if not isinstance(raw, list) or len(raw) > limit + 1:
                raise ValueError('Unexpected catalogue response')
            items = []
            for item in raw[:limit]:
                if not isinstance(item, dict):
                    continue
                if mode == 'countries':
                    key, name = item.get('iso_3166_1'), item.get('name')
                    if isinstance(key, str) and re.fullmatch(r'[A-Z]{2}', key) and isinstance(name, str) and name:
                        items.append({'id': key, 'name': name[:90]})
                elif item.get('hls') == 0:
                    codec = {'MP3': 'mp3', 'AAC': 'aac', 'AAC+': 'aac'}.get(item.get('codec'))
                    row = catalog_station({'id': item.get('stationuuid'), 'name': item.get('name'),
                                           'url': item.get('url_resolved'), 'codec': codec, **radio_art(item)})
                    if row and not any(entry['id'] == row['id'] for entry in items):
                        if mode == 'world':
                            iso = item.get('countrycode')
                            if isinstance(iso, str) and re.fullmatch('[A-Z]{2}', iso):
                                row['countrycode'] = iso
                        items.append(row)
            return items, len(raw) > limit
        except (OSError, ValueError, TypeError):
            continue
    raise OSError('Radio catalogue unavailable')


def stream_address(url):
    if not isinstance(url, str):
        raise ValueError('Invalid stream address')
    address = urlsplit(url)
    if (address.scheme not in ('http', 'https') or not address.hostname or
            address.username is not None or address.password is not None or
            address.port == 0 or any(ord(char) < 33 for char in url)):
        raise ValueError('Invalid stream address')
    return address


def connect_public(address, timeout, source_address=None):
    host, port = address
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for family, socktype, protocol, _, target in records:
        ip = ipaddress.ip_address(target[0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or
                (isinstance(ip, ipaddress.IPv6Address) and
                 (ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
            continue
        sock = socket.socket(family, socktype, protocol)
        try:
            sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(target)
            return sock
        except OSError:
            sock.close()
    raise OSError('No reachable public stream address')


class RadioResponse(http.client.HTTPResponse):
    def _read_status(self):
        # The standard parser closes the stream on an ICY status line.
        line = self.fp.readline(65537)
        if len(line) > 65536:
            raise http.client.LineTooLong('status line')
        if not line:
            raise http.client.RemoteDisconnected('Server sent no HTTP status')
        if line.rstrip(b'\r\n') == b'ICY 200 OK':
            return 'HTTP/1.0', 200, 'OK'
        fields = line.decode('iso-8859-1').split(None, 2)
        if len(fields) < 2 or not fields[0].startswith('HTTP/') or not re.fullmatch(r'[1-9][0-9]{2}', fields[1]):
            raise http.client.BadStatusLine(line)
        version, status, *reason = fields
        return version, int(status), reason[0] if reason else ''


def relay_stream(url, pipe, cancel, byte_offset=0):
    # Resolve and pin the address at connect time for each redirect. FFmpeg
    # receives audio on stdin and has no network protocol enabled for this input.
    try:
        for _ in range(8):
            if cancel.is_set():
                return
            address = stream_address(url)
            kind = http.client.HTTPSConnection if address.scheme == 'https' else http.client.HTTPConnection
            connection = kind(address.hostname, address.port, timeout=5)
            connection._create_connection = connect_public
            connection.response_class = RadioResponse
            try:
                resource = address.path or '/'
                if address.query:
                    resource += '?' + address.query
                headers={'User-Agent': RADIO_AGENT}
                if byte_offset:
                    headers['Range']=f'bytes={byte_offset}-'
                connection.request('GET', resource, headers=headers)
                with connection.getresponse() as response:
                    if response.status in (301, 302, 303, 307, 308):
                        location = response.getheader('Location')
                        if not location:
                            return
                        url = urljoin(url, location)
                        continue
                    if response.status!=200 and not (byte_offset and response.status==206):
                        logging.warning('Radio stream at %s returned HTTP %d', address.hostname, response.status)
                        return
                    remaining=byte_offset if response.status==200 else 0
                    while remaining and not cancel.is_set():
                        skipped=response.read1(min(65536,remaining))
                        if not skipped:
                            return
                        remaining-=len(skipped)
                    while not cancel.is_set():
                        chunk = response.read1(8192)
                        if not chunk:
                            return
                        pipe.write(chunk)
                        pipe.flush()
                    return
            finally:
                connection.close()
    except (OSError, ValueError, http.client.HTTPException) as error:
        if not cancel.is_set() and not isinstance(error, BrokenPipeError):
            logging.warning('Radio relay failed (%s)', type(error).__name__)
    finally:
        try:
            pipe.close()
        except OSError:
            pass


def moonraker_state(previous, pods=None, details=None):
    if pods: pods.remaining=None
    try:
        with urllib.request.urlopen(QUERY, timeout=0.65) as response:
            status = json.load(response)['result']['status']
        stats=status['print_stats']
        progress=(status.get('virtual_sdcard') or {}).get('progress') or 0
        state, klipper = stats['state'], status['webhooks']['state']
        if not isinstance(state, str) or not isinstance(klipper, str):
            return None
        duration = stats.get('print_duration')
        if (pods and state=='printing' and isinstance(progress,(float,int)) and
                0<progress<1 and isinstance(duration,(float,int)) and duration>0):
            estimate = duration*(1-progress)/progress
            if math.isfinite(estimate):
                pods.remaining=int(estimate)
        if details is not None:
            details.update(status)
        return state, klipper
    except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
        pass
    try:
        with urllib.request.urlopen('http://127.0.0.1:7125/server/info', timeout=0.65) as response:
            klipper = json.load(response)['result']['klippy_state']
        if klipper == 'shutdown':
            return (previous[0] if previous else 'standby'), klipper
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        pass
    return None


class PrinterEvents:
    """Bridge brief poll gaps but never replay old transitions after a long outage."""
    def __init__(self):
        self.previous = None
        self.last_seen = 0

    def update(self, current, now):
        if now - self.last_seen > 10:
            self.previous = None
        if not current:
            return None
        event = print_event(self.previous, current)
        self.previous = current
        self.last_seen = now
        return event


def print_event(before, after):
    if not before:
        return None
    old, old_klipper = before
    state, klipper = after
    if klipper == 'shutdown':
        return 'error' if old_klipper != klipper and old != 'error' else None
    if state == old:
        return None
    if state == 'error' and old_klipper != 'shutdown':
        return 'error'
    if state == 'printing' and old != 'paused':
        return 'start'
    return {'complete': 'complete', 'paused': 'pause'}.get(state)


def finite_number(value):
    return type(value) in (float, int) and -1e9 < value < 1e9


class WorkshopCues:
    """Keep timers in RAM. An observation can arm a cue, a saved snapshot cannot."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.last_seen = None
        self.temperature = self.remind_at = None
        self.printing = self.hot = self.cooling = False
        self.cooling_target = None
        self.job = ''
        self.below = 0

    def setting_changed(self, key, value):
        if key == 'reminder' and value == 'off':
            self.remind_at = None
        if key == 'bed_threshold':
            # Editing a threshold must never generate an immediate chime.
            if self.temperature is None or self.temperature <= value:
                self.hot = self.cooling = False
            self.below = 0
        if key == 'cooled' and value == 'off':
            self.hot = self.cooling = False
            self.below = 0

    def snapshot(self):
        return dict(bed_temperature=self.temperature, cooling=self.cooling,
                    reminder_seconds=None if self.remind_at is None else
                    max(0, math.ceil(self.remind_at - time.monotonic())))

    def observe(self, current, details, now, settings, busy=False):
        if self.last_seen is not None and now - self.last_seen > 10:
            self.reset()
        if not current:
            self.temperature = None
            self.below = 0
            return
        state, klipper = current
        if klipper != 'ready' or state not in ('printing', 'paused', 'complete', 'standby'):
            self.reset()
            return
        stats = details.get('print_stats') or {}
        filename = stats.get('filename') or ''
        if self.job and filename and filename != self.job:
            self.reset()
        if filename:
            self.job = filename
        self.last_seen = now
        bed = details.get('heater_bed')
        temp, target = (bed.get('temperature'), bed.get('target')) if isinstance(bed, dict) else (None, None)
        self.temperature = round(temp, 1) if finite_number(temp) and 0 < temp < 200 else None
        threshold = settings['bed_threshold']
        above = self.temperature is not None and temp > threshold
        if state != 'paused':
            self.remind_at = None
        if state in ('printing', 'paused'):
            if self.cooling:
                self.hot = self.cooling = False
            self.below = 0
            if settings['cooled'] != 'off' and above:
                self.hot = True
            if state == 'printing':
                self.printing = True
                return
            reason = str(stats.get('pause_reason', '')).strip().lower()
            if settings['reminder'] == 'off' or reason in ('user', 'manual'):
                self.remind_at = None
            elif self.printing:
                self.remind_at = now + PAUSE_DELAY
            self.printing = False
            if self.remind_at is not None and now >= self.remind_at and not busy:
                self.remind_at = None
                return 'reminder'
            return
        if state == 'complete' and self.hot and settings['cooled'] != 'off':
            self.cooling, self.cooling_target = True, None
        self.hot = self.printing = False
        if not self.cooling:
            return
        if not finite_number(target) or target < 0:
            self.below = 0
            return
        if self.cooling_target is not None and target > self.cooling_target:
            self.cooling = False
            return
        self.cooling_target = target
        if target:
            self.below = 0
            return
        # A single bad reading must not announce that the bed has cooled.
        self.below = self.below + 1 if self.temperature is not None and not above else 0
        if self.below >= 2 and not busy:
            self.cooling = False
            return 'cooled'


def alsa_text(path):
    try:
        return path.read_text(errors='replace').strip()
    except OSError:
        return ''


def usb_endpoints(direction, root=Path('/proc/asound'), sound=Path('/sys/class/sound')):
    devices = []
    for card in sorted(root.glob('card[0-9]*')):
        if not re.fullmatch(r'card[0-9]+', card.name) or not (card / 'usbid').is_file():
            continue
        vidpid = alsa_text(card / 'usbid')
        path = (sound / card.name).resolve()
        usb = next((p for p in path.parents if (p / 'idVendor').is_file()), None)
        serial = alsa_text(usb / 'serial') if usb else ''
        location = ''
        if usb:
            # Drop the dynamic USB bus number, retain the controller and hub port chain.
            bus = next((p for p in usb.parents if re.fullmatch(r'usb[0-9]+', p.name)), None)
            if bus:
                location = str(bus.parent) + '/' + alsa_text(usb / 'devpath')
        model = alsa_text(usb / 'product') if usb else ''
        maker = alsa_text(usb / 'manufacturer') if usb else ''
        label = ' '.join(x for x in (maker if maker.lower() not in model.lower() else '', model) if x)
        for pcm in sorted(card.glob(f'pcm*{direction}')):
            match = re.fullmatch(rf'pcm([0-9]+){direction}', pcm.name)
            if not match:
                continue
            identity = json.dumps([vidpid, serial or location, direction, match[1]])
            key = hashlib.sha256(identity.encode()).hexdigest() if vidpid and (serial or location) else ''
            port_key = hashlib.sha256(json.dumps([vidpid, location, direction, match[1]]).encode()).hexdigest() if location else ''
            devices.append(dict(id=key, port_id=port_key, name=label or alsa_text(card / 'id') or vidpid or 'USB',
                                pcm=f'plughw:{card.name[4:]},{match[1]}', port=location.rsplit('/',1)[-1],
                                device=int(match[1])))
    ids = [row['id'] for row in devices]
    for row in devices:
        if ids.count(row['id']) > 1:
            row['id'] = row['port_id']
    return devices


def usb_pcm_devices(direction, root=Path('/proc/asound')):
    return (row['pcm'] for row in usb_endpoints(direction, root))


def resolve_endpoint(devices, selected):
    if not selected:
        return next(iter(devices), None)
    matches = [d for d in devices if selected in (d['id'], d.get('port_id'))]
    return matches[0] if len(matches) == 1 else None


def usb_pcm(root=Path('/proc/asound')):
    return next(usb_pcm_devices('p', root), None)


UB500_FILES = None


def install_ub500_files(directory):
    """Populate missing Realtek files without ever replacing a local file."""
    if directory.is_symlink():
        raise OSError('Refusing symlinked firmware directory')
    for name in ('rtl8761bu_config.bin', 'rtl8761bu_fw.bin'):
        dest = directory / name
        if any((directory / (name + suffix)).is_file() and
               (directory / (name + suffix)).stat().st_size
               for suffix in ('', '.xz', '.zst')):
            continue
        if dest.exists() or dest.is_symlink() or not UB500_FILES:
            raise OSError('Cannot provision ' + name)
        digest, encoded = UB500_FILES[name]
        data = base64.b85decode(encoded)
        if hashlib.sha256(data).hexdigest() != digest:
            raise OSError('Invalid packaged firmware: ' + name)
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as tmp:
            stage = Path(tmp.name)
            try:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                stage.chmod(0o644)
                os.link(stage, dest)
            finally:
                tmp.close()
                stage.unlink()
        logging.info('Installed missing UB500 file %s', name)


def recover_ub500(usb=Path('/sys/bus/usb'), firmware=Path('/lib/firmware/rtl_bt'), seen=None):
    driver = usb / 'drivers/btusb'
    present = set()
    for device in (usb / 'devices').glob('*-*'):
        if ':' in device.name or not (device / 'idVendor').is_file():
            continue
        if ((device / 'idVendor').read_text().strip(), (device / 'idProduct').read_text().strip()) != ('2357', '0604'):
            continue
        interface = device.name + ':1.0'
        if not (driver / interface).exists():
            continue
        if seen is not None:
            key = (device.name, (device / 'devnum').read_text().strip())
            present.add(key)
            if key in seen:
                continue
            seen.add(key)
        try:
            install_ub500_files(firmware)
        except (OSError, ValueError):
            logging.exception('UB500 firmware unavailable in %s', firmware)
            continue
        controllers = (driver / interface / 'bluetooth').glob('hci*/address')
        if any(path.read_text().strip() not in ('', '00:00:00:00:00:00') for path in controllers):
            continue
        (driver / 'unbind').write_text(interface)
        try:
            time.sleep(2)
        finally:
            (driver / 'bind').write_text(interface)
        logging.info('Requested UB500 firmware reload for %s', interface)
    if seen is not None:
        seen.intersection_update(present)


def watch_ub500(stop):
    seen = set()
    while not stop.is_set():
        try:
            recover_ub500(seen=seen)
        except FileNotFoundError:
            pass  # Hot unplug while reading sysfs.
        except OSError:
            logging.exception('UB500 recovery unavailable')
        stop.wait(5)


class BluetoothOutput:
    SINK = '0000110b-0000-1000-8000-00805f9b34fb'
    ADDRESS = r'[0-9A-F]{2}(?::[0-9A-F]{2}){5}'

    def __init__(self):
        self.lock = threading.Lock()
        self.address = None
        self.name = None
        self.selection_epoch = 0
        self.daemon = None

    def pcm(self):
        return f'bluealsa:DEV={self.address},PROFILE=a2dp' if self.address else usb_pcm()

    async def operate(self, action, address=None):
        try:
            from dbus_next import BusType, Message, MessageType, Variant
            from dbus_next.aio import MessageBus
        except ImportError as exc:
            raise OSError('Bluetooth requires dbus-next on the printer') from exc
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()

        async def call(path, interface, method, signature='', body=None, destination='org.bluez'):
            reply = await asyncio.wait_for(bus.call(Message(
                destination=destination, path=path, interface=interface,
                member=method, signature=signature, body=body or [])), 25)
            if reply.message_type == MessageType.ERROR:
                raise ValueError(reply.error_name)
            return reply.body

        async def objects():
            return (await call('/', 'org.freedesktop.DBus.ObjectManager', 'GetManagedObjects'))[0]

        try:
            return await self.bluez_action(action, address, bus, call, objects, Variant)
        finally:
            bus.disconnect()

    async def bluez_action(self, action, address, bus, call, objects, variant):
        adapter_if, device_if = 'org.bluez.Adapter1', 'org.bluez.Device1'
        managed = await objects()
        adapter = next((path for path, interfaces in sorted(managed.items()) if adapter_if in interfaces), None)
        if not adapter:
            return {'available': False, 'devices': []}
        if action == 'reconnect':
            for path, interfaces in managed.items():
                props = interfaces.get(device_if, {})
                if props.get('Address') and props['Address'].value == address and props.get('Paired') and props['Paired'].value:
                    adapter = path.rsplit('/', 1)[0]
                    break
        if action in ('scan', 'reconnect'):
            if not managed[adapter][adapter_if]['Powered'].value:
                await call(adapter, 'org.freedesktop.DBus.Properties', 'Set', 'ssv',
                           [adapter_if, 'Powered', variant('b', True)])
        if action == 'scan':
            await call(adapter, adapter_if, 'SetDiscoveryFilter', 'a{sv}',
                       [{'Transport': variant('s', 'bredr')}])
            await call(adapter, adapter_if, 'StartDiscovery')
            try:
                await asyncio.sleep(5)
                managed = await objects()
            finally:
                await call(adapter, adapter_if, 'StopDiscovery')
        devices = []
        for path, interfaces in managed.items():
            props = {key: value.value for key, value in interfaces.get(device_if, {}).items()}
            mac = props.get('Address', '')
            audio_class = props.get('Class', 0) & 0x1f00 == 0x0400
            if (path.startswith(adapter + '/') and re.fullmatch(self.ADDRESS, mac)
                    and (audio_class or self.SINK in props.get('UUIDs', []))):
                devices.append(dict(path=path, address=mac, name=props.get('Alias', mac),
                                    paired=props.get('Paired', False), connected=props.get('Connected', False)))
        if action in ('pair', 'reconnect'):
            device = next((row for row in devices if row['address'] == address), None)
            if device is None:
                raise ValueError('Bluetooth speaker not found')
            if action == 'reconnect' and not device['paired']:
                raise ValueError('Speaker must be paired manually')
            path = device['path']
            await self.connect_speaker(bus, call, path, device['paired'])
            return {'available': True, 'address': address, 'name': device['name']}
        return {'available': True, 'devices': [
            {key: value for key, value in row.items() if key != 'path'} for row in devices]}

    async def bluealsa_streams(self, call):
        try:
            objects = (await call('/org/bluealsa', 'org.freedesktop.DBus.ObjectManager',
                                  'GetManagedObjects', destination='org.bluealsa'))[0]
        except ValueError as exc:
            if str(exc) not in ('org.freedesktop.DBus.Error.UnknownMethod',
                                'org.freedesktop.DBus.Error.UnknownInterface'):
                raise
            return (await call('/org/bluealsa', 'org.bluealsa.Manager1', 'GetPCMs',
                               destination='org.bluealsa'))[0]
        return {path: interfaces['org.bluealsa.PCM1'] for path, interfaces in objects.items()
                if 'org.bluealsa.PCM1' in interfaces}

    async def connect_speaker(self, bus, call, path, paired):
        from dbus_next import DBusError
        from dbus_next.service import ServiceInterface, method

        wanted = self.SINK

        class Agent(ServiceInterface):
            @method()
            def RequestAuthorization(self, device: 'o'):
                if device != path:
                    raise DBusError('org.bluez.Error.Rejected', 'Unexpected device')

            @method()
            def AuthorizeService(self, device: 'o', uuid: 's'):
                if device != path or uuid.lower() != wanted:
                    raise DBusError('org.bluez.Error.Rejected', 'Unexpected service')

            @method()
            def Cancel(self):
                pass

            @method()
            def Release(self):
                pass

        owner_call = ('/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner', 's',
                      ['org.bluealsa'], 'org.freedesktop.DBus')
        if not (await call(*owner_call))[0]:
            if self.daemon is None or self.daemon.poll() is not None:
                self.daemon = subprocess.Popen(['/usr/bin/bluealsa', '-p', 'a2dp-source'],
                                               stdin=subprocess.DEVNULL)
            for _ in range(20):
                if (await call(*owner_call))[0]:
                    break
                await asyncio.sleep(.1)
            else:
                raise OSError('BlueALSA did not start')
        agent_path = '/org/u1_audio/PairingAgent'
        if not paired:
            bus.export(agent_path, Agent('org.bluez.Agent1'))
            await call('/org/bluez', 'org.bluez.AgentManager1', 'RegisterAgent', 'os',
                       [agent_path, 'NoInputNoOutput'])
            await call(path, 'org.bluez.Device1', 'Pair')
        for attempt in range(12):
            streams = await self.bluealsa_streams(call)
            for props in streams.values():
                if (props.get('Device') and props['Device'].value == path
                        and props.get('Mode') and props['Mode'].value == 'sink'
                        and props.get('Transport') and props['Transport'].value == 'A2DP-source'):
                    return
            if attempt == 0:
                try:
                    await call(path, 'org.bluez.Device1', 'ConnectProfile', 's', [wanted])
                except ValueError:
                    pass
            await asyncio.sleep(.25)
        raise OSError('Bluetooth speaker did not expose an A2DP playback stream')


def usb_input_devices(path=Path('/proc/bus/input/devices'), include_nodes=False):
    try:
        blocks = path.read_text(encoding='utf-8', errors='replace').split('\n\n')
    except OSError:
        return []
    devices = {}
    for block in blocks:
        fields = dict(line.split(': ', 1) for line in block.splitlines() if ': ' in line
                      and not line.startswith('B: '))
        handlers = fields.get('H', '').removeprefix('Handlers=').split()
        node = next((h for h in handlers if re.fullmatch(r'event[0-9]+', h)), None)
        if not fields.get('I', '').startswith('Bus=0003 ') or node is None:
            continue
        bits = dict(line[3:].split('=', 1) for line in block.splitlines() if line.startswith('B: ') and '=' in line)
        keys = int(''.join(word.zfill(16) for word in bits.get('KEY', '').split()) or '0', 16)
        relative = int(bits.get('REL', '0'), 16)
        name = fields.get('N', '').removeprefix('Name=').strip('"')
        if keys & (1 << 30) and keys & (1 << 28):  # KEY_A and KEY_ENTER
            kind = 'keyboard'
        elif keys & (1 << 325):  # BTN_TOOL_FINGER
            kind = 'touchpad'
        elif keys & (((1 << 32) - 1) << 288):  # BTN_JOYSTICK and BTN_GAMEPAD
            kind = 'joystick'
        elif relative & 3 == 3 and keys & (1 << 272):  # REL_X, REL_Y, BTN_LEFT
            kind = 'pointer'
        else:
            continue
        # Multiple HID interfaces can expose the same function on one USB device.
        physical = fields.get('P', '').split('/input', 1)[0]
        device = dict(kind=kind, name=name)
        if include_nodes:
            device['node'] = node
            device['dualsense'] = 'vendor=054c product=0ce6' in fields['I'].lower()
        devices.setdefault((physical, kind), device)
    return list(devices.values())


def usb_microphones(root=Path('/proc/asound')):
    return list(usb_pcm_devices('c', root))


def check_microphone(device, analysis=None):
    """Read a short PCM sample in RAM through ALSA and release the device."""
    import ctypes as c
    import errno

    alsa = c.CDLL('libasound.so.2')
    alsa.snd_pcm_open.argtypes = [c.POINTER(c.c_void_p), c.c_char_p, c.c_int, c.c_int]
    alsa.snd_pcm_set_params.argtypes = [c.c_void_p, c.c_int, c.c_int, c.c_uint,
                                       c.c_uint, c.c_int, c.c_uint]
    alsa.snd_pcm_readi.argtypes = [c.c_void_p, c.c_void_p, c.c_ulong]
    alsa.snd_pcm_readi.restype = c.c_long
    alsa.snd_pcm_close.argtypes = [c.c_void_p]
    alsa.snd_pcm_format_value.argtypes = [c.c_char_p]
    alsa.snd_strerror.argtypes = [c.c_int]
    alsa.snd_strerror.restype = c.c_char_p

    def checked(result):
        if result < 0:
            raise OSError(-result, alsa.snd_strerror(result).decode(errors='replace'))
        return result

    pcm = c.c_void_p()
    capture, nonblocking, interleaved = 1, 1, 3
    rate = 16000
    checked(alsa.snd_pcm_open(c.byref(pcm), device.encode(), capture, nonblocking))
    try:
        checked(alsa.snd_pcm_set_params(pcm, alsa.snd_pcm_format_value(b'S16_LE'),
                                        interleaved, 1, rate, 1, 100000))
        samples = (c.c_int16 * 1024)()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            frames = alsa.snd_pcm_readi(pcm, samples, len(samples))
            if frames == -errno.EAGAIN or frames == 0:
                time.sleep(0.01)
                continue
            checked(frames)
            if analysis is None:
                return {'device': device, 'frames': frames, 'sample_rate': rate}
            if analysis.feed(samples[:frames]):
                return analysis.result()
        raise TimeoutError('No microphone samples received within two seconds')
    finally:
        alsa.snd_pcm_close(pcm)


class FanSpectrum:
    """Reduce 40 mono windows (1.28 s) to six band powers. No PCM leaves this reader."""
    size = 512
    windows = 40
    # 16 kHz / 512 = 31.25 Hz. Omit DC and the bin immediately next to it.
    edges = (2, 4, 8, 16, 32, 64, 256)

    def __init__(self):
        self.pending = []
        self.power = [0.] * (len(self.edges) - 1)
        self.count = self.clipped = 0
        self.hann = [.5 - .5 * math.cos(math.tau * i / self.size) for i in range(self.size)]
        self.order = [int(f'{i:09b}'[::-1], 2) for i in range(self.size)]
        self.roots = [complex(math.cos(t), -math.sin(t))
                      for t in (math.tau*i/self.size for i in range(self.size//2))]

    def feed(self, samples):
        self.pending.extend(samples)
        while len(self.pending) >= self.size:
            window = self.pending[:self.size]
            del self.pending[:self.size]
            self.clipped += sum(abs(v) >= 32760 for v in window)
            mean = sum(window)/self.size
            bins = [(window[i]-mean)*self.hann[i] for i in self.order]
            half = 1
            while half < self.size:
                stride = self.size // (2*half)
                for base in range(0, self.size, 2*half):
                    for j in range(half):
                        k = base+j
                        a, b = bins[k], bins[k+half]*self.roots[j*stride]
                        bins[k], bins[k+half] = a+b, a-b
                half *= 2
            for i, (start, end) in enumerate(zip(self.edges, self.edges[1:])):
                self.power[i] += sum(abs(x)**2 for x in bins[start:end])
            self.count += 1
            if self.count == self.windows:
                self.pending.clear()
                return True
        return False

    def result(self):
        # Two-sided spectrum, periodic Hann mean square 3/8, RMS relative to full scale.
        scale = 2 / (self.windows * (self.size * 32768)**2 * .375)
        def db(power):
            return round(10 * math.log10(max(1e-12, power * scale)), 1)
        level = db(sum(self.power))
        if self.count != self.windows or level < -80 or self.clipped > self.size*self.windows*.001:
            raise ValueError('signal')
        return dict(level=level, bands=[db(p) for p in self.power])


def fan_conditions():
    """Read only active fan channels. Never issue printer control commands."""
    try:
        with urllib.request.urlopen(OBJECTS + 'list', timeout=1) as response:
            names = json.load(response)['result']['objects']
        fans = sorted(n for n in names if n == 'fan' or n.startswith(
            ('fan_generic ', 'heater_fan ', 'controller_fan ', 'temperature_fan ')))
        params = dict(print_stats='state', webhooks='state', **{n: 'speed,rpm' for n in fans})
        with urllib.request.urlopen(OBJECTS + 'query?' + urlencode(params, safe=','), timeout=1) as response:
            status = json.load(response)['result']['status']
        if status['webhooks']['state'] != 'ready' or status['print_stats']['state'] not in (
                'standby', 'cancelled', 'complete'):
            raise ValueError('idle')
        active = {}
        for name in fans:
            speed, rpm = status[name]['speed'], status[name].get('rpm')
            if not finite_number(speed) or not 0 <= speed <= 1:
                raise ValueError('telemetry')
            if rpm is not None and (not finite_number(rpm) or rpm < 0):
                raise ValueError('telemetry')
            if speed or rpm:
                if not speed or rpm == 0:
                    raise ValueError('unstable')
                active[name] = [round(speed, 4), round(rpm) if rpm is not None else None]
        if not active:
            raise ValueError('telemetry')
        return active
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError,
            http.client.HTTPException) as exc:
        raise ValueError('telemetry') from exc


def matching_fans(before, after):
    if before.keys() != after.keys():
        return False
    for name, (speed, rpm) in before.items():
        other, measured = after[name]
        if abs(speed-other) > .020001 or (rpm is None) != (measured is None):
            return False
        if rpm is not None and abs(measured-rpm) > .05*rpm:
            return False
    return True


class FanCheck:
    """One user-initiated test at a time, independent of the playback lock."""
    def __init__(self, data):
        self.path = data / 'fan-reference.json'
        self.lock = threading.Lock()
        self.reference = None
        try:
            ref = json.loads(self.path.read_text(encoding='utf8'))
            if (isinstance(ref, dict) and set(ref) == {'version','input','fans','bands','level'}
                    and ref['version'] == 1 and isinstance(ref['input'], str)
                    and re.fullmatch('[a-f0-9]{64}', ref['input']) and
                    isinstance(ref['fans'], dict) and ref['fans'] and
                    all(isinstance(pair, list) and len(pair) == 2 and finite_number(pair[0])
                        and 0 < pair[0] <= 1 and (pair[1] is None or
                        (finite_number(pair[1]) and pair[1] > 0)) for pair in ref['fans'].values())
                    and isinstance(ref['bands'], list) and len(ref['bands']) == 6 and
                    all(finite_number(p) and -120 <= p <= 5 for p in ref['bands']+[ref['level']])):
                self.reference = ref
        except (OSError, ValueError, KeyError, TypeError):
            pass

    @staticmethod
    def input(audio):
        source = resolve_endpoint(usb_endpoints('c'), audio.settings['audio_in'])
        if not source or not source['id']:
            raise ValueError('input')
        if audio.kind or audio.radio or audio.pending_music or audio.process:
            raise ValueError('idle')
        return source

    def run(self, audio, op):
        if op not in ('reference', 'compare', 'forget'):
            raise ValueError('Invalid fan check')
        if not self.lock.acquire(blocking=False):
            return {'problem': 'busy'}
        try:
            if op == 'forget':
                with audio.lock:
                    self.path.unlink(missing_ok=True)
                    self.reference = None
                return {'reference': None}
            ref = self.reference
            if (op == 'compare') != bool(ref):
                return {'problem': 'changed'}
            with audio.lock:
                source, monitor = self.input(audio), audio.monitor
            if ref and ref['input'] != source['id']:
                return {'problem': 'input'}
            start = fan_conditions()
            if ref and not matching_fans(ref['fans'], start):
                return {'problem': 'unstable'}
            with audio.lock:
                if self.input(audio) != source or monitor is not audio.monitor:
                    return {'problem': 'changed'}
            result = check_microphone(source['pcm'], FanSpectrum())
            end = fan_conditions()
            if not matching_fans(start, end) or (ref and not matching_fans(ref['fans'], end)):
                return {'problem': 'unstable'}
            with audio.lock:
                if self.input(audio) != source or monitor is not audio.monitor:
                    return {'problem': 'changed'}
                if ref:
                    return {'reference': ref, 'current': result}
                ref = dict(result, version=1, input=source['id'], fans=start)
                tmp = self.path.with_suffix('.tmp')
                try:
                    tmp.write_text(json.dumps(ref, allow_nan=False), encoding='utf8')
                    tmp.replace(self.path)
                finally:
                    tmp.unlink(missing_ok=True)
                self.reference = ref
                return {'reference': ref}
        except ValueError as exc:
            code = str(exc)
            return {'problem': code if code in ('idle','input','signal','telemetry','unstable') else 'failed'}
        except OSError as exc:
            return {'problem': 'busy' if exc.errno == errno.EBUSY else 'failed'}
        finally:
            self.lock.release()


def write_melodies(directory):
    # A note occurs in several chimes. Synthesize it just once per boot.
    rendered = {}
    for name, notes in MELODIES.items():
        for note in notes:
            if note in rendered:
                continue
            frames = bytearray()
            for i in range(8160):
                envelope = min(1, i / 300, max(0, (7200 - i) / 900))
                sample = int(10000 * envelope * math.sin(2 * math.pi * note * i / 48000))
                frames.extend(struct.pack('<h', sample))
            rendered[note] = frames
        out = io.BytesIO()
        with wave.open(out, 'wb') as wav:
            wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
            wav.writeframes(b''.join(rendered[note] for note in notes))
        target = directory / (name + '.wav')
        data = out.getvalue()
        if target.is_file() and target.stat().st_size == len(data) and target.read_bytes() == data:
            continue
        tmp = target.with_suffix('.wav.tmp')
        tmp.write_bytes(data)
        tmp.replace(target)


class SoundLibrary:
    formats = {'.wav': 'wav', '.mp3': 'mp3'}
    reserve = 256 * 1024 * 1024

    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()

    def entry(self, sound_id):
        if not isinstance(sound_id, str) or not re.fullmatch(r'[0-9a-f]{64}', sound_id):
            return None
        directory = self.root / sound_id
        for suffix in self.formats:
            path = directory / ('audio' + suffix)
            if path.is_file():
                return path
        return None

    def list(self):
        sounds = []
        for directory in sorted(self.root.glob('*')):
            if not self.entry(directory.name):
                continue
            try:
                name = (directory / 'name').read_text(encoding='utf-8')
            except (OSError, UnicodeError):
                continue
            sounds.append({'id': directory.name, 'name': name})
        return sorted(sounds, key=lambda sound: sound['name'].casefold())

    def import_file(self, name, source, size, progress=None):
        suffix = Path(name).suffix.lower()
        if suffix not in self.formats or size <= 0:
            raise ValueError('Choose a WAV or MP3 file')
        label = re.split(r'[/\\]', name)[-1]
        label = ''.join(char for char in label if char.isprintable())[:200] or suffix
        with self.lock:
            if self.root == SOUNDS_DIR and not os.path.ismount(SOUNDS_DIR.parents[1]):
                raise OSError('User data partition is not mounted')
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='.import-', dir=self.root) as temporary:
                stage = Path(temporary) / 'sound'
                stage.mkdir()
                target = stage / ('audio' + suffix)
                digest = hashlib.sha256()
                with target.open('wb') as output:
                    remaining = size
                    while remaining:
                        if progress:
                            progress(size - remaining, size)
                        chunk = source.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError('Audio transfer ended early')
                        if shutil.disk_usage(self.root).free - len(chunk) < self.reserve:
                            raise OSError(errno.ENOSPC, 'Not enough space for this sound')
                        output.write(chunk)
                        digest.update(chunk)
                        remaining -= len(chunk)
                    output.flush()
                    os.fsync(output.fileno())
                if progress:
                    progress(size, size)
                sound_id = digest.hexdigest()
                if self.entry(sound_id):
                    return {'id': sound_id, 'duplicate': True}
                result = subprocess.run(
                    ['/usr/bin/ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '1',
                     '-protocol_whitelist', 'file', '-f', self.formats[suffix], '-i', str(target),
                     '-map', '0:a:0', '-frames:a', '1', '-f', 'null', '-'],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, timeout=10)
                if result.returncode:
                    raise ValueError('The file is not readable WAV or MP3 audio')
                (stage / 'name').write_text(label, encoding='utf-8')
                if progress:
                    progress(size, size)
                stage.rename(self.root / sound_id)
                return {'id': sound_id, 'duplicate': False}


def usb_roots():
    for line in Path('/proc/self/mounts').read_text().splitlines():
        device, target, *_ = line.split()
        if not device.startswith('/dev/sd'):
            continue
        target = Path(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), target))
        if not re.fullmatch(r'/mnt/udisk|/media/(?:udisk|storage)[0-3]', str(target)):
            continue
        block = Path('/sys/class/block', Path(device).name)
        if block.exists() and re.search(r'/usb[0-9]+/', str(block.resolve())):
            yield target


class ImportCancelled(Exception):
    pass


class UsbImport:
    def __init__(self, library):
        self.library = library
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.state = {'status': 'idle'}

    def snapshot(self):
        with self.lock:
            return self.state.copy()

    def update(self, **fields):
        with self.lock:
            self.state.update(fields)

    def start(self):
        with self.lock:
            if self.state['status'] in ('scanning', 'copying', 'cancelling'):
                return
            self.cancel.clear()
            self.state = dict(status='scanning', file='', index=0, total=0,
                              percent=0, imported=0, duplicates=0, failed=0)
        threading.Thread(target=self.run, daemon=True).start()

    def abort(self):
        with self.lock:
            if self.state['status'] in ('scanning', 'copying'):
                self.cancel.set()
                self.state['status'] = 'cancelling'

    def check(self):
        if self.cancel.is_set():
            raise ImportCancelled()

    def progress(self, copied, size):
        self.check()
        self.update(percent=copied * 100 // size)

    def run(self):
        status = 'done'
        try:
            roots = list(dict.fromkeys(usb_roots()))
            self.check()
            if not roots:
                status = 'no_usb'
                return
            files = []
            for root in roots:
                for path in root.iterdir():
                    self.check()
                    if path.suffix.lower() in self.library.formats and stat.S_ISREG(path.lstat().st_mode):
                        files.append(path)
            self.update(total=len(files))
            for index, path in enumerate(sorted(files), 1):
                self.check()
                with self.lock:
                    self.check()
                    self.state.update(status='copying', file=path.name[:200], index=index, percent=0)
                try:
                    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as source:
                        info = os.fstat(source.fileno())
                        if not stat.S_ISREG(info.st_mode):
                            raise ValueError('Not a regular audio file')
                        result = self.library.import_file(path.name, source, info.st_size, self.progress)
                    key = 'duplicates' if result['duplicate'] else 'imported'
                except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                    logging.info('USB audio import skipped for %s (%s)', path.name, exc)
                    key = 'failed'
                with self.lock:
                    self.state[key] += 1
                self.check()
        except ImportCancelled:
            status = 'cancelled'
        except OSError:
            logging.exception('Cannot scan USB audio')
            status = 'error'
        finally:
            self.update(status='cancelled' if self.cancel.is_set() else status, file='')


EQ_HZ = (63, 160, 400, 1000, 2500, 6300, 12000)
EFFECTS = {
    'normal': '',
    'analog': 'highpass=f=220,lowpass=f=4200,equalizer=f=1400:t=q:w=1:g=3',
    'vinyl': 'highpass=f=35,equalizer=f=260:t=q:w=0.8:g=2,treble=g=-3:f=7000',
    'concert': 'aecho=0.84:0.82:33|66|97:0.20|0.12|0.08',
    'tape': 'lowpass=f=9200,vibrato=f=1.6:d=0.055',
    'voice': 'highpass=f=110,equalizer=f=2400:t=q:w=0.9:g=3',
    'night': 'acompressor=threshold=0.08:ratio=5:attack=8:release=280:makeup=1.4',
    'compact': 'highpass=f=155,equalizer=f=330:t=q:w=1:g=2,equalizer=f=3000:t=q:w=1:g=2',
}


def audio_outputs(eq, gain, pcm, output_format=(), speed=1, trim=0):
    # One DSP chain for playback and the visualizer. Resample only the monitor.
    filters = [EFFECTS[eq['effect']]] if EFFECTS[eq['effect']] else []
    filters.extend(f'equalizer=f={hz}:t=q:w=1:g={db}'
                   for hz, db in zip(EQ_HZ, eq['bands']) if db)
    if speed != 1:
        filters.insert(0,f'atempo={speed}')
    if trim:
        # Output -ss only trims the first output. Both sinks need the same
        # source position, before speed changes and PCM frame counting.
        filters[:0] = [f'atrim=start={trim}', 'asetpts=PTS-STARTPTS']
    if not filters:
        return ['-map', '0:a:0', '-af', f'volume={gain}', *output_format, '-f', 'alsa', pcm,
                *monitor_output(gain)]
    filters.extend(['alimiter=limit=0.96:level=false', f'volume={gain}', 'asplit=2[out][meter]'])
    return ['-filter_complex_threads', '1', '-filter_complex', '[0:a:0]' + ','.join(filters),
            '-map', '[out]', *output_format, '-f', 'alsa', pcm,
            '-map', '[meter]', '-ac', '2', '-ar', '48000', '-c:a', 'pcm_s16le',
            '-f', 's16le', '-flush_packets', '1', 'pipe:1']


def monitor_output(gain):
    return ['-map', '0:a:0', '-af', f'volume={gain}', '-ac', '2', '-ar', '48000',
            '-c:a', 'pcm_s16le', '-f', 's16le', '-flush_packets', '1', 'pipe:1']


class MonitorPCM:
    """Keep only the most recent stereo window, in RAM, for visible browser skins."""
    window_bytes = 2048 * 2 * 2

    def __init__(self):
        self.updated = threading.Condition()
        self.latest = (0, b'')
        self.frames = 0

    def drain(self, stream):
        with stream:
            while True:
                block = stream.read(self.window_bytes)
                if not block:
                    return
                self.frames += len(block) // 4
                with self.updated:
                    self.latest = (time.monotonic(), block.ljust(self.window_bytes, b'\0'))
                    self.updated.notify_all()

    def frame(self):
        stamp, block = self.latest
        return block if time.monotonic() - stamp < 0.25 else b''


SPOTIFY_BIN = Path('/usr/local/bin/go-librespot')
SPOTIFY_LOCAL = Path('/userdata/u1-audio-players/go-librespot')
SPOTIFY_ARCHIVE = 'https://github.com/devgianlu/go-librespot/releases/download/v0.10.7/go-librespot_linux_arm64.tar.gz'
SPOTIFY_SHA256 = '1959a87033c5d8ff012e6f8acd1ca1994234104455d9796b688c8d2193e7f28b'


def spotify_binary():
    return SPOTIFY_BIN if SPOTIFY_BIN.is_file() else SPOTIFY_LOCAL


def install_spotify_player():
    directory = SPOTIFY_LOCAL.parent
    directory.mkdir(mode=0o755, exist_ok=True)
    metadata = directory.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o022:
        raise OSError('Unsafe Spotify installation directory')
    with tempfile.TemporaryFile(dir=directory) as archive:
        digest = hashlib.sha256()
        with urllib.request.urlopen(SPOTIFY_ARCHIVE,timeout=20) as response:
            while chunk := response.read(65536):
                if archive.tell()+len(chunk)>8*1024*1024:
                    raise ValueError('Spotify archive too large')
                archive.write(chunk)
                digest.update(chunk)
        if digest.hexdigest()!=SPOTIFY_SHA256:
            raise ValueError('Invalid Spotify archive checksum')
        archive.seek(0)
        with tarfile.open(fileobj=archive,mode='r:gz') as package:
            member=package.getmember('go-librespot')
            if not member.isfile() or member.size!=17585608:
                raise ValueError('Invalid Spotify binary')
            with tempfile.NamedTemporaryFile(dir=directory,delete=False) as out:
                temp = Path(out.name)
                try:
                    with package.extractfile(member) as binary:
                        shutil.copyfileobj(binary,out)
                    out.flush()
                    temp.chmod(0o755)
                    os.replace(temp,SPOTIFY_LOCAL)
                finally:
                    temp.unlink(missing_ok=True)


YOUTUBE_TOOL = Path('/usr/share/fluid/youtube-lab/vendor/yt-dlp.pyz')


def music_target(provider, link):
    if not isinstance(link, str):
        raise ValueError('Invalid music link')
    url = urlsplit(link.strip())
    if url.scheme != 'https' or url.username or url.password or url.port is not None:
        raise ValueError('Invalid music link')
    if provider == 'spotify' and url.hostname == 'open.spotify.com':
        match = re.fullmatch(r'/(?:intl-[a-z]+/)?(track|album|playlist)/([a-zA-Z0-9]{22})/?', url.path)
        if match:
            return 'spotify:' + ':'.join(match.groups())
    if provider == 'youtube' and url.hostname in ('music.youtube.com','www.youtube.com','youtu.be'):
        from urllib.parse import parse_qs
        video = url.path[1:] if url.hostname == 'youtu.be' else parse_qs(url.query).get('v',[''])[0] if url.path == '/watch' else ''
        if re.fullmatch(r'[A-Za-z0-9_-]{11}', video):
            return 'https://music.youtube.com/watch?v=' + video
    raise ValueError('Unsupported music link')


def music_json(url, payload=None, headers=None, timeout=8):
    request = urllib.request.Request(url, data=None if payload is None else json.dumps(payload).encode(),
        headers={'Content-Type':'application/json', **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError('Music response too large')
    return json.loads(raw) if raw else {}


def youtube_songs(query):
    response = music_json('https://music.youtube.com/youtubei/v1/search', {
        'context': {'client': {'clientName':'WEB_REMIX','clientVersion':time.strftime('1.%Y%m%d.01.00'),'hl':'en'}},
        'query':query,'params':'EgWKAQIIAWoKEAkQBRAKEAMQBA%3D%3D'},
        {'Origin':'https://music.youtube.com','User-Agent':'Mozilla/5.0'})
    pending = [response]
    rows = []
    while pending and len(rows) < 10:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(reversed(node))
        elif isinstance(node, dict):
            if 'musicResponsiveListItemRenderer' not in node:
                pending.extend(reversed(list(node.values())))
                continue
            row = node['musicResponsiveListItemRenderer']
            video = row.get('playlistItemData', {}).get('videoId','')
            columns = [c.get('musicResponsiveListItemFlexColumnRenderer',{}).get('text',{}).get('runs',[])
                       for c in row.get('flexColumns',[])]
            if not re.fullmatch(r'[A-Za-z0-9_-]{11}',video) or len(columns)<2 or not columns[0]:
                continue
            details = ''.join(r.get('text','') for r in columns[1]).split(' • ')
            labels = [r.get('text','') for c in row.get('fixedColumns',[])
                      for r in c.get('musicResponsiveListItemFixedColumnRenderer',{}).get('text',{}).get('runs',[])]
            labels.extend(r.get('text','') for column in columns[1:] for r in column)
            duration = next((v.strip() for v in labels if re.fullmatch(r'\d{1,3}(:\d{2}){1,2}',v.strip())), '')
            seconds = 0
            if re.fullmatch(r'\d{1,3}(:\d{2}){1,2}',duration):
                for part in duration.split(':'):
                    seconds = seconds*60+int(part)
            images = row.get('thumbnail',{}).get('musicThumbnailRenderer',{}).get('thumbnail',{}).get('thumbnails',[])
            rows.append(dict(title=columns[0][0]['text'],artist=details[0],duration=seconds,
                             cover=images[-1]['url'] if images else '',link='https://music.youtube.com/watch?v='+video))
    return rows


# Podcasts share the speaker, effects and PCM monitor with the other sources.
def podcast_fetch(url, limit=6000000):
    for _ in range(8):
        u = stream_address(url)
        cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
        conn = cls(u.hostname, u.port, timeout=8)
        conn._create_connection = connect_public
        try:
            path = (u.path or '/') + ('?' + u.query if u.query else '')
            conn.request('GET', path, headers={'User-Agent': RADIO_AGENT, 'Accept-Encoding':'identity'})
            with conn.getresponse() as r:
                if r.status in (301,302,303,307,308):
                    url = urljoin(url, r.getheader('Location') or '')
                    continue
                if r.status != 200:
                    raise ValueError('Podcast HTTP %d' % r.status)
                data = r.read(limit+1)
                if len(data) > limit:
                    raise ValueError('Podcast feed too large')
                return data
        finally:
            conn.close()
    raise ValueError('Podcast redirects')


def podcast_feed(url):
    from xml.etree import ElementTree as ET
    try:
        channel = ET.fromstring(podcast_fetch(url)).find('channel')
    except (ET.ParseError, LookupError) as exc:
        raise ValueError('Invalid RSS') from exc
    if channel is None:
        raise ValueError('Expected RSS channel')
    def field(node, name):
        return (node.findtext('{*}'+name) or '').strip()[:300]
    def image(node):
        tag = node.find('{*}image')
        return (tag.get('href') or field(tag,'url')) if tag is not None else ''
    def artwork(node):
        art = image(node)
        return art if art.startswith(('https://','http://')) else ''
    show = dict(feed=url, title=field(channel,'title'), artist=field(channel,'author'),
                language=re.split('[-_]',field(channel,'language').lower())[0], cover=artwork(channel))
    episodes = []
    for item in channel.findall('item'):
        link = next((e.get('url') for e in item.findall('enclosure')
                     if e.get('url','').startswith(('https://','http://')) and
                     not e.get('type','').startswith('video/')),None)
        if not link:
            continue
        enclosure=next(e for e in item.findall('enclosure') if e.get('url')==link)
        length=enclosure.get('length','')
        mp3size=int(length) if length.isdigit() and len(length)<12 and enclosure.get('type')=='audio/mpeg' else 0
        duration = 0
        try:
            for part in field(item,'duration').split(':'):
                duration = duration*60 + int(float(part))
        except (ValueError,OverflowError):
            duration = 0
        uid = hashlib.sha256((url+'\n'+(field(item,'guid') or link)).encode()).hexdigest()[:24]
        episodes.append(dict(id=uid,url=link,mp3size=mp3size,title=field(item,'title') or show['title'],
                             artist=show['title'],cover=artwork(item) or show['cover'],
                             duration=max(0,duration),date=field(item,'pubDate'),feed=url))
    if not episodes:
        raise ValueError('No playable episodes')
    return dict(show=show, episodes=episodes[:300])


class Podcasts:
    speeds = (.75, 1, 1.25, 1.5, 1.75, 2)

    @staticmethod
    def valid_item(item, episode=True):
        if not isinstance(item, dict) or not isinstance(item.get('title'), str):
            return False
        try:
            stream_address(item.get('feed'))
            if not episode:
                return True
            stream_address(item.get('url'))
        except ValueError:
            return False
        return (isinstance(item.get('id'), str) and bool(item['id'])
                and type(item.get('duration')) is int and item['duration'] >= 0)

    def restore(self, saved):
        # Salvage valid entries independently if an older library is incomplete.
        if not isinstance(saved, dict):
            return
        for key in ('auto', 'finish'):
            if type(saved.get(key)) is bool:
                self.db[key] = saved[key]
        if type(saved.get('speed')) in (int, float) and saved['speed'] in self.speeds:
            self.db['speed'] = saved['speed']
        for key in ('follows', 'community', 'history'):
            group = saved.get(key)
            if not isinstance(group, dict):
                continue
            for uid, item in group.items():
                if not self.valid_item(item, key == 'history'):
                    continue
                if key == 'history':
                    if uid != item['id']:
                        continue
                    if type(item.get('position')) is not int or item['position'] < 0:
                        item['position'] = 0
                elif uid != item['feed']:
                    continue
                self.db[key][uid] = item
        for key in ('queue', 'upcoming'):
            items = saved.get(key)
            if isinstance(items, list):
                seen = set()
                for item in items:
                    if self.valid_item(item) and item['id'] not in seen:
                        self.db[key].append(item)
                        seen.add(item['id'])

    def __init__(self, path):
        self.path = path / 'podcasts.json'
        self.db = dict(follows={},history={},queue=[],speed=1,auto=False,finish=False,community={},upcoming=[])
        try:
            self.restore(json.loads(self.path.read_text(encoding='utf8')))
        except (OSError,ValueError,TypeError):
            pass
        self.current = None
        self.resume = False
        self.start = self.deadline = self.checkpoint = 0
        self.cache = {}
        self.remaining = None
        self.lock = threading.BoundedSemaphore(3)

    def store(self):
        tmp = self.path.with_suffix('.tmp')
        data = json.dumps(self.db, ensure_ascii=False).encode('utf8')
        if data == getattr(self, '_written', None) and self.path.is_file():
            return
        tmp.write_bytes(data)
        tmp.replace(self.path)
        self._written = data

    def browse(self, cmd):
        if not self.lock.acquire(False):
            raise ValueError('Podcast lookup busy')
        try:
            return self.lookup(cmd)
        except (http.client.HTTPException, UnicodeError, KeyError, TypeError) as exc:
            raise ValueError('Podcast lookup failed') from exc
        finally:
            self.lock.release()

    def lookup(self, cmd):
        feed = cmd.get('feed')
        if feed:
            if not isinstance(feed,str):
                raise ValueError('Invalid RSS')
            result = podcast_feed(feed)
            return result
        country = cmd.get('country','US')
        term = cmd.get('term','')
        if not isinstance(term,str) or not re.fullmatch('[A-Z]{2}',str(country)):
            raise ValueError('Invalid search')
        if cmd.get('episodes') and term:
            data=json.loads(podcast_fetch('https://itunes.apple.com/search?'+urlencode(
                dict(country=country,media='podcast',entity='podcastEpisode',term=term[:150],limit=25))))
            return [dict(id=hashlib.sha256(r['episodeUrl'].encode()).hexdigest()[:24],url=r['episodeUrl'],
                         feed=r.get('feedUrl') or r['episodeUrl'],title=r.get('trackName',''),
                         artist=r.get('collectionName',''),duration=int(r.get('trackTimeMillis') or 0)//1000)
                    for r in data['results'] if r.get('episodeUrl','').startswith(('https://','http://'))]
        key = (country,term,cmd.get('genre',''))
        cached = self.cache.get(key)
        if cached and time.monotonic()-cached[0]<900:
            return cached[1]
        params = dict(country=country,media='podcast',entity='podcast',limit=30)
        if cmd.get('genre'):
            params['genreId']=cmd['genre']
        results = []
        if not term:
            try:
                if cmd.get('genre'):
                    genre=int(cmd['genre'])
                    chart=json.loads(podcast_fetch(
                        f'https://itunes.apple.com/{country.lower()}/rss/toppodcasts/limit=25/genre={genre}/json'))
                    ids=','.join(r['id']['attributes']['im:id'] for r in chart['feed']['entry'])
                else:
                    chart = json.loads(podcast_fetch(
                        f'https://rss.marketingtools.apple.com/api/v2/{country.lower()}/podcasts/top/25/podcasts.json'))
                    ids = ','.join(r['id'] for r in chart['feed']['results'])
                if ids:
                    results = json.loads(podcast_fetch('https://itunes.apple.com/lookup?'+
                        urlencode(dict(id=ids,country=country))))['results']
                    order = ids.split(',')
                    results.sort(key=lambda r:order.index(str(r['collectionId'])) if str(r.get('collectionId')) in order else 999)
            except (OSError,ValueError,KeyError,http.client.HTTPException):
                pass
        if not results and cmd.get('genre'):
            return []
        if not results:
            results = json.loads(podcast_fetch('https://itunes.apple.com/search?'+
                urlencode(dict(params,term=term[:150] or 'podcast'))))['results']
        shows = [dict(title=r.get('collectionName',''),artist=r.get('artistName',''),
                      feed=r['feedUrl'],date=r.get('releaseDate',''),apple=r.get('collectionViewUrl',''))
                 for r in results if r.get('feedUrl','').startswith(('https://','http://'))]
        if len(self.cache)>=16:
            self.cache.pop(next(iter(self.cache)),None)
        self.cache[key]=(time.monotonic(),shows)
        return shows

    def position(self,a):
        if not self.current:
            return 0
        elapsed = a.monitor.frames/48000*self.db['speed'] if a.kind=='podcast' else 0
        return int(self.start+elapsed)

    def save_progress(self,a):
        if self.current:
            history = self.db['history']
            history.pop(self.current['id'],None)
            history[self.current['id']] = dict(self.current,position=self.position(a))
            if len(history)>80:
                del history[next(iter(history))]
            self.store()
            self.checkpoint=time.monotonic()

    def status(self,a):
        return dict(track=self.current,position=self.position(a),speed=self.db['speed'],
                    auto=self.db['auto'],finish=self.db['finish'],remaining=self.remaining,
                    timer=max(0,int(self.deadline-time.monotonic())),queued=len(self.db['queue']),
                    paused=bool(self.current and a.kind!='podcast'),revision=self.checkpoint)

    def start_episode(self,a,item,position=0):
        pcm=a.output_pcm()
        if not pcm:
            a.notice='no_speaker'
            return False
        stream_address(item['url'])
        a.stop_child()
        a.radio=False
        self.current=item
        self.start=max(0,int(position))
        if item.get('duration'):
            self.start=min(self.start,item['duration']-1)
        a.stream_cancel=threading.Event()
        args=['/usr/bin/ffmpeg','-nostdin','-loglevel','error','-threads','1','-filter_threads','1',
              '-protocol_whitelist','pipe','-format_whitelist','mp3,aac,mov,ogg,flac,wav',
              '-i','pipe:0','-vn']
        # MP3 enclosures usually have a byte length. Seek near the target
        # and decode a small lead-in to avoid downloading hours of audio.
        size=item.get('mp3size',0)
        duration=item.get('duration',0)
        near=0
        if type(size)==int and duration>0 and 1500<size/duration<100000:
            near=max(0,min(self.start,duration)-4)
        offset=int(size*near/duration) if near else 0
        args.extend(audio_outputs(a.settings['equalizer'],a.level('radio_volume')/100,pcm,
                                  speed=self.db['speed'], trim=self.start-near))
        a.process=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        a.kind='podcast'
        a.notice=''
        threading.Thread(target=a.monitor.drain,args=(a.process.stdout,),daemon=True).start()
        threading.Thread(target=relay_stream,args=(item['url'],a.process.stdin,a.stream_cancel,offset),daemon=True).start()
        self.db['upcoming']=[e for e in self.db['upcoming'] if e['id']!=item['id']]
        self.save_progress(a)
        return True

    def pause(self,a):
        item,pos=self.current,self.position(a)
        a.stop_child()
        self.current,self.start=item,pos

    def control(self,a,c):
        op=c.get('op')
        item=c.get('item',{})
        if op in ('follow','community','play','enqueue'):
            if not self.valid_item(item, op in ('play','enqueue')):
                raise ValueError('Invalid item')
            if op in ('follow','community'):
                group=self.db['follows' if op=='follow' else 'community']
                if item['feed'] in group:
                    del group[item['feed']]
                else:
                    group[item['feed']]=item
            else:
                if op=='play':
                    following=c.get('following',[])
                    if not isinstance(following,list):
                        raise ValueError('Invalid following episodes')
                    if not self.start_episode(a,item,self.db['history'].get(item['id'],{}).get('position',0)):
                        return
                    self.db['upcoming']=[e for e in following[:20] if self.valid_item(e)
                        and e['feed']==item['feed'] and e['id']!=item['id']]
                    self.db['queue']=[e for e in self.db['queue'] if e['id']!=item['id']]
                elif not any(x['id']==item['id'] for x in self.db['queue']):
                    self.db['queue'].append(item)
        elif op=='toggle' and self.current:
            if a.kind=='podcast':
                self.pause(a)
            else:
                self.start_episode(a,self.current,self.start)
        elif op=='seek' and self.current and type(c.get('value')) is int:
            pos=max(0,c['value'])
            if self.current['duration']:
                pos=min(pos,self.current['duration']-1)
            if a.kind=='podcast':
                self.start_episode(a,self.current,pos)
            else:
                self.start=pos
                self.save_progress(a)
        elif op=='speed' and type(c.get('value')) in (int,float) and c['value'] in self.speeds:
            running=a.kind=='podcast'
            if running:
                self.pause(a)
            self.db['speed']=float(c['value'])
            if running:
                self.start_episode(a,self.current,self.start)
        elif op in ('auto','finish') and type(c.get('value')) is bool:
            self.db[op]=c['value']
        elif op=='timer' and type(c.get('value')) is int and 0<=c['value']<=1440:
            self.deadline=time.monotonic()+c['value']*60 if c['value'] else 0
        elif op in ('next','remove','queued'):
            index=c.get('value',0)
            if type(index) is not int or not 0<=index<len(self.db['queue']):
                raise ValueError('No episode')
            entry=self.db['queue'][index]
            if 'item' in c and (not isinstance(item,dict) or item.get('id')!=entry['id']):
                raise ValueError('Queue changed')
            if op!='remove':
                if not self.start_episode(a,entry,self.db['history'].get(entry['id'],{}).get('position',0)):
                    return
            self.db['queue'].pop(index)
        elif op=='stop':
            if a.kind=='podcast':
                a.stop_child()
            self.current=None
            self.deadline=0
            self.resume=False
        else:
            raise ValueError('Unknown podcast command')
        self.store()
        self.checkpoint=time.monotonic()

    def tick(self,a):
        if self.deadline and not self.current and (a.kind or a.radio):
            self.deadline=0
        if self.deadline and time.monotonic()>=self.deadline:
            self.control(a,dict(op='stop'))
        if self.resume and not a.process:
            self.resume=False
            if self.current and not a.radio:
                self.start_episode(a,self.current,self.start)
        if a.kind!='podcast':
            return
        if a.process.poll() is None:
            if time.monotonic()-self.checkpoint>15:
                self.save_progress(a)
            return
        success=(a.process.returncode==0 and a.monitor.frames>0 and
                 (not self.current.get('duration') or self.position(a)>=self.current['duration']*.95-10))
        uid=self.current['id']
        a.stop_child()
        if success:
            self.db['history'].pop(uid,None)
            self.store()
            if self.db['queue']:
                self.control(a,dict(op='next'))
            elif self.db['auto'] and self.db['upcoming']:
                self.start_episode(a,self.db['upcoming'][0])
        else:
            a.notice='playback_error'


class Audio:
    def __init__(self, data, sounds=None):
        self.data = data
        self.pods = Podcasts(data)
        self.spotify_install = 'idle'
        self.decoder = None
        self.spotify_reader = None
        self.pending_music = None
        self.music_frames = 0
        self.music_worker = None
        self.music_temp = None
        self.music_search_lock = threading.Lock()
        self.music_queue = []
        self.music_history = []
        self.music_track = {}
        self.music_paused = False
        self.spotify_port = None
        self.monitor = MonitorPCM()
        self.sounds = SoundLibrary(sounds if sounds is not None else data / "sounds")
        self.usb_import = UsbImport(self.sounds)
        self.bluetooth = BluetoothOutput()
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.settings = dict(DEFAULTS, equalizer=dict(effect="normal", bands=[0]*7), volume=55, radio_volume=35, music_volume=5, station='357', reconnect_address='', audio_in='', audio_out='', quiet_mode=False)
        self.favorites = {}
        try:
            saved = json.loads((data / 'settings.json').read_text())
            if isinstance(saved, dict):
                for key in self.settings:
                    value = saved.get(key)
                    if self.valid(key, value):
                        self.settings[key] = value
                if self.settings['quiet_mode']:
                    for key in VOLUMES:
                        level = saved.get('quiet_' + key)
                        self.settings['quiet_' + key] = (level if type(level) is int and
                            0 <= level <= QUIET_LIMIT else min(self.settings[key], QUIET_LIMIT))
                favorites = saved.get('favorites', [])
                if isinstance(favorites, list):
                    for item in favorites[:50]:
                        if not isinstance(item, dict):
                            continue
                        key = item.get('id')
                        if isinstance(key, str) and key in STATIONS:
                            self.favorites[key] = {'id': key}
                        elif row := catalog_station(item):
                            self.favorites[row['id']] = row
        except (OSError, ValueError):
            pass
        write_melodies(data)
        self.cues = WorkshopCues()
        self.fan_check = FanCheck(data)
        self.lock = threading.RLock()
        self.radio = False
        self.notice = ''
        self.process = None
        self.kind = None
        self.preview_event = ''
        self.retry_at = 0
        self.stream_cancel = None
        self.selected = None
        self.found = {}
        self.regional = {}
        self.catalog = {'status': 'idle', 'ticket': 0}
        self.catalog_busy = False

    def output_pcm(self):
        if self.bluetooth.address or not self.settings['audio_out']:
            return self.bluetooth.pcm()
        endpoint = resolve_endpoint(usb_endpoints('p'), self.settings['audio_out'])
        return endpoint['pcm'] if endpoint else None

    def restart_output(self):
        if self.kind == 'chime':
            # Finish the short sound on the old sink. The interrupted source
            # resolves the new route when it resumes.
            self.retry_at = 0
            return
        if self.kind=='podcast':
            self.pods.pause(self)
            if self.output_pcm():
                self.pods.start_episode(self,self.pods.current,self.pods.start)
            else:
                self.notice='no_speaker'
        elif self.kind in ('spotify','youtube'):
            self.interrupt_music()
            self.stop_child(keep_music=True)
            self.resume_music()
        elif not self.pods.current:
            self.stop_child()
        self.retry_at=0

    def select_output(self, address, name=None):
        self.bluetooth.name = name if address else None
        if self.bluetooth.address != address:
            self.bluetooth.address = address
            self.restart_output()

    def reconnect_once(self):
        if not self.bluetooth.lock.acquire(blocking=False):
            return
        try:
            with self.lock:
                address = self.settings['reconnect_address']
            if not address:
                return
            try:
                result = asyncio.run(asyncio.wait_for(self.bluetooth.operate('reconnect', address), 40))
                connected = result.get('address') == address
            except Exception as exc:
                logging.debug('Bluetooth reconnect pending: %s', exc)
                connected = False
            with self.lock:
                if self.settings['reconnect_address'] == address:
                    self.select_output(address if connected else None, result.get("name") if connected else None)
        finally:
            self.bluetooth.lock.release()

    def reconnect_loop(self, stop):
        while not stop.is_set():
            self.reconnect_once()
            stop.wait(15)

    def valid(self, key, value):
        if key == 'quiet_mode':
            return type(value) is bool
        if key == 'equalizer':
            return (isinstance(value, dict) and set(value) == {'effect','bands'}
                    and isinstance(value['effect'], str) and value['effect'] in EFFECTS
                    and isinstance(value['bands'], list) and len(value['bands']) == len(EQ_HZ)
                    and all(type(db) is int and -9 <= db <= 9 for db in value['bands']))
        if key in ('audio_in', 'audio_out'):
            return isinstance(value, str) and (not value or bool(re.fullmatch('[a-f0-9]{64}', value)))
        if key == 'reconnect_address':
            return isinstance(value, str) and (not value or bool(re.fullmatch(self.bluetooth.ADDRESS, value)))
        if key == 'bed_threshold':
            return type(value) is int and 25 <= value <= 80
        if key in EVENTS + OPTIONAL_CUES:
            return isinstance(value, str) and (value == 'off' or value in MELODIES or self.sounds.entry(value) is not None)
        if key == 'station':
            return isinstance(value, str) and value in STATIONS
        return key in VOLUMES and type(value) is int and 0 <= value <= 100

    def level(self, key):
        return self.settings['quiet_' + key if self.settings['quiet_mode'] else key]

    def save(self, key, value):
        if not self.valid(key, value):
            raise ValueError('Invalid audio setting')
        target = 'quiet_' + key if key in VOLUMES and self.settings['quiet_mode'] else key
        if target != key:
            value = min(value, QUIET_LIMIT)
        if key != 'station' and self.settings.get(target) == value:
            return
        pending = self.settings | {target: value}
        if key == 'quiet_mode':
            for name in VOLUMES:
                if value:
                    pending['quiet_' + name] = min(self.settings[name], QUIET_LIMIT)
                else:
                    pending.pop('quiet_' + name, None)
        self.store(pending, self.favorites)
        self.settings = pending
        self.cues.setting_changed(key, value)
        if self.radio and key in ('station', 'radio_volume', 'equalizer'):
            if self.kind == 'radio':
                self.stop_child()
            self.retry_at = 0

    def store(self, settings, favorites):
        temp = self.data / 'settings.tmp'
        temp.write_text(json.dumps(settings | {'favorites': list(favorites.values())}), encoding='utf-8')
        temp.replace(self.data / 'settings.json')

    def spotify_api(self, path, payload=None):
        port = self.spotify_port
        if not port:
            raise ValueError('Spotify Connect is not active')
        return music_json(f'http://127.0.0.1:{port}'+path, payload, timeout=2)

    def install_spotify(self):
        try:
            install_spotify_player()
        except (OSError,ValueError,KeyError,tarfile.TarError) as error:
            logging.warning('Spotify installation failed: %s',type(error).__name__)
            self.spotify_install = 'error'
        else:
            self.spotify_install = 'ready'

    def music_query(self, command):
        provider = command.get('provider')
        mode = command.get('mode', 'search')
        query = command.get('query', '')
        if mode == 'status' and provider == 'spotify':
            status=self.spotify_api('/status')
            if not status.get('device_id'):
                pending=self.spotify_api('/auth/code')
                status['login_code']=pending.get('code','')
                address = pending.get('url', '')
                if urlsplit(address).scheme == 'https' and urlsplit(address).hostname in ('spotify.com', 'www.spotify.com', 'accounts.spotify.com'):
                    status['login_url'] = address
            return status
        if not self.music_search_lock.acquire(blocking=False):
            raise ValueError('Another search is running')
        try:
            if provider=='spotify' and mode in ('playlists','albums'):
                items = self.spotify_api('/library/'+mode+'?limit=20').get('items',[])
                rows = []
                for item in items:
                    parts = item.get('uri','').split(':')
                    if len(parts)==3 and parts[1] in ('album','playlist'):
                        rows.append(dict(title=item.get('name',''),artist=item.get('owner_username',''),
                                    cover=item.get('image_url',''),link='https://open.spotify.com/'+parts[1]+'/'+parts[2]))
                return rows
            if mode != 'search' or not isinstance(query,str) or not 1<=len(query.strip())<=100:
                raise ValueError('Invalid music search')
            if provider=='youtube':
                return youtube_songs(query.strip())
            if provider!='spotify':
                raise ValueError('Invalid music service')
            token = self.spotify_api('/token',{}).get('token')
            if not token:
                raise ValueError('Sign in to Spotify Connect')
            data = music_json('https://api.spotify.com/v1/search?'+urlencode({'q':query,'type':'track','limit':10}),
                              headers={'Authorization':'Bearer '+token})
            return [dict(title=t['name'],artist=', '.join(a['name'] for a in t['artists']),
                         duration=t['duration_ms']//1000,cover=next((i['url'] for i in t['album']['images']), ''),
                         link='https://open.spotify.com/track/'+t['id']) for t in data['tracks']['items'] if t]
        finally:
            self.music_search_lock.release()

    def youtube_play(self, item):
        self.start_music('youtube',item['link'])
        self.music_track = item

    def music_control(self, c):
        provider, op = c.get('provider'), c.get('op')
        if provider not in ('spotify','youtube'):
            raise ValueError('Invalid provider')
        if op in ('play','enqueue'):
            item = c.get('item')
            if not isinstance(item,dict):
                raise ValueError('Missing song')
            target = music_target(provider,item.get('link'))
            if provider=='spotify':
                self.spotify_api('/player/'+('play' if op=='play' else 'add_to_queue'), {'uri':target})
                return
            duration=item.get('duration',0)
            item={k:str(item.get(k,''))[:320] for k in ('title','artist','link','cover')}
            item['duration']=duration if type(duration) is int and 0<=duration<=86400 else 0
            if op=='enqueue' and self.kind=='youtube':
                if len(self.music_queue)>=50:
                    raise ValueError('Queue full')
                self.music_queue.append(item)
            else:
                history=self.music_history+[self.music_track] if self.kind=='youtube' else []
                queue=list(self.music_queue) if self.kind=='youtube' else []
                self.youtube_play(item)
                self.music_queue,self.music_history=queue,history[-50:]
            return
        if self.kind!=provider:
            raise ValueError('Inactive player')
        if provider=='youtube' and op in ('dequeue','play_queued'):
            index = c.get('index')
            if type(index) is not int or not 0 <= index < len(self.music_queue) or self.music_queue[index]['link'] != c.get('link'):
                raise ValueError('Queue changed')
            if op=='dequeue':
                self.music_queue.pop(index)
            else:
                queue = list(self.music_queue)
                song = queue.pop(index)
                history = (self.music_history + [self.music_track])[-50:]
                self.youtube_play(song)
                self.music_queue,self.music_history = queue,history
        elif op=='stop':
            self.stop_child()
        elif provider=='spotify' and op in ('prev','next','playpause','seek'):
            value=c.get('position')
            if op=='seek' and (type(value) is not int or not 0<=value<=86400000):
                raise ValueError('Invalid position')
            self.spotify_api('/player/'+op,{'position':value} if op=='seek' else {})
        elif provider=='youtube' and op=='playpause':
            self.process.send_signal(signal.SIGCONT if self.music_paused else signal.SIGSTOP)
            self.music_paused=not self.music_paused
        elif provider=='youtube' and op in ('prev','next'):
            queue,history=list(self.music_queue),list(self.music_history)
            if op=='next' and queue:
                history.append(self.music_track)
                item=queue.pop(0)
            elif op=='prev' and history:
                queue.insert(0,self.music_track)
                item=history.pop()
            else:
                raise ValueError('Queue empty')
            self.youtube_play(item)
            self.music_queue,self.music_history=queue,history[-50:]
        else:
            raise ValueError('Unknown music control')

    def start_music(self, provider, link):
        target = music_target(provider, link) if link else ''
        if provider not in ('spotify', 'youtube') or (provider == 'youtube' and not target):
            raise ValueError('Missing music link')
        if provider == 'spotify' and self.kind == 'spotify' and target and self.spotify_port:
            request = urllib.request.Request(f'http://127.0.0.1:{self.spotify_port}/player/play',
                        data=json.dumps({'uri': target}).encode(), headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request, timeout=2):
                return
        if provider == 'spotify' and target:
            raise ValueError('Start Spotify Connect first')
        tool = spotify_binary() if provider == 'spotify' else YOUTUBE_TOOL
        if not tool.is_file():
            raise ValueError('Player unavailable')
        pcm = self.output_pcm()
        if not pcm:
            raise ValueError('Audio Out unavailable')
        self.radio = False
        self.stop_child()
        try:
            if provider == 'spotify':
                self.music_temp = tempfile.TemporaryDirectory(prefix='u1-spotify-')
                directory = Path(self.music_temp.name)
                fifo = directory / 'audio'
                os.mkfifo(fifo, 0o600)
                import pwd
                user = pwd.getpwnam('lava') if os.geteuid() == 0 else pwd.getpwuid(os.geteuid())
                with socket.socket() as sock:
                    sock.bind(('127.0.0.1', 0))
                    self.spotify_port = sock.getsockname()[1]
                saved_state = self.data / 'spotify-state.json'
                if saved_state.is_file():
                    state_file = directory / 'state.json'
                    state_file.write_bytes(saved_state.read_bytes())
                    state_file.chmod(0o600)
                    if os.geteuid() == 0:
                        os.chown(state_file,user.pw_uid,user.pw_gid)
                self.spotify_state_stamp = None
                config = dict(device_name='U1 Audio', audio_backend='pipe', audio_output_pipe=str(fifo),
                              audio_output_pipe_format='s16le', audio_output_pipe_wait_for_reader=True,
                              zeroconf_enabled=False, credentials={'type':'device_auth'}, server={'enabled':True,'address':'127.0.0.1','port':self.spotify_port})
                (directory / 'config.yml').write_text(json.dumps(config))
                privileges = {}
                if os.geteuid() == 0:
                    for item in (directory, fifo, directory / 'config.yml'):
                        os.chown(item, user.pw_uid, user.pw_gid)
                    privileges = dict(user=user.pw_uid, group=user.pw_gid, extra_groups=[])
                self.music_worker = subprocess.Popen([str(tool), '--config_dir', str(directory)],
                                                     env=dict(os.environ, HOME=str(directory)), **privileges)
            else:
                import pwd
                user = pwd.getpwnam('lava')
                qjs = tool.with_name('qjs')
                js_args = ['--js-runtimes', f'quickjs:{qjs}'] if qjs.is_file() else []
                self.music_worker = subprocess.Popen(
                    ['/usr/bin/python3','-I','-B','-c',
                     'import sys; sys.path.insert(0,sys.argv.pop(1)); import yt_dlp; yt_dlp.main()',
                     str(tool),*js_args,'--ignore-config','--no-cache-dir','--no-playlist',
                     '--quiet','--no-progress','--socket-timeout','8','--retries','1',
                     '-f','bestaudio[ext=m4a][protocol=https]','-o','-',target],
                    stdout=subprocess.PIPE, user=user.pw_uid, group=user.pw_gid, extra_groups=[])
                # Keep the decoder and its pipe alive while a chime owns ALSA.
                # Backpressure pauses decoding without downloading the song again.
                with self.music_worker.stdout as pipe:
                    self.decoder = subprocess.Popen(['/usr/bin/ffmpeg','-nostdin','-loglevel','error',
                        '-threads','1','-protocol_whitelist','pipe','-f','mov','-i','pipe:0',
                        '-vn','-ac','2','-ar','48000','-f','s16le','pipe:1'],
                        stdin=pipe, stdout=subprocess.PIPE)
            self.music_sink(provider,pcm)
        except (OSError, KeyError, ValueError):
            self.stop_child()
            raise

    def music_sink(self, provider, pcm):
        spotify = provider == 'spotify'
        source = str(Path(self.music_temp.name)/'audio') if spotify else 'pipe:0'
        gain = self.level('music_volume')/100
        self.process = subprocess.Popen(['/usr/bin/ffmpeg','-nostdin','-loglevel','error',
            '-threads','1','-filter_threads','1','-f','s16le','-ar','44100' if spotify else '48000',
            '-ac','2','-probesize','32','-analyzeduration','0','-i',source,'-vn',
            *audio_outputs(self.settings['equalizer'],gain,pcm)],
            stdin=subprocess.DEVNULL if spotify else self.decoder.stdout,stdout=subprocess.PIPE)
        self.kind = provider
        if self.music_paused and not spotify:
            self.process.send_signal(signal.SIGSTOP)
        threading.Thread(target=self.monitor.drain,args=(self.process.stdout,),daemon=True).start()
        self.notice = ''

    def interrupt_music(self):
        if self.kind=='youtube':
            self.music_frames += self.monitor.frames
            self.pending_music = ('youtube',None)
        elif self.kind=='spotify':
            # Keep a reader while replacing the ALSA process so the FIFO never breaks.
            if self.spotify_reader is None:
                self.spotify_reader=os.open(Path(self.music_temp.name)/'audio',os.O_RDONLY|getattr(os,'O_NONBLOCK',0))
            uri=None
            try:
                status=self.spotify_api('/status')
                track=status.get('track') or {}
                if track and status.get('paused') is False and not status.get('stopped'):
                    self.spotify_api('/player/pause',{})
                    uri=track.get('uri','')
            except (OSError,ValueError):
                logging.warning('Spotify pause unavailable, relying on FIFO backpressure')
            self.pending_music=('spotify',uri)

    def resume_music(self):
        if not self.pending_music or self.process:
            return
        provider,info=self.pending_music
        try:
            pcm=self.output_pcm()
            if not pcm:
                raise ValueError('Audio Out unavailable')
            self.music_sink(provider,pcm)
            if provider=='spotify' and info is not None:
                status=self.spotify_api('/status')
                track=status.get('track') or {}
                if status.get('paused') and track and track.get('uri','')==info:
                    self.spotify_api('/player/resume',{})
        except (OSError,ValueError) as error:
            logging.warning('Music resume failed: %s',type(error).__name__)
            self.stop_child()
            self.notice='playback_error'
        finally:
            self.pending_music=None

    def save_spotify_session(self):
        if not self.music_temp or not self.spotify_port:
            return
        path = Path(self.music_temp.name) / 'state.json'
        try:
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as src:
                st = os.fstat(src.fileno())
                stamp = (st.st_ino, st.st_mtime_ns)
                if stamp == self.spotify_state_stamp or not stat.S_ISREG(st.st_mode) or st.st_size > 1048576:
                    return
                raw = src.read(1048577)
            if len(raw) > 1048576 or not isinstance(json.loads(raw),dict):
                return
            with tempfile.NamedTemporaryFile(dir=self.data,delete=False) as dest:
                dest.write(raw)
            os.replace(dest.name,self.data / 'spotify-state.json')
            self.spotify_state_stamp = stamp
        except FileNotFoundError:
            pass
        except (OSError,ValueError) as error:
            logging.warning('Cannot save Spotify session (%s)', type(error).__name__)

    def stop_child(self, keep_music=False):
        if self.kind=='podcast':
            try:
                self.pods.save_progress(self)
            except OSError:
                logging.warning('Cannot save podcast position')
        self.pods.current=None
        self.pods.resume=False
        self.monitor = MonitorPCM()
        if self.stream_cancel:
            self.stream_cancel.set()
            self.stream_cancel = None
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process = self.kind = None
        self.preview_event = ''
        if keep_music and self.pending_music:
            return
        self.pending_music=None
        if self.spotify_reader is not None:
            os.close(self.spotify_reader)
            self.spotify_reader=None
        self.music_frames=0
        if self.decoder:
            self.decoder.stdout.close()
            if self.decoder.poll() is None:
                self.decoder.kill()
            self.decoder.wait()
            self.decoder=None
        self.music_queue=[]
        self.music_history=[]
        self.music_track={}
        self.music_paused=False
        if self.music_worker is not None:
            if self.music_worker.poll() is None:
                self.music_worker.terminate()
                try:
                    self.music_worker.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.music_worker.kill()
                    self.music_worker.wait()
            self.music_worker = None
        if self.music_temp:
            self.save_spotify_session()
            self.music_temp.cleanup()
            self.music_temp = None
        self.spotify_port = None

    def play(self, kind, source, volume):
        pcm = self.output_pcm()
        if not pcm:
            self.notice = 'no_speaker'
            return False
        if kind=='chime':
            self.interrupt_music()
        self.stop_child(keep_music=kind=='chime')
        flags = []
        relay = kind == 'radio'
        if relay:
            flags = ['-protocol_whitelist', 'pipe', '-format_whitelist', 'mp3,aac',
                     '-probesize', '65536', '-analyzeduration', '1500000']
        elif kind == 'chime':
            flags = ['-protocol_whitelist', 'file', '-f', 'mp3' if str(source).lower().endswith('.mp3') else 'wav']
        output_format = [] if kind == 'radio' else ['-ac', '2', '-ar', '48000']
        try:
            self.process = subprocess.Popen(
                ['/usr/bin/ffmpeg', '-nostdin', '-loglevel', 'error',
                 '-threads', '1', '-filter_threads', '1', *flags,
                 '-i', 'pipe:0' if relay else str(source), '-vn',
                 *audio_outputs(self.settings['equalizer'], volume / 100, pcm, output_format)],
                stdin=subprocess.PIPE if relay else subprocess.DEVNULL, stdout=subprocess.PIPE)
        except OSError:
            self.notice = 'playback_error'
            logging.exception('Cannot launch FFmpeg')
            return False
        self.notice = ''
        self.kind = kind
        threading.Thread(target=self.monitor.drain, args=(self.process.stdout,), daemon=True).start()
        if relay:
            self.stream_cancel = threading.Event()
            threading.Thread(target=relay_stream, args=(source, self.process.stdin, self.stream_cancel),
                             daemon=True).start()
        return True

    def finish_chime(self):
        item, resume = self.pods.current, self.pods.resume
        self.stop_child(keep_music=True)
        self.pods.current, self.pods.resume = item, resume

    def printer_event(self, event):
        if event=='complete' and self.pods.db['finish']:
            self.pods.control(self,dict(op='stop'))
        return self.chime(event)

    def chime(self, event):
        name = self.settings[event]
        if name == 'off' or not self.level('volume'):
            return False
        source = self.data / (name + '.wav') if name in MELODIES else self.sounds.entry(name)
        if source is None:
            return False
        item=self.pods.current
        pos=self.pods.position(self)
        resume=self.kind=='podcast' or self.pods.resume
        ok=self.play('chime', source, self.level('volume'))
        if item and self.kind!='podcast':
            self.pods.current,self.pods.start,self.pods.resume=item,pos,resume
        return ok

    def tick(self):
        try:
            self.pods.tick(self)
        except (OSError,ValueError) as error:
            logging.warning('Podcast playback: %s',type(error).__name__)
            self.notice='playback_error'
        self.save_spotify_session()
        if self.kind != 'chime' and self.music_worker and (self.music_worker.poll() not in (None, 0) or
                                  (self.kind == 'spotify' and self.music_worker.poll() is not None)):
            self.stop_child()
            self.notice = 'playback_error'
        if self.kind!='podcast' and self.process and self.process.poll() is not None:
            if self.kind=='youtube' and self.decoder and self.decoder.poll() not in (0,None):
                self.stop_child()
                self.notice='playback_error'
                return
            if self.kind=='youtube' and self.process.returncode==0 and self.music_queue:
                try:
                    self.music_control(dict(provider='youtube',op='next'))
                except (ValueError, OSError) as exc:
                    logging.warning('Cannot start queued song: %s', exc)
                    self.stop_child()
                    self.notice = 'playback_error'
                return
            if self.process.returncode or self.kind == 'radio':
                self.notice = 'playback_error'
                if self.kind == 'radio':
                    self.retry_at = time.monotonic() + 10
            if self.kind == 'chime':
                self.finish_chime()
            else:
                self.stop_child()
        self.resume_music()
        if self.radio and not self.process and time.monotonic() >= self.retry_at:
            if self.selected:
                ok = self.play('radio', self.selected['url'], self.level('radio_volume'))
            else:
                _, url, _ = STATIONS[self.settings['station']]
                ok = self.play('radio', url, self.level('radio_volume'))
            if not ok:
                self.retry_at = time.monotonic() + 5

    def snapshot(self):
        inputs, outputs = usb_endpoints('c'), usb_endpoints('p')
        source = resolve_endpoint(inputs, self.settings['audio_in'])
        sink = resolve_endpoint(outputs, self.settings['audio_out'])
        output_pcm = self.bluetooth.pcm() if self.bluetooth.address else sink['pcm'] if sink else None
        public = {k: v for k, v in self.settings.items() if not k.startswith('quiet_') or k == 'quiet_mode'}
        public.update({key: self.level(key) for key in VOLUMES})
        public.update(self.cues.snapshot())
        public['fan_reference'] = self.fan_check.reference
        return public | dict(version=VERSION, quiet_limit=QUIET_LIMIT, podcast=self.pods.status(self),music_player=dict(track=self.music_track,position=(self.music_frames+self.monitor.frames)//48000 if self.kind=='youtube' else 0,paused=self.music_paused,queue=list(self.music_queue),previous=bool(self.music_history)), spotify_install=self.spotify_install, spotify_installable=os.uname().machine in ('aarch64','arm64') if hasattr(os,'uname') else False, music_backends={'spotify': spotify_binary().is_file(), 'youtube': YOUTUBE_TOOL.is_file()}, audio_inputs=inputs, audio_outputs=outputs, resolved_input=source,
                                    resolved_usb_output=sink, output_pcm=output_pcm, radio=self.radio, playing=self.kind or '',
                                    active_station=self.selected['id'] if self.selected else self.settings['station'],
                                    favorites=list(self.favorites),
                                    active_art=radio_art(self.selected or {}),
                                    speaker=output_pcm is not None, notice=self.notice,
                                    bluetooth_output=self.bluetooth.address,
                                    bluetooth_name=self.bluetooth.name,
                                    active_name=self.selected['name'] if self.selected else STATIONS[self.settings['station']][0],
                                    microphones=[row['pcm'] for row in inputs], usb_inputs=usb_input_devices(),
                                    usb_import=self.usb_import.snapshot(),
                                    preview_event=self.preview_event if self.process and self.process.poll() is None else '',
                                    stations=[{'id': key, 'name': station[0]}
                                              for key, station in STATIONS.items()])

    def local_stations(self, command):
        country = command.get('country')
        if not isinstance(country, str) or not re.fullmatch('[A-Z]{2}|WORLD', country):
            raise ValueError('Invalid country')
        with self.lock:
            cached = self.regional.get(country)
            if cached and time.monotonic() - cached[0] < 1800:
                return cached[1]
        worldwide = country == 'WORLD'
        rows, _ = catalog_page('world' if worldwide else 'country', country, 0, limit=48)
        public = [{'id': row['id'], 'name': row['name'], **radio_art(row)} for row in rows]
        if worldwide:
            for item, row in zip(public, rows):
                item['countrycode'] = row.get('countrycode', '')
        with self.lock:
            self.regional[country] = (time.monotonic(), public, {r['id']: r for r in rows})
            while len(self.regional) > 6:
                del self.regional[next(iter(self.regional))]
        return public

    def regional_station(self, key):
        return next((data[key] for _, _, data in self.regional.values() if key in data), None)

    def catalog_command(self, command):
        mode, query, offset = (command.get(k) for k in ('mode', 'query', 'offset'))
        if (mode not in ('search', 'countries', 'country', 'favorites') or
                not isinstance(query, str) or len(query) > 64 or type(offset) is not int or
                not 0 <= offset <= 16000 or offset % PAGE_SIZE or
                (mode == 'country' and not re.fullmatch(r'[A-Z]{2}', query)) or
                (mode == 'search' and not query.strip())):
            raise ValueError('Invalid radio search')
        ticket = self.catalog['ticket'] + 1
        if mode == 'favorites':
            rows = [{'id': key, 'name': name, 'saved': True} for key, (name, _, _) in STATIONS.items()
                    if key in self.favorites]
            rows.extend({'id': key, 'name': row['name'], 'saved': True, **radio_art(row)}
                        for key, row in self.favorites.items() if key not in STATIONS)
            self.catalog = {'status': 'ok', 'ticket': ticket, 'items': rows[offset:offset + PAGE_SIZE],
                            'more': offset + PAGE_SIZE < len(rows)}
        elif self.catalog_busy:
            return {'status': 'busy', 'ticket': ticket}
        else:
            self.catalog_busy = True
            self.catalog = {'status': 'loading', 'ticket': ticket}
            threading.Thread(target=self.fetch_catalog, args=(ticket, mode, query, offset),
                             daemon=True).start()
        return self.catalog_public()

    def fetch_catalog(self, ticket, mode, query, offset):
        try:
            rows, more = catalog_page(mode, query, offset)
        except (OSError, ValueError):
            result = {'status': 'error', 'ticket': ticket}
        else:
            with self.lock:
                for row in rows:
                    if 'url' in row:
                        self.found[row['id']] = row
                while len(self.found) > 96:
                    del self.found[next(iter(self.found))]
                result = {'status': 'ok', 'ticket': ticket, 'more': more,
                          'items': [{'id': row['id'], 'name': row['name'], **radio_art(row)} for row in rows]}
        with self.lock:
            if self.catalog['ticket'] == ticket:
                self.catalog = result
            self.catalog_busy = False

    def catalog_public(self):
        return {key: self.catalog[key] for key in ('status', 'ticket', 'items', 'more')
                if key in self.catalog}

    def command(self, command):
        if not isinstance(command, dict):
            raise ValueError('Invalid command')
        action = command.get('action')
        if action == 'podcast':
            self.pods.control(self,command)
        elif action == 'spotify_install':
            if not hasattr(os,'uname') or os.uname().machine not in ('aarch64','arm64'):
                raise ValueError('ARM64 required')
            if not spotify_binary().is_file() and self.spotify_install != 'installing':
                self.spotify_install = 'installing'
                threading.Thread(target=self.install_spotify,daemon=True).start()
        elif action == 'spotify_logout':
            if self.kind == 'spotify' or (self.pending_music and self.pending_music[0]=='spotify'):
                self.stop_child()
            (self.data / 'spotify-state.json').unlink(missing_ok=True)
        elif action == 'music_control':
            self.music_control(command)
        elif action == 'music':
            self.start_music(command.get('provider'), command.get('link',''))
        elif action == 'music_stop':
            if self.pending_music or self.kind in ('spotify','youtube'):
                self.stop_child()
        elif action == 'usb_import_start':
            self.usb_import.start()
        elif action == 'usb_import_cancel':
            self.usb_import.abort()
        elif action == 'set' and isinstance(command.get('key'), str):
            if command['key'] == 'station' and self.valid('station', command.get('value')):
                self.selected = None
            if command['key'] == 'reconnect_address':
                raise ValueError('Use the Bluetooth panel')
            key, value = command['key'], command.get('value')
            if key in ('audio_in', 'audio_out') and value:
                if not resolve_endpoint(usb_endpoints('c' if key == 'audio_in' else 'p'), value):
                    raise ValueError('USB endpoint unavailable')
            before = {name: self.level(name) for name in VOLUMES}
            changed = self.settings.get(key) != value
            if key in VOLUMES and 'quiet_mode' in command and command['quiet_mode'] is not self.settings['quiet_mode']:
                raise ValueError('Volume profile changed')
            self.save(key, value)
            if key in VOLUMES:
                changed = before[key] != self.level(key)
            if changed and key == 'quiet_mode':
                if self.kind == 'chime' and value and before['volume'] > self.level('volume'):
                    self.finish_chime()
                elif self.kind in ('radio', 'podcast', 'youtube', 'spotify'):
                    level_key = 'music_volume' if self.kind in ('youtube', 'spotify') else 'radio_volume'
                    if before[level_key] != self.level(level_key):
                        self.restart_output()
            if changed and key in ('radio_volume','equalizer') and self.kind=='podcast':
                self.pods.start_episode(self,self.pods.current,self.pods.position(self))
            if changed and key in ('music_volume','equalizer') and self.kind in ('spotify','youtube'):
                self.restart_output()
            if key == 'audio_out' and changed and not self.bluetooth.address:
                self.restart_output()
        elif action == 'preview' and command.get('event') in EVENTS + OPTIONAL_CUES:
            event = command['event']
            if self.preview_event == event and self.process and self.process.poll() is None:
                self.finish_chime()
            elif self.chime(event):
                self.preview_event = event
        elif action == 'radio' and type(command.get('enabled')) is bool:
            enabled = command['enabled']
            if 'station' in command:
                station = command['station']
                if not isinstance(station, str):
                    raise ValueError('Invalid radio station')
                builtin = station in STATIONS
                row = self.found.get(station) or self.favorites.get(station) or self.regional_station(station)
                if not builtin and not row and (not self.selected or self.selected['id'] != station):
                    raise ValueError('Unknown radio station')
            if enabled and self.output_pcm() is None:
                self.notice = 'no_speaker'
                return
            if enabled and (self.pending_music or self.kind in ('spotify','youtube','podcast') or self.pods.current):
                self.stop_child()
            if 'station' in command:
                active = self.selected['id'] if self.selected else self.settings['station']
                if enabled and station != active:
                    if self.kind == 'radio':
                        self.stop_child()
                    self.selected = None if builtin else row
                    if builtin:
                        self.save('station', station)
                if not enabled and station != active:
                    return
            self.radio = enabled
            self.retry_at = 0
            if not self.radio:
                if self.kind == 'radio':
                    self.stop_child()
                self.notice = ''
        elif action == 'favorite' and type(command.get('enabled')) is bool:
            key = command.get('station')
            if not isinstance(key, str):
                raise ValueError('Invalid favorite')
            favorites = dict(self.favorites)
            if command['enabled']:
                row = self.found.get(key) or self.favorites.get(key) or self.regional_station(key)
                if key in STATIONS:
                    row = {'id': key}
                if not row or (len(favorites) >= 50 and key not in favorites):
                    raise ValueError('Cannot save station')
                favorites[key] = row
            else:
                favorites.pop(key, None)
            self.store(self.settings, favorites)
            self.favorites = favorites
        else:
            raise ValueError('Invalid command')
        self.tick()


class Handler(BaseHTTPRequestHandler):
    def handle(self):
        # A reload cancels pending requests, including the continuous meter.
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def stream_pcm(self):
        # One byte identifies the source, then 2048 stereo s16le frames.
        # Zero is an idle heartbeat with no payload. Never queue old windows.
        audio=self.server.audio
        sources={'radio':1,'spotify':2,'youtube':3,'podcast':4,'chime':5}
        self.close_connection=True
        self.connection.settimeout(2)
        self.connection.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        self.connection.setsockopt(socket.SOL_SOCKET,socket.SO_SNDBUF,16384)
        self.send_response(200)
        self.send_header('Content-Type','application/octet-stream')
        self.send_header('X-Audio-Stream','pcm-v1')
        self.send_header('Cache-Control','no-store, no-transform')
        self.send_header('X-Accel-Buffering','no')
        self.end_headers()
        last=None
        try:
            while True:
                monitor=audio.monitor
                with monitor.updated:
                    if last is monitor.latest:
                        monitor.updated.wait_for(lambda: last is not monitor.latest,timeout=.2)
                    current=monitor.latest
                source=sources.get(audio.kind,0)
                if monitor is not audio.monitor:
                    continue
                stamp,block=current
                if source and current is not last and time.monotonic()-stamp<.25:
                    self.wfile.write(bytes([source])+block)
                elif not source:
                    self.wfile.write(b'\0')
                elif select.select([self.connection], [], [], 0)[0]:
                    # Client went away during a stall. While a source is live,
                    # let the meter decay naturally instead of signalling stop.
                    break
                last=current
        except OSError:
            return


    def pointer_events(self):
        device = next((d for d in usb_input_devices(include_nodes=True)
                       if d['kind'] == 'pointer'), None)
        if device is None:
            self.reply(404, {})
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        event = struct.Struct('@llHHi')
        pending = {}
        try:
            with open('/dev/input/' + device['node'], 'rb', buffering=0) as source:
                os.set_blocking(source.fileno(), False)
                heartbeat = time.monotonic()
                while True:
                    now = time.monotonic()
                    if now >= heartbeat:
                        self.wfile.write(b': heartbeat\n\n')
                        heartbeat = now + 1
                    if not select.select([source], [], [], max(0, heartbeat - now))[0]:
                        continue
                    data = source.read(event.size * 32)
                    if data is None:
                        continue
                    if not data:
                        return
                    for _, _, kind, code, value in event.iter_unpack(data):
                        if kind == 2 and code in (0, 1, 8):
                            field = {0: 'x', 1: 'y', 8: 'wheel'}[code]
                            pending[field] = pending.get(field, 0) + value
                        elif kind == 1 and code == 272 and value == 1:
                            pending['click'] = True
                        elif kind == 0 and code == 3:  # SYN_DROPPED
                            pending.clear()
                        elif kind == 0 and code == 0 and pending:
                            self.wfile.write(f'data: {json.dumps(pending)}\n\n'.encode())
                            pending.clear()
        except OSError:
            return

    def controller_events(self):
        import fcntl

        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Connection', 'close')
        self.end_headers()
        event = struct.Struct('@llHHi')
        try:
            devices = (d for d in usb_input_devices(include_nodes=True) if d['kind'] == 'joystick')
            device = next(devices, None)
            if device is None:
                return
            buttons = {544: 'up', 545: 'down', 546: 'left', 547: 'right'}
            buttons.update({305: 'activate', 306: 'back'} if device['dualsense']
                           else {304: 'activate', 305: 'back'})
            with open('/dev/input/' + device['node'], 'rb', buffering=0) as source:
                os.set_blocking(source.fileno(), False)
                axes = {}
                for code in (0, 1):
                    try:
                        info = bytearray(24)
                        fcntl.ioctl(source, 0x80184540 + code, info, True)  # EVIOCGABS
                        _, low, high, *_ = struct.unpack('=6i', info)
                        if high > low:
                            axes[code] = (low + high) / 2, (high - low) / 2
                    except OSError:
                        pass
                previous = {}
                heartbeat = time.monotonic()
                while True:
                    now = time.monotonic()
                    if now >= heartbeat:
                        self.wfile.write(b': heartbeat\n\n')
                        heartbeat = now + 1
                    if not select.select([source], [], [], max(0, heartbeat - now))[0]:
                        continue
                    data = source.read(event.size * 32)
                    if data is None:
                        continue
                    if not data:
                        return
                    for _, _, kind, code, value in event.iter_unpack(data):
                        action = None
                        if kind == 1 and value in (0, 1):
                            payload = dict(button=code, pressed=bool(value),
                                           action=buttons.get(code) if value else None)
                            self.wfile.write(f'event: button\ndata: {json.dumps(payload)}\n\n'.encode())
                        elif kind == 3 and (code in axes or code in (16, 17)):
                            center, span = axes.get(code, (0, 1))
                            position = (value - center) / span
                            direction = 1 if position > .55 else -1 if position < -.55 else 0
                            if direction and direction != previous.get(code):
                                action = (('left', 'right') if code in (0, 16) else
                                          ('up', 'down'))[direction > 0]
                            previous[code] = direction
                        if action:
                            self.wfile.write(f'data: {action}\n\n'.encode())
        except OSError:
            return

    def setup(self):
        self.request.settimeout(3)
        super().setup()

    def local_host(self):
        host = self.headers.get('Host', '')
        address, _, port = host.rpartition(':')
        try:
            ip = ipaddress.IPv4Address(address)
        except ValueError:
            return False
        return str(ip) == self.connection.getsockname()[0] and port == str(self.server.server_port)

    def accepts_gzip(self):
        for item in self.headers.get('Accept-Encoding', '').lower().split(','):
            encoding, *options = item.strip().split(';')
            if encoding.strip() == 'gzip':
                try:
                    return all(float(opt.split('=', 1)[1]) > 0 for opt in options
                               if opt.strip().startswith('q='))
                except ValueError:
                    return False
        return False

    def send(self, code, data, mime='application/json', source=None, compressed=False):
        self.send_response(code)
        self.send_header('Content-Type', mime)
        if compressed:
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
        if source:
            self.send_header('X-Audio-Source',source)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.end_headers()
        self.wfile.write(data)

    def reply(self, code, value):
        self.send(code, json.dumps(value, ensure_ascii=False).encode('utf-8'))

    def do_GET(self):
        if not self.local_host():
            self.reply(403, {})
        elif self.path == '/':
            compressed = self.accepts_gzip()
            self.send(200, compressed_panel() if compressed else WEB.encode(), 'text/html; charset=utf-8',
                      compressed=compressed)
        elif urlsplit(self.path).path == '/fluidd-health.svg':
            self.send(200, b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>',
                      'image/svg+xml')
        elif self.path.startswith('/skins/'):
            name = self.path[len('/skins/'):]
            compressed = self.accepts_gzip()
            asset = skin_asset(name, compressed)
            if asset is None:
                self.reply(404, {})
            else:
                self.send(200, asset, 'text/javascript' if name.endswith('.js') else 'text/plain',
                          compressed=compressed)
        elif self.path == '/state':
            with self.server.audio.lock:
                snapshot = self.server.audio.snapshot()
            self.reply(200, snapshot)
        elif self.path == '/monitor.pcm':
            if self.headers.get('X-Audio-Stream')=='pcm-v1':
                return self.stream_pcm()
            audio=self.server.audio
            monitor=audio.monitor
            source=audio.kind
            frame=monitor.frame() if monitor is audio.monitor else b''
            self.send(200 if frame else 204, frame, 'application/octet-stream',source)
        elif self.path == '/sounds':
            self.reply(200, self.server.audio.sounds.list())
        elif self.path == '/controller-events':
            self.controller_events()
        elif self.path == '/pointer-events':
            self.pointer_events()
        elif self.path == '/catalog':
            with self.server.audio.lock:
                result = self.server.audio.catalog_public()
            self.reply(200, result)
        else:
            self.reply(404, {})

    def upload_sound(self):
        origin = self.headers.get('Origin')
        if (not self.local_host() or (origin and origin != 'http://' + self.headers['Host'])
                or self.headers.get('Content-Type') != 'application/octet-stream'
                or self.headers.get('Transfer-Encoding')):
            self.reply(403, {})
            return
        self.close_connection = True
        self.connection.settimeout(15)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            name = unquote(self.headers.get('X-U1-Audio-Filename', ''))
            result = self.server.audio.sounds.import_file(name, self.rfile, size)
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            self.reply(400, {'error': str(exc)})
        else:
            self.reply(200, result)

    def do_POST(self):
        if self.path == '/sounds':
            self.upload_sound()
            return
        origin = self.headers.get('Origin')
        if (not self.local_host() or self.path not in ('/command', '/bluetooth')
                or (origin and origin != 'http://' + self.headers['Host'])
                or self.headers.get('Content-Type') != 'application/json'):
            self.reply(403, {})
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 65536:
                raise ValueError('Invalid request size')
            command = json.loads(self.rfile.read(size))
            if not isinstance(command, dict):
                raise ValueError('Invalid command')
            if self.path == '/bluetooth':
                self.reply(200, self.bluetooth_command(command))
                return
            if command.get('action') == 'podcast_lookup':
                self.reply(200,self.server.audio.pods.browse(command))
                return
            if command.get('action') == 'podcast_library':
                with self.server.audio.lock:
                    library=json.loads(json.dumps(self.server.audio.pods.db))
                library.pop('upcoming',None)
                self.reply(200,library)
                return
            if command.get('action') == 'regional':
                stations = self.server.audio.local_stations(command)
                try:
                    self.reply(200, stations)
                except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                    pass
                return
            if command.get('action') == 'music_query':
                self.reply(200,self.server.audio.music_query(command))
                return
            if command.get('action') == 'fan_check':
                audio = self.server.audio
                self.reply(200, audio.fan_check.run(audio, command.get('op')))
                return
            if command.get('action') == 'check_input':
                audio = self.server.audio
                with audio.lock:
                    source = resolve_endpoint(usb_endpoints('c'), audio.settings['audio_in'])
                if source is None:
                    raise ValueError('USB input unavailable')
                try:
                    if not audio.fan_check.lock.acquire(blocking=False):
                        raise OSError(errno.EBUSY, 'Microphone busy')
                    try:
                        sample = check_microphone(source['pcm'])
                    finally:
                        audio.fan_check.lock.release()
                except OSError as exc:
                    if exc.errno != errno.EBUSY:
                        raise
                    sample = {'busy': True, 'device': source['pcm']}
                self.reply(200, sample)
                return
            with self.server.audio.lock:
                if command.get('action') == 'catalog':
                    snapshot = self.server.audio.catalog_command(command)
                else:
                    self.server.audio.command(command)
                    snapshot = self.server.audio.snapshot()
        except (ValueError, OSError) as exc:
            self.reply(400, {'error': str(exc)})
        else:
            self.reply(200, snapshot)

    def bluetooth_command(self, command):
        audio = self.server.audio
        bluetooth = audio.bluetooth
        action, address = command.get('action'), command.get('address')
        if action in ('usb', 'auto'):
            with audio.lock:
                target = bluetooth.address if action == 'auto' and command.get('enabled') is True else ''
                if action == 'auto' and command.get('enabled') is True and not target:
                    raise ValueError('Connect a speaker first')
                audio.save('reconnect_address', target)
                bluetooth.selection_epoch += 1
                if action == 'usb':
                    audio.select_output(None)
                return {'output': bluetooth.address}
        if action not in ('scan', 'pair'):
            raise ValueError('Invalid Bluetooth command')
        if action == 'pair' and (not isinstance(address, str) or not re.fullmatch(bluetooth.ADDRESS, address)):
            raise ValueError('Invalid Bluetooth address')
        if not bluetooth.lock.acquire(blocking=False):
            raise ValueError('Bluetooth is busy')
        try:
            epoch = bluetooth.selection_epoch
            result = asyncio.run(bluetooth.operate(action, address))
            with audio.lock:
                if action == 'pair' and epoch == bluetooth.selection_epoch and result.get('address') == address:
                    audio.save('reconnect_address', address if command.get('enabled') is True else '')
                    audio.select_output(address, result.get("name"))
                result['output'] = bluetooth.address
            return result
        finally:
            bluetooth.lock.release()

    def log_message(self, *_args):
        pass


WEB = """<!doctype html><html lang="en" data-skin="native"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>U1 Audio</title>
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxMjggMTI4IiB3aWR0aD0iMTI4IiBoZWlnaHQ9IjEyOCIgcm9sZT0iaW1nIiBhcmlhLWxhYmVsPSJVMSBBdWRpbyI+DQogIDxyZWN0IHg9IjEiIHk9IjEiIHdpZHRoPSIxMjYiIGhlaWdodD0iMTI2IiByeD0iMzAiIGZpbGw9IiMxMjEyMTciIHN0cm9rZT0iIzMxMzEzNyIgc3Ryb2tlLXdpZHRoPSIyIi8+DQogIDxnIGZpbGw9Im5vbmUiIHN0cm9rZS1saW5lY2FwPSJyb3VuZCI+DQogICAgPHBhdGggZD0iTTI1IDM3VjY5YTI2IDI2IDAgMCAwIDUyIDBWMzciIHN0cm9rZT0iI2ZmZjllZiIgc3Ryb2tlLXdpZHRoPSIxMiIvPg0KICAgIDxwYXRoIGQ9Ik00MyA0OXYxNG0xNi0zMHY0MyIgc3Ryb2tlPSIjZmY1NjM4IiBzdHJva2Utd2lkdGg9IjkiLz4NCiAgICA8cGF0aCBkPSJtOTMgNDYgMTItOXY1NyIgc3Ryb2tlPSIjZmY1NjM4IiBzdHJva2UtbGluZWpvaW49InJvdW5kIiBzdHJva2Utd2lkdGg9IjEyIi8+DQogIDwvZz4NCjwvc3ZnPg==">
<link rel="preload" href="/skins/labels.js" as="script">
<link rel="preload" href="/skins/console.js" as="script">
<link rel="preload" href="/skins/meter.js" as="script">
<style id="startup">html{background:#10141a!important}body{visibility:hidden!important}</style>
<script>
function revealAudioPanel(){document.getElementById('startup')?.remove()}
document.addEventListener('DOMContentLoaded',revealAudioPanel,{once:true});
</script>
<noscript><style>body{visibility:visible!important}</style></noscript>
<style>
:root{color-scheme:dark;--ink:#f3f6f8;--muted:#bdcbd3;--line:#617582;--accent:#ffba79;accent-color:var(--accent)}
*{box-sizing:border-box}
body{font:16px/1.5 system-ui,sans-serif;background:#10171c;color:var(--ink);margin:1.5rem auto;padding:0 1rem;max-width:42rem;overflow-wrap:anywhere}
section,dialog{background:#1b262e;color:var(--ink);border:1px solid #354650;border-radius:16px;padding:1.2rem}
section{margin:1rem 0}
dialog{width:min(30rem,94vw);max-height:92dvh;box-shadow:0 16px 64px #0009}
dialog::backdrop{background:#060b10bf}
h1,h2{margin:0 0 .8rem;line-height:1.25}h2{font-size:1.2rem;font-weight:650}
label,nav,form,.result,dialog p:last-of-type{display:flex;align-items:center;gap:.6rem;margin:.7rem 0}
nav,form,.result,dialog p:last-of-type{flex-wrap:wrap}
label span{flex:0 1 9rem}label input[type=checkbox]+span{flex:auto}
button,select,input{font:inherit;min-width:0;max-width:100%}
button,select,input[type=search]{min-height:44px;padding:.55rem .85rem;color:var(--ink);background:#283943;border:1px solid var(--line);border-radius:9px}
select,option,input[type=search]{background:#111c23;color:#f5f8fa}
select,input[type=range],input[type=search]{flex:1}
input[type=search]{min-width:8rem}
input::placeholder{color:#bdcbd3;opacity:1}
input[type=checkbox]{width:21px;height:21px;margin:0;cursor:pointer}
button{cursor:pointer;margin-block:.15rem;font-weight:550}
button:hover:enabled{border-color:var(--accent)}
button[aria-pressed=true]{border-color:var(--accent);color:var(--accent)}
#pairBluetooth:enabled,#radio:enabled,#usbOk:enabled,#importSounds:enabled{background:var(--accent);color:#231a11;border-color:var(--accent)}
button:disabled{background:#253039;color:#acbac4;border-color:#485863;cursor:default;opacity:1}
:focus-visible{outline:3px solid #83d8ff;outline-offset:3px}
#status{color:var(--accent)}#bluetoothStatus,#usbStatus,#soundStatus,#usbInputs{color:var(--muted)}
#bluetoothDialog label:has(select){display:grid;grid-template-columns:minmax(0,1fr);gap:.3rem}
#bluetoothDevices,progress{width:100%}
dialog p:last-of-type{margin-bottom:0}
.result span{flex:1;min-width:9rem}
#results.countryGrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,76px),1fr));gap:6px;margin-top:12px}
#results.countryGrid .result{display:block;border:0;padding:0;margin:0;min-width:0}
#results.countryGrid button{display:flex;align-items:center;justify-content:center;gap:6px;width:100%;height:100%;min-height:44px;margin:0;padding:5px 2px;line-height:1.25;font-size:14px;white-space:nowrap}
#results.countryGrid img{width:24px;flex:none;height:auto;border-radius:2px;box-shadow:0 0 0 1px #8884}
@media(max-width:390px){#results.countryGrid{grid-template-columns:repeat(auto-fit,minmax(66px,1fr));gap:5px}#results.countryGrid button{font-size:13px;gap:4px}#results.countryGrid img{width:21px}}

.radioLogo{display:none}
.result span:has(bdi){display:flex;align-items:center;gap:10px;min-width:0}
.result bdi{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-height:1.3;overflow:hidden;overflow-wrap:anywhere;min-width:0}
.result .radioLogo.ready{flex:none;display:inline-block;width:42px;height:42px;vertical-align:middle;object-fit:contain;background:#fff;border-radius:6px;margin-inline-end:0}
@media(max-width:540px){
 body{margin:.75rem auto;padding:0 .65rem}
 section,dialog{padding:.9rem}
 #events .eventRow{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.25rem .5rem}
 #events .eventRow label,.result span{grid-column:1/-1}
 .result:has(span){display:grid;grid-template-columns:auto minmax(0,1fr)}
 label span{flex-basis:35%}
}
#usbCursor{position:fixed;pointer-events:none;z-index:2147483647;width:13px;height:13px;
border:2px solid white;border-radius:50%;box-shadow:0 0 0 2px #111;transform:translate(-50%,-50%)}

header h1{letter-spacing:-.035em}
section,dialog{box-shadow:0 4px 18px #0002}
section h2{font-size:1.16rem}
section p:empty,nav:empty{display:none}
#events .eventRow{display:flex;align-items:center;gap:.6rem;margin:.7rem 0;padding-bottom:.5rem;border-bottom:1px solid #34434c}
#events select{width:100%}
#events button{min-width:6rem}
.eventRow label{flex:0 1 9rem;margin:0}
@media(max-width:540px){#events .eventRow{display:grid}}
#events+label,section label:has(input[type=range]){margin-bottom:0}
output{min-width:3.4rem;text-align:end;font-variant-numeric:tabular-nums}
input[type=range]{height:36px;margin:0}
.result{padding:.7rem 0;border-top:1px solid #34434c}
.result button,dialog button{overflow-wrap:anywhere}
dialog button{flex:1 1 42%}
dialog label:has(input[type=checkbox]){padding:.75rem 0;cursor:pointer}
dialog progress{height:1rem}
#usbStatus,#soundStatus{white-space:pre-line}
#bluetoothDevices{min-width:0}
#status{border-inline-start:3px solid var(--accent);padding-inline-start:.75rem}
@media(min-width:960px){
 body{max-width:70rem}
 main{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1.25rem}
 section{margin:0 0 1rem}
 #events .eventRow label{flex-basis:7rem}

}

.output,.player{display:flex;align-items:center;gap:1rem}
.output{justify-content:space-between;flex-wrap:wrap;margin:1rem 0}
.output>div,.output label,.output select{min-width:0;max-width:100%}
.output h2{font-size:.95rem;color:var(--muted);margin-bottom:.15rem}
.output strong,.player strong{font-size:1.3rem}
#autoState,#playState{color:var(--muted);font-size:.9rem}
#status:empty{display:none}
.player{padding:1rem;background:#122029;border-radius:12px;margin-bottom:1rem}
#playerToggle{width:58px;height:58px;flex:none;border-radius:50%;background:var(--accent);color:#20180f;border:0;display:grid;place-items:center}
[data-icon]::before{content:"";display:inline-block;width:1.18em;height:1.18em;vertical-align:-.22em;margin-inline-end:.42em;background:currentColor;mask:var(--icon) center/contain no-repeat}
h2[data-icon]::before{color:var(--accent)}
#playerToggle::before{margin:0;width:28px;height:28px}
@media(max-width:540px){.output button{width:100%}.eventRow button{padding-inline:.55rem}}
[data-icon="speaker"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='none' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M3 9h4l5-4v14l-5-4H3z M16 8q4 4 0 8 M19 5q7 7 0 14'/%3E%3C/svg%3E")}
[data-icon="bluetooth"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='none' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M6 6l12 11-6 5V2l6 5L6 18'/%3E%3C/svg%3E")}
[data-icon="usb"]{--icon:url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%2020%2020%22%3E%3Cpath%20d%3D%22M10%201%206.8%205.5h6.4Z%22/%3E%3Cpath%20fill%3D%22none%22%20stroke%3D%22black%22%20stroke-width%3D%221.8%22%20d%3D%22M10%204v13M4%207v2c0%203%206%202%206%206M16%205v2c0%203-6%202-6%206%22/%3E%3Ccircle%20cx%3D%224%22%20cy%3D%227%22%20r%3D%222%22/%3E%3Crect%20x%3D%2214%22%20y%3D%223%22%20width%3D%224%22%20height%3D%224%22%20rx%3D%22.45%22/%3E%3Ccircle%20cx%3D%2210%22%20cy%3D%2217%22%20r%3D%222.45%22/%3E%3C/svg%3E")}
[data-icon="usb"]::before{width:20px;height:20px;vertical-align:middle;flex-shrink:0;transform:translateY(-1px)}
[data-icon="plus"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='none' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M12 5v14M5 12h14'/%3E%3C/svg%3E")}
[data-icon="heart"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='none' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M12 21 3 12C-2 5 7 0 12 7c5-7 14-2 9 5Z'/%3E%3C/svg%3E")}
[data-icon="search"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='none' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0m-2 5 6 6'/%3E%3C/svg%3E")}
[data-icon="play"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='black' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M7 4v16l13-8Z'/%3E%3C/svg%3E")}
[data-icon="stop"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='black' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M5 5h14v14H5Z'/%3E%3C/svg%3E")}
[data-icon="bell"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='none' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M4 17h16l-2-4V9a6 6 0 0 0-12 0v4zM10 20q2 3 4 0'/%3E%3C/svg%3E")}
[data-icon="music"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='none' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M9 17V6l11-3v12M9 17a3 3 0 1 1-6 0 3 3 0 0 1 6 0M20 15a3 3 0 1 1-6 0 3 3 0 0 1 6 0'/%3E%3C/svg%3E")}
[data-icon="radio"]{--icon:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='none' stroke='black' stroke-width='1.9' stroke-linecap='round' stroke-linejoin='round' d='M3 8h18v12H3zM4 8l14-6M15 14a3 3 0 1 1-6 0 3 3 0 0 1 6 0M6 11h1'/%3E%3C/svg%3E")}
/* Bundled skins share the same controls, API and translation keys. */
header,.cardHeading,.panelOptions{display:flex;align-items:center;justify-content:space-between;gap:.75rem;flex-wrap:wrap}
header h1,.cardHeading h2{margin:0}
.panelOptions{min-width:0;max-width:100%}.panelOptions label{min-width:0;max-width:100%;margin:0}
[hidden]{display:none!important}
main{display:grid;grid-template-columns:minmax(0,1fr);gap:1rem}
main>section{min-width:0;margin:0}
[data-skin="native"]{--accent:#ffb36b;--muted:#b5c3cb;--ink:#f2f5f7;--line:#536570}
[data-skin="native"] body{background:#10171b}
[data-skin="native"] header{padding-bottom:.8rem;border-bottom:1px solid #35444d}
[data-skin="native"] .output{background:#202d34;border-inline-start:4px solid var(--accent)}
[data-skin="native"] .player{background:#121c22;border:1px solid #384952}
.radioGroup{display:grid;min-width:0;gap:1rem}
.radioGroup>section{min-width:0;margin:0}
@media(min-width:960px){
 main{grid-template-columns:repeat(2,minmax(0,1fr));align-items:start}
 main>.radioGroup{grid-row:span 2}
}
html[data-skin="tape"]{--surface:#f4efe5;--page:#e9e3d6;--ink:#221f1b;--accent:#863918}
html[data-skin="phosphor"]{--surface:#16251f;--page:#101b18;--ink:#dcf4df;--accent:#a5eb90}
html[data-skin="night"]{--surface:#222231;--page:#181822;--ink:#f2effa;--accent:#ffac6e}
html[data-skin="kiln"]{--surface:#faf7ef;--page:#ece7de;--ink:#252321;--accent:#963518}
html[data-skin="shortwave"]{--surface:#2d2c22;--page:#22221b;--ink:#f7edd1;--accent:#ffcb70}
html[data-skin="contour"]{--surface:#242034;--page:#1a1725;--ink:#f5eefe;--accent:#e6a8ff}
html[data-skin="waterfall"]{--surface:#103640;--page:#071e2c;--ink:#e0fff8;--accent:#77e9db}
html[data-skin="vector"]{--surface:#f5f9fa;--page:#e5edf1;--ink:#132b37;--accent:#006a86}
html[data-skin="layers"]{--surface:#1a2c31;--page:#101b22;--ink:#effbea;--accent:#a1ffe0}
html[data-skin="studio"]{--surface:#44392f;--page:#332c25;--ink:#fff1dc;--accent:#ffbe76}
html[data-skin="circuit"]{--surface:#0e202d;--page:#060e16;--ink:#dcfaff;--accent:#64ecff}

.nativeMeter{margin-inline-start:auto;display:none;font:11px monospace;color:var(--muted)}
html[data-skin="native"] .nativeMeter{display:block}
.nativeMeter div{display:flex;align-items:center;gap:.4rem;margin:.25rem}
.nativeMeter i{display:block;width:clamp(2rem,7vw,5rem);height:5px;background:#35444d}
.nativeMeter i::after{content:"";display:block;width:100%;height:100%;background:var(--accent);transform-origin:left;transform:scaleX(var(--level,0))}
.nativeScope{display:none;grid-column:1/-1;width:100%;min-width:0;box-sizing:border-box;padding:.55rem .75rem .45rem;border:1px solid #35433d;border-radius:.65rem;background:linear-gradient(160deg,#192722,#101c19)}
html[data-skin="native"] .nativeScope{display:block}
.nativeScope canvas{display:block;width:100%;height:clamp(4.5rem,8vw,7.5rem);background:repeating-linear-gradient(to right,#c4d9ce13 0 1px,transparent 1px 8.33333%),repeating-linear-gradient(to top,#c4d9ce13 0 1px,transparent 1px 25%);border-bottom:1px solid #607c6f}
.nativeScopeScale{display:flex;justify-content:space-between;margin-top:.32rem;color:#a6bcaa;font:500 .64rem/1.2 ui-monospace,monospace;font-variant-numeric:tabular-nums}
#skinHost{margin:1rem 0}#skinHost iframe{display:block;width:100%;border:0;border-radius:12px}
iframe.instrument{aspect-ratio:1100/270}iframe.spatial{height:clamp(210px,45vh,420px)}
html:not([data-skin=native]) body{background:var(--page);max-width:70rem}
html:not([data-skin=native]) section,html:not([data-skin=native]) dialog{background:var(--surface)}
html:not([data-skin=native]) .player{background:var(--page)}
html:not([data-skin=native]) button{color:#eef5f8}
html:not([data-skin=native]) button[aria-pressed=true]{box-shadow:inset 0 0 0 2px var(--accent)}
html:not([data-skin=native]) #playerToggle{color:var(--page)}
html:is([data-skin=tape],[data-skin=kiln],[data-skin=vector]){--muted:#45535a}
html:is([data-skin=tape],[data-skin=kiln],[data-skin=vector]) :is(#pairBluetooth,#radio,#usbOk,#importSounds):enabled{color:white}
@media(min-width:960px){html:not([data-skin=native]) main{grid-template-columns:repeat(2,minmax(0,1fr));align-items:start}}

html[data-skin=layers] body{max-width:none;margin:0;padding:0;height:100vh;height:100dvh;display:flex;flex-direction:column;background:#0d191e}
html[data-skin=layers] header{flex:none;gap:.45rem;padding:.4rem max(.7rem,env(safe-area-inset-right)) .4rem max(.7rem,env(safe-area-inset-left));border-bottom:1px solid #335259;background:#112228}
html[data-skin=layers][data-board-ready] main{display:none}
html[data-skin=layers] #skinHost{margin:0;position:relative;isolation:isolate;overflow:hidden;flex:1;min-height:0;display:flex;flex-direction:column;padding:0 env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);background:radial-gradient(ellipse at 42% 34%,#294548 0%,#13272a 48%,#101d23 88%)}
.layerWorld{position:relative;flex:1;min-height:0;overflow:hidden;perspective:1500px;isolation:isolate}
.layerWorld::before{content:"";position:absolute;inset:42% -20% -25%;transform:rotateX(67deg);background:repeating-linear-gradient(90deg,transparent 0 49px,#80dad92c 50px),repeating-linear-gradient(0deg,transparent 0 49px,#80dad92c 50px);pointer-events:none}
.layerPlane{--tone:#a1ffe0;position:absolute;inset:5% auto auto 1.5%;width:31%;height:84%;padding:0;border:1px solid color-mix(in srgb,var(--tone) 65%,#182b30);border-radius:8px;
 background:linear-gradient(145deg,#293b40,#10252c 75%);box-shadow:-5px 5px #254850,-10px 10px #162c34,0 25px 55px #0006;
 transform:rotateY(-9deg) rotateX(2deg);transition:transform .32s ease,opacity .2s ease,left .35s ease,top .35s ease,width .35s ease,height .35s ease;overflow:hidden}
.layerPlane:nth-child(2){--tone:#deb8ff;left:34.5%;top:8%}
.layerPlane:nth-child(3){--tone:#ffcd8b;left:67.5%;top:11%}
.layerPlane .layerEnter{width:100%;height:100%;margin:0;display:grid;align-content:center;justify-items:start;gap:.45rem;padding:clamp(.65rem,2vw,2rem);background:transparent;border:0;text-align:start}
.layerEnter strong{color:var(--tone);font-size:clamp(1.05rem,2.4vw,2.3rem);line-height:1.05}
.layerEnter small{color:#c4d6db;font-size:.93rem}
.layerBands{display:flex;align-items:end;gap:3px;height:2.5rem;width:100%;margin-top:.5rem}
.layerBands i{flex:1;background:var(--tone);height:100%;transform-origin:bottom;transform:scaleY(var(--v,.04))}
.layerWorld[data-open] .layerPlane:not(.entered){visibility:hidden;opacity:0;pointer-events:none;transform:translateZ(-220px)}
.layerWorld .layerPlane.entered{inset:0;width:100%;height:100%;border-radius:0;transform:translateZ(0);display:flex;flex-direction:column}
.layerPlane .layerTools{padding:.65rem 1rem;display:flex;gap:.8rem;align-items:center;color:var(--tone);border-bottom:1px solid #446067}
.layerContents{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;padding:clamp(.45rem,2vw,1.4rem);scrollbar-color:#658786 #17282c}
.layerContents section{margin:0 0 .65rem}
.layerContents .radioGroup{gap:.15rem}
html[data-skin=layers] #status,html[data-skin=layers] #usbInputs{position:relative;margin:.4rem 0 0}
html[data-skin=layers] #sceneDock{display:none}
html[data-skin=layers] #status:empty{display:none}
.layerPlane .layerTools{flex:none;padding:.25rem .7rem}
.layerContents{min-width:0}
@media(max-width:640px){
 html[data-skin=layers] header h1{font-size:1.35rem}
 html[data-skin=layers] .panelOptions{gap:.3rem;flex-wrap:nowrap}
 html[data-skin=layers] #skinHost{overflow:auto}
 .layerWorld{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));min-height:145px;perspective:none;isolation:auto}
 .layerWorld::before{display:none}
 .layerWorld .layerPlane:not(.entered){position:relative;inset:auto;width:auto;height:auto;min-width:0;min-height:0;margin:6px;transform:none}
 .layerWorld[data-open] .layerPlane:not(.entered){display:none}
 .layerWorld .layerPlane.entered{position:relative;grid-area:1/1/-1/-1;min-height:0;transform:none}
 .layerBands{height:.85rem;margin:0}.layerPlane .layerEnter{gap:.25rem}.layerContents .output label{width:100%}
}
@media(max-width:640px) and (orientation:portrait){
 .layerWorld{grid-template-columns:minmax(0,1fr);grid-template-rows:repeat(3,minmax(0,1fr));min-height:250px}
 .layerWorld .layerPlane:not(.entered){margin-inline:2% 5%}
 .layerWorld .layerPlane:nth-child(2):not(.entered){margin-inline:3.5%}
 .layerWorld .layerPlane:nth-child(3):not(.entered){margin-inline:5% 2%}
}
@media(max-height:500px){
 html[data-skin=layers] header h1{font-size:1.2rem}
 html[data-skin=layers] header{padding-block:.15rem}
 .layerBands{height:.8rem;margin:0}
}
@media(prefers-reduced-motion:reduce){.layerPlane{transition:none}}
header{flex-wrap:nowrap}
header h1{white-space:nowrap}
header .panelOptions{flex-wrap:nowrap;gap:.35rem}
header .panelOptions select{width:auto;min-width:0;max-width:100%;margin:0}
@media(max-width:640px){
 header{gap:.35rem}
 html[data-skin] header h1{font-size:clamp(1rem,4.4vw,1.35rem)}
 header .panelOptions{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(0,1fr);width:min(100%,16rem);flex:0 1 16rem}
 header .panelOptions select{width:100%;padding-inline:.35rem;min-height:2.5rem}
 header .panelOptions:has(#skinOption[hidden]){display:flex;justify-content:flex-end}
 header #skinOption[hidden]+#language{width:auto}
}
 .musicDecks{display:grid;gap:1rem;min-width:0}.deck{--brand:var(--accent);min-width:0;margin:0;padding:1rem;border-top:3px solid var(--brand)}
 #spotifyDeck{--brand:#70ce9e}#youtubeDeck{--brand:#ff8589}.deckHead,.deckMedia,.deckTools,.deckSearch,.deckLibrary{display:flex;align-items:center;gap:.45rem}
 .deckHead{justify-content:space-between}.deckHead h2,.deck p{margin:0}.deckMedia{padding:.75rem 0;gap:.75rem}
 .deckArt{width:3.75rem;height:3.75rem;flex:none;display:grid;place-items:center;overflow:hidden;border-radius:.65rem;background:var(--line,#35434b);color:var(--brand);font-size:1.75rem}
 .deckArt img{width:100%;height:100%;object-fit:cover}.deckMedia>div:last-child{min-width:0;overflow-wrap:anywhere}
 .deckTools,.deckLibrary{flex-wrap:wrap;margin:.45rem 0}.deckSearch input{width:0;min-width:0;flex:1}
 .deckResults{max-height:17rem;overflow:auto}.deckRow{display:flex;gap:.3rem;align-items:center;padding:.3rem 0;border-bottom:1px solid var(--line,#35434b)}
 .deckRow button:first-child{min-width:0;flex:1;text-align:start;overflow-wrap:anywhere}.deck button{min-height:2.55rem}
 .deck progress,.deck input[type=range]{width:100%;accent-color:var(--brand)}.deckTime,.deckArtist,.deckStatus{color:var(--muted);font-size:.85rem}
 #spotifyDeck{--brand:#70ce9e;--disc-label:#91bb9b}
 #youtubeDeck{--brand:#ff8984;--disc-label:#d59a87}
 .deck.deck{border-top-width:1px}
 .deckHead h2{display:flex;align-items:center;gap:.62rem;letter-spacing:-.035em}
 .deckHead h2::before{content:"";flex:none;width:.65rem;height:.65rem;border-radius:50%;background:var(--brand);box-shadow:0 0 0 3px color-mix(in srgb,var(--brand) 13%,transparent)}
 .deckHeading .deckConnection:empty,.deckError:empty{display:none}
 #spotifyDeck .deckHeading{container-type:inline-size}
 #spotifyDeck .deckError{flex:1 1 0;min-width:0;color:var(--ink);font-size:.875rem;line-height:1.35;text-align:end;overflow-wrap:anywhere}
 #spotifyDeck .deckError:not(:empty)::before{content:'!';display:inline-block;text-align:center;border:1px solid currentColor;border-radius:50%;width:1.2em;line-height:1.2;margin-inline-end:.4em;font-weight:700}
 #spotifyDeck .deckHead:has(.deckError:not(:empty)) h2{flex:0 0 auto}
 #spotifyDeck .deckHead button{flex:none;max-width:49%;white-space:normal}
 @container(max-width:500px){
   #spotifyDeck .deckHead:has(.deckError:not(:empty)) h2{flex-basis:100%}
   #spotifyDeck .deckError{text-align:start}
 }
 .deckHeading .deckConnection{font-size:.875rem;line-height:1.55;color:var(--muted)}
 .deckHeading .deckConnection a{color:inherit;text-underline-offset:.2em}
 .deckPlayback{display:grid;grid-template-columns:minmax(0,1fr) auto;align-content:center;align-items:center;column-gap:.7rem;padding-block:1rem}
 .deckMedia,.deckTools{grid-column:1/-1}
 .deckMedia{padding:0 0 1rem}
 .deckArt{position:relative;width:clamp(4.5rem,7.8vw,5.75rem);height:auto;aspect-ratio:1;border:1px solid #ffffff24;border-radius:.65rem;background:linear-gradient(140deg,#384044,#1a2023);isolation:isolate}
 .deckArt::before{content:"";position:absolute;inset:8%;border-radius:50%;background:radial-gradient(circle,#191b1d 0 3%,var(--disc-label) 4% 24%,transparent 25%),conic-gradient(from 25deg,transparent 0deg,#ffffff22 55deg,transparent 95deg 185deg,#ffffff17 230deg,transparent 275deg),repeating-radial-gradient(circle,#15191a 0 2px,#313739 2.5px 3.5px);box-shadow:1px 3px 5px #0007}
 .deckArt img{position:absolute;inset:0;z-index:1}
 .deckMedia strong{display:block;font-size:clamp(1.05rem,2vw,1.35rem);line-height:1.22;letter-spacing:-.028em}
 .deckMedia .trackInfo{min-width:0;flex:1}
 .deckMedia .trackInfo[role=button]{cursor:pointer}
 .deckMedia .trackInfo:focus-visible{outline:2px solid currentColor;outline-offset:3px}
 .deckMedia .trackInfo:not(.expanded) :is(strong,.deckArtist),.deckResults .deckRow button:first-child span{
   display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden;
   line-height:1.28;overflow-wrap:anywhere;white-space:normal;min-width:0;
 }
 .deckResults .deckRow button:first-child{grid-template-columns:minmax(0,1fr)}
 .deckMedia .trackInfo.expanded{overflow-wrap:anywhere}
 .deckMedia .deckArtist:empty{display:none!important}
 .deckMedia .deckArtist:not(:empty){margin-top:.28rem}
 .deckTimeline{display:flex;align-items:center;min-height:2rem}
 .deckTimeline progress{appearance:none;height:.35rem;border:0;border-radius:1rem;overflow:hidden;background:var(--line)}
 .deckTimeline progress::-webkit-progress-bar{background:var(--line)}
 .deckTimeline progress::-webkit-progress-value{background:var(--brand);border-radius:1rem}
 .deckTimeline progress::-moz-progress-bar{background:var(--brand);border-radius:1rem}
 .deckTime{font-family:ui-monospace,monospace;font-size:.73rem;font-variant-numeric:tabular-nums;max-width:14ch;justify-self:end;text-align:end}
 .deckTools button{display:inline-grid;place-items:center;width:2.75rem;height:2.75rem;min-height:2.75rem;padding:.65rem;border-radius:50%}
 .deckTools button::before{content:"";width:1rem;height:1rem;background:currentColor;clip-path:var(--transport-shape)}
 .deckTools [data-op=play]{--transport-shape:polygon(20% 5%,94% 50%,20% 95%)}
 .deckTools [data-op=pause]{--transport-shape:polygon(12% 8%,39% 8%,39% 92%,12% 92%,12% 8%,61% 8%,88% 8%,88% 92%,61% 92%,61% 8%)}
 .deckTools [data-op=next],.deckTools [data-op=prev]{--transport-shape:polygon(7% 7%,73% 50%,73% 8%,88% 8%,88% 92%,73% 92%,73% 50%,7% 93%)}
 .deckTools [data-op=prev]::before{transform:rotate(180deg)}
 .deckTools [data-op=stop]{--transport-shape:inset(14% round 1px)}
 .deckTools [data-op=play]:enabled,.deckTools [data-op=pause]:enabled{background:var(--brand);color:#18211e;border-color:transparent}
 .deckBrowse{border-top:1px solid var(--line);padding-top:.85rem}
 .deckLibrary button{border-radius:2rem;padding-inline:.85rem;font-size:.875rem}
 .deckLibrary button[aria-pressed=true]{border-color:var(--brand);color:var(--ink);box-shadow:inset 0 0 0 1px var(--brand)}
 .deckResults .deckRow button:first-child{display:grid;gap:.15rem;line-height:1.3}
 .deckRow .deckRowArtist{font-size:.82rem;font-weight:400}
 @media(forced-colors:active){.deckTools button::before{background:ButtonText;forced-color-adjust:none}.deckTools button:disabled::before{background:GrayText}}
 .radioGroup,.musicDecks,.deck{grid-template-columns:minmax(0,1fr)}
 .deckHead{flex-wrap:wrap}.deckHead h2{flex:1}
 .deckSearch{display:grid;grid-template-columns:minmax(0,1fr) auto}
 .deckSearch input{width:100%}.deckConnection,.deckStatus{overflow-wrap:anywhere}
 .deckRow button:first-child{white-space:normal}.deckRow button:not(:first-child){flex:none}
 .deck :is(progress,input[type=range]){display:block;max-width:100%}
 .player>div:not(.nativeMeter){min-width:0}.nativeMeter{flex-shrink:0}
 @media(min-width:960px){
  main>.radioGroup{display:contents}
  main>.radioGroup>.radioCard{grid-area:1/1}
  main>.radioGroup>.catalogCard{grid-area:2/1}
  main>.eventsCard{grid-area:1/2}
  main>.libraryCard{grid-area:2/2}
  main>.radioGroup>.musicDecks{grid-area:3/1/4/-1;grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch;row-gap:0}
  main>.radioGroup>:is(.radioCard,.catalogCard),main>:is(.eventsCard,.libraryCard){
    align-self:stretch;padding:clamp(1.25rem,1.8vw,1.65rem)
  }
  main>.radioGroup>.radioCard,main>.libraryCard{display:flex;flex-direction:column;align-items:stretch}
  main>.radioGroup>.radioCard>.player{margin-block:clamp(.65rem,1.4vw,1.15rem);padding:1.15rem}
  main>.radioGroup>.radioCard>label{margin-block:.45rem}
  main>.radioGroup>.radioCard>button,main>.libraryCard>button{align-self:flex-start}
  main>.radioGroup>.radioCard>#savePreset{margin-top:auto}
  main>.libraryCard>p{margin:.5rem 0 1.15rem}
  main>.libraryCard>#importSounds{margin-top:auto}
  main>.libraryCard>#soundStatus:empty{display:none}
  main>.radioGroup>.musicDecks>.deck{
    display:grid;grid-template-rows:subgrid;grid-row:span 3;padding:clamp(1.25rem,1.8vw,1.65rem)
  }
  .deckHeading,.deckPlayback,.deckBrowse{min-width:0}
  .deckHeading .deckHead{min-height:3rem}
  .deckTimeline{display:flex;align-items:center;min-height:2rem}
  .deckTimeline>input,.deckTimeline>progress{margin:0}
  .deckHeading .deckConnection:not(:empty){margin-top:.55rem}
  .deckPlayback{padding-block:.9rem 1rem}
  .deckPlayback .deckMedia{padding:0 0 1rem;gap:.9rem}
  .deckPlayback .deckTools{margin:.65rem 0 0;gap:.5rem}
  .deckBrowse{padding-top:1rem;border-top:1px solid var(--line)}
  .deckBrowse form{margin:0}.deckBrowse .deckLibrary{margin:.75rem 0 0}
  .deckBrowse :is(.deckResults,.deckStatus):not(:empty){margin-top:.75rem}
  body>.output{display:grid;grid-template-columns:minmax(0,1.3fr) auto minmax(12rem,1fr)}
  .output>label{flex-wrap:wrap}
 }

/* Shared workbench chrome; each instrument keeps its own palette and scene. */
html[data-skin=native]{--page:#151919;--surface:#222726;--ink:#f4f0e8;--muted:#b7c0b9;--line:#48524e;--accent:#ffba87}
html[data-skin] body{font-family:"Instrument Sans","Segoe UI",system-ui,sans-serif}
html[data-skin]:not([data-skin=layers]) body{max-width:79rem;margin:0 auto;padding:0 clamp(.75rem,3vw,2.4rem) 2.5rem;background:var(--page)}
html[data-skin]:not([data-skin=layers]) header{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:clamp(.65rem,2.8vw,2.5rem);padding:1.05rem 0;border-bottom:1px solid var(--line);margin-bottom:1.1rem}
header h1{display:flex;align-items:center;gap:.22em;font-size:clamp(1.45rem,2vw,2rem);font-weight:730;letter-spacing:-.06em;line-height:1}
.brandAudio{font-weight:460}
.brandMark{display:inline-flex;align-items:center;justify-content:center;gap:2px;flex:none;width:1.25em;height:1.25em;margin-inline-end:.15em;background:var(--accent);border-radius:29%;color:var(--page)}
.brandMark i{height:28%;width:2px;border-radius:4px;background:currentColor}
.brandMark i:nth-child(2){height:48%}.brandMark i:nth-child(3){height:68%}.brandMark i:nth-child(4){height:38%}.brandMark i:last-child{height:18%}
.sourceLinks{display:flex;gap:.3rem;flex-wrap:nowrap;justify-self:start;margin:0;padding-inline-start:clamp(.75rem,1.8vw,1.5rem);border-inline-start:1px solid var(--line)}
html[data-skin] .sourceLinks button{background:transparent;color:var(--muted);border:0;border-radius:.45rem;padding:.45rem .65rem;font-size:.86rem;margin:0}
html[data-skin] .sourceLinks button:hover{color:var(--ink);background:color-mix(in srgb,var(--ink) 8%,transparent)}
html:is([data-skin=layers],[data-skin=studio],[data-skin=circuit]) .sourceLinks{display:none}
html:is([data-skin=studio],[data-skin=circuit]) header .panelOptions{grid-column:3}
html[data-skin] header .panelOptions{gap:.4rem}
html[data-skin] header select{border-radius:1.5rem;padding-inline:.75rem;min-height:44px;font-size:.86rem}
html[data-skin] section:not(.layerPlane),html[data-skin] dialog{border:1px solid color-mix(in srgb,var(--ink) 17%,var(--surface));background:var(--surface);border-radius:1.05rem;box-shadow:none}
html[data-skin] dialog{box-shadow:0 1.25rem 5rem #0008;padding:1.35rem}
section h2,dialog h2{letter-spacing:-.038em;font-size:clamp(1.18rem,1.65vw,1.48rem);line-height:1.16;font-weight:650}
html[data-skin] :is(button,select,input[type=search]){transition:background-color .15s,border-color .15s,color .15s}
html[data-skin] :is(select,input[type=search]){background:var(--page);color:var(--ink);border-color:var(--line)}
html[data-skin] option{background:var(--page);color:var(--ink)}
html[data-skin] input::placeholder{color:var(--muted)}
html[data-skin] button:enabled:not(.layerEnter){color:var(--ink);background:color-mix(in srgb,var(--surface) 88%,var(--ink));border-color:var(--line)}
html[data-skin] button:enabled:not(.layerEnter):hover{border-color:var(--accent);background:color-mix(in srgb,var(--surface) 82%,var(--ink))}
html[data-skin] button:disabled{background:var(--surface);color:var(--muted);border-color:var(--line)}
html[data-skin] button[aria-pressed=true]:enabled{color:var(--accent);border-color:var(--accent)}
html[data-skin] .sourceLinks button:enabled{color:var(--muted);background:transparent}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
:is(#radioHeading,#spotifyDeck,#youtubeDeck){scroll-margin-top:1rem}
body>.output,.layerContents .output,#sceneDock>.output{display:grid;grid-template-columns:minmax(0,1fr) minmax(8.5rem,.58fr) auto;gap:.85rem 1.75rem;align-items:center;padding:1rem 1.35rem;margin:0 0 1.05rem}
.routeIdentity{display:flex;align-items:center;gap:.8rem}
.routeIdentity>div{min-width:0}
.routeIcon{display:grid;place-items:center;flex:none;width:2.65rem;aspect-ratio:1;border:1px solid var(--line);border-radius:50%;color:var(--accent)}
.routeIcon::before{margin:0;width:1.3rem;height:1.3rem}
.output .routeIdentity h2,.masterLevel>span,.routeFields label>span{font-size:.77rem;line-height:1.2;font-weight:550;letter-spacing:.015em;color:var(--muted);margin:0}
.output #outputName{font-size:clamp(.98rem,1.35vw,1.17rem);line-height:1.28;display:block;margin-top:.18rem}
.output label.masterLevel{margin:0;display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;column-gap:.6rem;row-gap:0}
.masterLevel span{grid-row:1;grid-column:1}.masterLevel output{grid-row:1;grid-column:2}
.masterLevel input{grid-row:2;grid-column:1/-1;width:100%}
.masterLevel output,.radioCard output{font:600 .83rem/1.3 ui-monospace,Consolas,monospace;min-width:3ch}
input[type=range]{accent-color:var(--accent);cursor:pointer}
:is(#volume,#radio_volume){--rail:color-mix(in srgb,var(--ink) 23%,var(--surface));--axis:90deg;appearance:none;background:transparent;min-width:0;height:36px}
[dir=rtl] :is(#volume,#radio_volume){--axis:270deg}
:is(#volume,#radio_volume)::-webkit-slider-runnable-track{height:4px;border-radius:4px;background:linear-gradient(var(--axis),var(--accent) var(--amount),var(--rail) var(--amount))}
:is(#volume,#radio_volume)::-moz-range-track{height:4px;border-radius:4px;background:var(--rail)}
:is(#volume,#radio_volume)::-moz-range-progress{height:4px;border-radius:4px;background:var(--accent)}
:is(#volume,#radio_volume)::-webkit-slider-thumb{appearance:none;width:15px;height:15px;margin-top:-5.5px;border:2px solid var(--surface);border-radius:50%;background:var(--accent);box-shadow:0 0 0 1px var(--accent)}
:is(#volume,#radio_volume)::-moz-range-thumb{box-sizing:border-box;width:15px;height:15px;border:2px solid var(--surface);border-radius:50%;background:var(--accent);box-shadow:0 0 0 1px var(--accent)}
@media(forced-colors:active){:is(#volume,#radio_volume){appearance:auto}}
.routeActions{display:flex;align-items:center;gap:.4rem}
.routeActions button{margin:0;line-height:1.22;font-size:.86rem}
#routeToggle::after{content:"";display:inline-block;width:.4rem;height:.4rem;margin-inline-start:.6rem;vertical-align:.15em;border-inline-end:1.5px solid;border-bottom:1.5px solid;transform:rotate(45deg)}
#routeToggle[aria-expanded=true]::after{transform:rotate(225deg);vertical-align:-.05em}
.output .routeFields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.65rem 1.2rem;align-items:center;grid-column:1/-1;border-top:1px solid var(--line);padding-top:1rem}
.routeFields label{display:grid;gap:.32rem;margin:0}
.routeFields select{width:100%}
.micCheck{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap}
.micCheck output{text-align:start;min-width:0}
#status,#usbInputs{font-size:.9rem}
html[data-skin=native] .radioCard{--page:#f4f1e7;--surface:#e9e7da;--ink:#202a23;--line:#a3aa9d;--accent:#8d431d;--muted:#4e594d;color:var(--ink);color-scheme:light;border-color:#e9e7da}
html[data-skin=native] .radioCard .player{--ink:#f4f2e7;--muted:#b6c4b8;--accent:#ffc09a;background:#192824;color:var(--ink);border:1px solid #293d32}
.radioCard h2,.cardHeading h2,.catalogCard h2,.libraryCard h2{line-height:1.2}
html[data-skin=native] .player{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:.7rem 1rem}
.player #nowPlaying{font-size:clamp(1.4rem,2.5vw,2.15rem);line-height:1.06;font-weight:640;letter-spacing:-.045em;display:block}
#playState:not(:empty){margin-top:.4rem}
#playState{font-size:.8rem}
html[data-skin] #playerToggle:enabled{width:3.35rem;height:3.35rem;background:var(--accent);color:var(--page);border:0}
html[data-skin=native] #playerToggle:enabled{color:#22271e}
#playerToggle::before{width:1.25rem;height:1.25rem}
.nativeMeter{font-size:.61rem;letter-spacing:.035em}
.nativeMeter i{width:clamp(2rem,4vw,3.8rem);height:4px;background:#49574d}
.nativeMeter i::after{background:#c5dba7}
.radioCard label>span{font-size:.87rem;font-weight:550}
.radioCard #savePreset{font-size:.85rem;border-radius:99px;margin-top:.8rem}
.cardHeading{align-items:center;gap:.6rem}
#events{margin-top:1.15rem}
#events .eventRow{--cue:#aaccad;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.35rem .7rem;align-items:center;margin:0;padding:.66rem 0;border-bottom:1px solid color-mix(in srgb,var(--ink) 14%,var(--surface))}
#events .eventRow:last-child{border-bottom:0;padding-bottom:0}
#events .eventRow:first-child{padding-top:0}
#events .eventRow label{grid-column:1;grid-row:auto;display:flex;gap:.52rem;align-items:center;color:var(--ink);line-height:1.2;font-size:.87rem;font-weight:590;margin:0}
#events .eventRow label::before{content:"";background:var(--cue);width:.55rem;height:.55rem;flex:none;clip-path:polygon(15% 0,95% 50%,15% 100%)}
#events .eventRow[data-event=complete]{--cue:#9ecbdd}
#events .eventRow[data-event=complete] label::before{clip-path:polygon(10% 0,100% 0,78% 39%,100% 70%,25% 70%,25% 100%,10% 100%)}
#events .eventRow[data-event=pause]{--cue:#e5b776}
#events .eventRow[data-event=pause] label::before{clip-path:polygon(0 0,38% 0,38% 100%,0 100%,0 0,62% 0,100% 0,100% 100%,62% 100%,62% 0)}
#events .eventRow[data-event=error]{--cue:#e8988b}
#events .eventRow[data-event=error] label::before{clip-path:polygon(50% 0,100% 92%,0 92%)}
html:is([data-skin=tape],[data-skin=kiln],[data-skin=vector]) #events label::before{background:var(--accent)}
#events .eventRow select{grid-column:1;min-width:0;width:100%;margin:0}
#events .eventRow button{grid-area:2/2;align-self:center;min-width:0;margin:0;padding:.55rem .75rem;font-size:.82rem}
#events .eventRow button[data-icon=stop]{border-color:var(--accent);color:var(--accent)}
#events select,.radioCard select,form input[type=search]{border-radius:.5rem}
#importUsb,.catalogCard nav button{font-size:.84rem}
.catalogCard nav{gap:.45rem;margin-bottom:0}
.catalogCard nav button{border-radius:2rem}
.catalogCard form{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.5rem}
.catalogCard input[type=search]{min-width:0;width:100%}
.libraryCard p{color:var(--muted);font-size:.88rem}
.libraryCount{font:500 .84rem/1.8 ui-monospace,monospace;color:var(--muted);border:1px solid var(--line);border-radius:1rem;padding:0 .6rem}
#libraryList{display:grid;list-style:none;padding:0;margin:0 0 .85rem;max-height:9rem;overflow:auto;scrollbar-width:thin}
#libraryList li{display:flex;gap:.6rem;align-items:baseline;padding:.35rem 0;border-bottom:1px solid color-mix(in srgb,var(--ink) 14%,var(--surface));font-size:.85rem}
#libraryList li::before{content:"♪";color:var(--accent);flex:none}
html[data-skin] #importSounds:enabled{width:100%;border:1px dashed var(--line);background:transparent;color:var(--ink);padding:.8rem;border-radius:.65rem}
html[data-skin] :is(#usbOk,#pairBluetooth,#radio):enabled{background:var(--accent);color:var(--page)}
html[data-skin] .deckTools :is([data-op=play],[data-op=pause]):enabled{background:var(--brand);color:#18211e}
html[data-skin] .deckLibrary button[aria-pressed=true]{color:var(--ink);border-color:var(--brand)}
dialog::backdrop{background:#0b100fd9}
@media(min-width:960px){
 main>.radioGroup>:is(.radioCard,.catalogCard),main>:is(.eventsCard,.libraryCard),main>.radioGroup>.musicDecks>.deck{padding:clamp(1.35rem,2vw,1.8rem)}
 html[data-skin=native] main>.radioGroup>.radioCard>.player{margin:.85rem 0 1rem;padding:clamp(.95rem,1.7vw,1.35rem)}
 main>.eventsCard{display:flex;flex-direction:column}
 main>.radioGroup>.radioCard>h2{display:flex;align-items:center;min-height:44px;margin-bottom:0}
 main>.eventsCard>#events{display:grid;grid-template-rows:repeat(4,minmax(min-content,1fr));flex:1}
}
@media(max-width:959px){
 html[data-skin]:not([data-skin=layers]) body{max-width:53rem}
 html[data-skin]:not([data-skin=layers]) header{grid-template-columns:minmax(0,1fr) auto;gap:.4rem}
 html[data-skin] .sourceLinks{display:none}
 html:is([data-skin=studio],[data-skin=circuit]) header .panelOptions{grid-column:2}
 body>.output,.layerContents .output,#sceneDock>.output{grid-template-columns:minmax(0,1fr) minmax(8rem,.65fr);gap:.65rem 1rem;padding:.95rem 1.05rem}
 .routeActions{grid-column:1/-1}
}
@media(max-width:640px){
 html[data-skin]:not([data-skin=layers]) body{padding-inline:.65rem}
 html[data-skin]:not([data-skin=layers]) header{padding:.68rem 0;margin-bottom:.7rem}
 html[data-skin] header h1{font-size:clamp(1.02rem,4.6vw,1.45rem)}
 html[data-skin] header .panelOptions{width:clamp(9.8rem,56vw,15rem)}
 html[data-skin] header select{padding-inline:.4rem;font-size:.79rem}
 .brandMark{width:1.2em;height:1.2em;gap:1px}.brandMark i{width:1.6px}
 body>.output,.layerContents .output,#sceneDock>.output{grid-template-columns:minmax(0,1.3fr) minmax(5.3rem,.8fr);gap:.55rem .7rem;padding:.8rem .85rem;margin-bottom:.7rem}
 .routeIdentity{gap:.45rem}.routeIcon{width:1.9rem}.routeIcon::before{width:1rem}
 .routeActions{gap:.4rem;flex-wrap:wrap}
 .output .routeActions button,.output .micCheck button{width:auto;min-width:0;font-size:.78rem}
 .output .routeFields{grid-template-columns:minmax(0,1fr)}
 .output .routeFields #autoState{margin:0}
 .radioCard label{gap:.5rem}.radioCard label span{flex-basis:32%}
 html[data-skin=native] .player{grid-template-columns:auto minmax(0,1fr) auto;gap:.55rem}
 html[data-skin] #playerToggle:enabled{width:2.75rem;height:2.75rem}
 .nativeMeter div{gap:.2rem;margin:.23rem 0}.nativeMeter i{width:1.55rem}
 .cardHeading{justify-content:space-between}
 #events .eventRow{padding:.65rem 0}
 .libraryCard #importSounds{margin-top:.5rem}
}
@media(max-width:360px){.routeIcon{display:none}.nativeMeter i{width:1rem}.nativeMeter{font-size:.55rem}}
@media(min-width:641px){.layerWorld .layerPlane:nth-child(3):not(.entered){left:66.5%}}
@media(prefers-reduced-motion:reduce){html[data-skin] :is(button,select,input[type=search]){transition:none}}
</style><header><h1><span class="brandMark" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>U1 <span class="brandAudio">Audio</span></h1>
<nav class="sourceLinks"><button type="button" data-jump="radioHeading" data-i18n="Radio internetowe">Internet radio</button><button type="button" data-jump="spotifyDeck">Spotify</button><button type="button" data-jump="youtubeDeck">YouTube Music</button></nav>
<div class="panelOptions"><label id="skinOption" hidden><select id="skin"></select></label><select id="language" aria-label="Language"></select></div></header>
<div id="skinHost" hidden></div><nav id="sceneNav" hidden></nav><button id="sceneBack" data-i18n="Wstecz" hidden>Back</button><div id="sceneDock"></div>
<section class="output"><div class="routeIdentity"><span class="routeIcon" data-icon="speaker" aria-hidden="true"></span><div><h2 data-i18n="Wyjście audio">Audio output</h2><strong id="outputName"></strong></div></div>
<label class="masterLevel"><span data-i18n="Głośność">Głośność</span><input id="volume" type="range" min="0" max="100"><output for="volume"></output></label>
<div class="routeActions"><button id="routeToggle" type="button" aria-controls="routeFields" aria-expanded="false" data-i18n="Urządzenia audio">Audio devices</button><button id="openBluetooth" data-icon="bluetooth" type="button" data-i18n="Paruj Bluetooth">Paruj Bluetooth</button></div>
<div class="routeFields" id="routeFields" hidden><label><span data-i18n="Wejście audio"></span><select id="audio_in"></select></label><label><span data-i18n="Wyjście audio"></span><select id="audio_out"></select></label><div class="micCheck"><button id="checkInput" type="button" data-i18n="Test mikrofonu"></button><output id="inputResult" aria-live="polite"></output></div><div id="autoState"></div></div></section><p id="status" role="status"></p><p id="usbInputs" hidden></p>
<main><div class="radioGroup"><section class="radioCard"><h2 id="radioHeading" data-icon="radio" data-i18n="Radio internetowe">Radio internetowe</h2>
<div class="player"><button id="playerToggle" type="button" data-icon="play" aria-label="Play"></button>
<div><strong id="nowPlaying"></strong><div id="playState"></div></div><div class="nativeMeter" aria-hidden="true"><div>L <i></i></div><div>R <i></i></div></div>
<div class="nativeScope" aria-hidden="true"><canvas id="nativeSpectrum"></canvas><div class="nativeScopeScale"><span>32 Hz</span><span>250</span><span>2k</span><span>16k Hz</span></div></div></div>
<label><span data-i18n="Stacja">Stacja</span><select id="station"><option value="357">Radio 357</option>
<option value="rns">Radio Nowy Świat</option></select></label>
<label><span data-i18n="Głośność radia">Głośność radia</span><input id="radio_volume" type="range" min="0" max="100"><output for="radio_volume"></output></label>
<button id="radio" hidden data-icon="play">Odtwórz</button>
<button id="savePreset" data-icon="heart" aria-pressed="false">Dodaj do ulubionych</button></section>
<section class="catalogCard"><h2 data-icon="search">Radio Browser</h2>
<form id="search"><input id="query" type="search" maxlength="64" required data-i18n-placeholder="Nazwa stacji" aria-label="Nazwa stacji" placeholder="Nazwa stacji">
<button data-i18n="Szukaj">Szukaj</button></form>
<nav><button id="countries" data-i18n="Kraje">Kraje</button><button id="favorites" data-icon="heart" data-i18n="Ulubione">Ulubione</button></nav>
<p id="catalogStatus" role="status"></p><div id="results"></div>
<nav><button id="previous" hidden data-i18n="Wstecz">Wstecz</button><button id="next" hidden data-i18n="Dalej">Dalej</button></nav></section><div class="musicDecks"><section class="deck" id="spotifyDeck"></section><section class="deck" id="youtubeDeck"></section></div></div>
<section class="eventsCard"><div class="cardHeading"><h2 data-icon="bell" data-i18n="Dźwięki drukarki">Dźwięki drukarki</h2><button id="importUsb" data-icon="usb" type="button" data-i18n="Importuj z USB">Importuj z USB</button></div><div id="events"></div>
</section>
<section class="libraryCard"><div class="cardHeading"><h2 data-icon="music" data-i18n="Moje dźwięki">Moje dźwięki</h2><span class="libraryCount" id="libraryCount" hidden></span></div>
<p data-i18n="Pliki WAV i MP3">WAV / MP3</p>
<ul id="libraryList" hidden></ul>
<input id="soundFiles" type="file" hidden accept=".wav,.mp3" multiple>
<button id="importSounds" data-icon="plus" type="button" data-i18n="Dodaj dźwięki">Dodaj dźwięki</button>
<p id="soundStatus" role="status"></p>


<dialog id="bluetoothDialog"><h2 data-icon="bluetooth">Bluetooth</h2>
<p id="bluetoothStatus" role="status"></p>
<label><span data-i18n="Głośnik Bluetooth">Głośnik Bluetooth</span><select id="bluetoothDevices"></select></label>
<label><input type="checkbox" id="autoBluetooth"><span data-i18n="AutoConnect">AutoConnect</span></label>
<p><button id="scanBluetooth" data-icon="search" data-i18n="Szukaj">Szukaj</button>
<button id="pairBluetooth" data-icon="bluetooth" disabled data-i18n="Połącz i użyj">Połącz i użyj</button>
<button id="usbOutput" data-icon="usb" data-i18n="Użyj USB">Użyj USB</button>
<button id="closeBluetooth" data-i18n="Zamknij">Zamknij</button></p>
</dialog>
<dialog id="usbDialog"><h2 data-i18n="Import z USB">Import z USB</h2>
<p id="usbStatus" role="status"></p><progress id="usbProgress" max="100"></progress>
<p><button id="usbCancel" type="button" data-i18n="Anuluj">Anuluj</button><button id="usbOk" type="button" hidden>OK</button></p>
</dialog></section>
</main>
<script src="/skins/labels.js"></script><script src="/skins/console.js"></script><script src="/skins/meter.js"></script><script>
const el=id=>document.getElementById(id);
el('routeToggle').onclick=()=>{
  const fields=el('routeFields');
  fields.hidden=!fields.hidden;
  el('routeToggle').setAttribute('aria-expanded',String(!fields.hidden));
};
document.querySelector('.sourceLinks').addEventListener('click',event=>{
  const id=event.target.closest('button')?.dataset.jump;
  if(!id)return;
  const target=el(id), heading=target.matches('h2')?target:target.querySelector('h2');
  if(!heading)return;
  heading.tabIndex=-1;
  heading.focus({preventScroll:true});
  target.scrollIntoView({block:'start'});
});
// Keep translations local to the web UI; API identifiers remain unchanged.
// English, Italian and Polish web localization contributed by ubaccu (Bottega3DLab).
// Add a bundled skin here, then scope its CSS to html[data-skin="its-id"].
const skins=new Map(Object.entries({"native": "U1 Audio Native", "tape": "Studio Tape", "phosphor": "Phosphor", "night": "Night Shift", "kiln": "Kiln", "shortwave": "Shortwave", "contour": "Contour", "waterfall": "Waterfall", "vector": "Vectorscope", "layers": "Warstwy", "studio": "Studio Session", "circuit": "Light Circuit"}));
const spatialSkins=new Set(['layers','studio','circuit']);
const destinations=['.radioGroup','.eventsCard','.output'];
let skinSnapshot=null, sourceSlot=null, currentCard=null, eventIndex=0, skinVisible=true;
const host=el('skinHost'), sceneNav=el('sceneNav');
const sceneButtons=[];
for(let i=0;i<3;i++){
  const button=document.createElement('button');
  button.type='button';
  button.dataset.i18n=['Radio internetowe','Dźwięki drukarki','Wyjście audio'][i];
  button.onclick=()=>navigateScene(i);
  sceneNav.append(button);sceneButtons.push(button);
}
// Each plane owns the live controls while the Layers skin is mounted.
const layerPlanes=[], layerSlots=[];
let layerWorld=null, layerActive=-1;
function placeInLayer(node,parent){
  const slot=document.createComment('layer home');
  node.replaceWith(slot);parent.append(node);layerSlots.push([slot,node]);
}
function leaveLayers(){
  delete document.documentElement.dataset.boardReady;
  if(!layerWorld)return;
  for(const [slot,node] of layerSlots.reverse())slot.replaceWith(node);
  layerSlots.length=layerPlanes.length=0;layerWorld=null;layerActive=-1;
}
function enterLayer(i){
  const before=layerActive;layerActive=i;
  layerWorld.toggleAttribute('data-open',i>=0);
  layerPlanes.forEach((plane,j)=>{
    const selected=i===j;
    plane.root.classList.toggle('entered',selected);
    plane.root.inert=i>=0&&!selected;
    plane.enter.hidden=selected;plane.tools.hidden=plane.content.hidden=!selected;
    sceneButtons[j].setAttribute('aria-pressed',String(selected));
    if(selected){plane.content.scrollTop=0;plane.back.focus({preventScroll:true})}
  });
  if(i<0&&before>=0)layerPlanes[before].enter.focus({preventScroll:true});
}
function refreshLayerLabels(){
  if(!layerWorld)return;
  const labels=[el('nowPlaying').textContent,el('start').selectedOptions[0]?.textContent,el('outputName').textContent];
  layerPlanes.forEach((plane,i)=>{
    const name=sceneButtons[i].textContent;
    plane.title.textContent=plane.heading.textContent=name;
    plane.detail.textContent=labels[i]||'';
    plane.back.textContent=t('Wstecz');
  });
}
function mountLayers(){
  layerWorld=document.createElement('div');layerWorld.className='layerWorld';host.append(layerWorld);
  const groups=[['.radioGroup'],['.eventsCard','.libraryCard'],['.output']];
  // Modal dialogs remain available from every plane, including during USB import.
  for(const id of ['bluetoothDialog','usbDialog'])placeInLayer(el(id),host);
  groups.forEach((selectors,i)=>{
    const root=document.createElement('div');root.className='layerPlane';
    root.innerHTML='<button class="layerEnter" type="button"><strong></strong><small></small><span class="layerBands" aria-hidden="true"></span></button><div class="layerTools" hidden><button type="button"></button><b></b></div><div class="layerContents" hidden></div>';
    layerWorld.append(root);
    const enter=root.querySelector('.layerEnter'),tools=root.querySelector('.layerTools'),content=root.querySelector('.layerContents');
    const back=tools.querySelector('button');
    enter.onclick=()=>enterLayer(i);back.onclick=()=>enterLayer(-1);
    const bandRow=enter.querySelector('.layerBands'),bands=[];
    for(let n=0;n<18;n++){const bar=document.createElement('i');bandRow.append(bar);bands.push(bar)}
    layerPlanes.push({root,enter,tools,content,back,bands,title:enter.querySelector('strong'),heading:tools.querySelector('b'),detail:enter.querySelector('small')});
    selectors.forEach(selector=>placeInLayer(document.querySelector(selector),content));
  });
  for(const node of [el('status'),el('usbInputs')])placeInLayer(node,host);
  refreshLayerLabels();enterLayer(-1);
  document.documentElement.dataset.boardReady="";
}
document.addEventListener('keydown',e=>{
  if(layerWorld&&layerActive>=0&&e.key==='Escape'&&!document.querySelector('dialog[open]')){
    e.preventDefault();enterLayer(-1);
  }
});
function dock(i){
  if(currentCard){sourceSlot.replaceWith(currentCard);currentCard=null}
  sceneButtons.forEach((b,j)=>b.setAttribute('aria-pressed',String(i===j)));
  el('sceneBack').hidden=i<0;
  if(i<0)return;
  currentCard=document.querySelector(destinations[i]);
  sourceSlot=document.createComment('panel slot');
  currentCard.replaceWith(sourceSlot);el('sceneDock').append(currentCard);
}
function navigateScene(i){
  if(layerWorld){enterLayer(i);return}
  const scene=host.querySelector('iframe')?.contentWindow;
  if(scene?.openDevice)scene.openDevice(i);else dock(i);
}
el('sceneBack').onclick=()=>navigateScene(-1);
if('IntersectionObserver' in window)new IntersectionObserver(([entry])=>{skinVisible=entry.isIntersecting}).observe(host);
window.skinPanel={
  get stationLogo(){
    return state?.playing==='radio'?el('playingTitle')?.querySelector('img.radioLogo.ready'):null;
  },
  get skin(){return document.documentElement.dataset.skin},
  visible:()=>skinVisible&&!document.hidden,
  reduced:()=>matchMedia('(prefers-reduced-motion: reduce)').matches,
  dock,
  unavailable:()=>{const frame=host.querySelector('iframe');if(frame)frame.hidden=true},
  read(){
    if(skinSnapshot)return skinSnapshot;
    const keys=Object.keys(events), selected=el('station');
    return skinSnapshot={station:el('nowPlaying').textContent,stationIndex:Math.max(0,selected.selectedIndex),
      stationCount:selected.length,playing:!!state?.playing,volume:state?.volume??0,
      output:el('outputName').textContent,eventIndex,chime:el(keys[eventIndex]).selectedOptions[0]?.textContent??'',
      eventNames:Object.values(events).map(t),names:sceneButtons.map(b=>b.textContent)};
  },
  operate(action){
    if(!state)return;
    if(typeof action==='number'){skinSnapshot=null;eventIndex=action;previews[Object.keys(events)[action]].click()}
    if(action==='play')el('playerToggle').click();
    if(action==='volume')set('volume',Math.min(100,state.volume+5));
    if(action==='station'){
      const list=el('station');if(!list.length)return;
      list.selectedIndex=(list.selectedIndex+1)%list.length;updatePreset();
      if(state.radio)send({action:'radio',station:list.value,enabled:true});
    }
  }
};
function applySkin(id){
  const active=skins.has(id)?id:'native',spatial=spatialSkins.has(active);
  leaveLayers();dock(-1);host.replaceChildren();
  document.documentElement.dataset.skin=active;
  el('skin').value=active;host.hidden=active==='native';sceneNav.hidden=!spatial||active==="layers";
  if(host.hidden)return;
  if(active==="layers"){mountLayers();return}
  const frame=document.createElement('iframe');
  frame.title=skins.get(active);frame.className=spatial?'spatial':'instrument';
  const scripts=active==='circuit'?['circuit']:spatial?['three.min','spatial']:['instruments'];
  const css='*{box-sizing:border-box}body{margin:0;overflow:hidden}canvas{display:block;width:100vw;height:100vh;touch-action:pan-y}button{position:absolute;transform:translate(-50%,-50%);background:#091820;color:#dcfaff;border:1px solid #6aa9bb;border-radius:4px;padding:.3em .55em;cursor:pointer}';
  frame.srcdoc='<!doctype html><meta charset="utf-8"><style>'+css+'</style><canvas></canvas>'+
    scripts.map(name=>'<scr'+'ipt src="/skins/'+name+'.js"></scr'+'ipt>').join('');
  host.append(frame);
}
function initSkins(){
  const select=el('skin');
  for(const [id,title] of skins)select.add(new Option(id==='native'?'Native':title,id));
  let saved;
  try{saved=localStorage.getItem('u1-audio-skin');}catch{}
  const linked=new URLSearchParams(location.hash.slice(1)).get('skin');
  const current=linked && (skins.has(linked)||['pulse','glass','resonance','mix','analog'].includes(linked))?linked:saved;
  applySkin(current);
  window.consoleUI=buildConsole(current, @CHIME_NOTES@);
  el('skinOption').hidden=skins.size<2;
  select.onchange=()=>{
    applySkin(select.value);
    const link=new URLSearchParams(location.hash.slice(1));
    if(link.has('skin')){
      link.set('skin',select.value);
      history.replaceState(null,'','#'+link.toString());
    }
    try{localStorage.setItem('u1-audio-skin',select.value);}catch{}
  };
}
const languageNames={"cs-CZ": "Čeština", "da-DK": "Dansk", "de-DE": "Deutsch", "el-GR": "Ελληνικά", "en-GB": "English", "es-ES": "Español", "fi-FI": "Suomi", "fr-FR": "Français", "he-IL": "עברית", "hu-HU": "Magyar", "id-ID": "Bahasa Indonesia", "it-IT": "Italiano", "nb-NO": "Norsk bokmål", "nl-NL": "Nederlands", "pl-PL": "Polski", "pt-BR": "Português (Brasil)", "pt-PT": "Português (Portugal)", "ro-RO": "Română", "ru-RU": "Русский", "sk-SK": "Slovenčina", "sv-SE": "Svenska", "tr-TR": "Türkçe", "uk-UA": "Українська", "vi-VN": "Tiếng Việt", "zh-CN": "简体中文", "zh-TW": "繁體中文"};
const translations={
  "cs-CZ": {
    "Urządzenia audio": "Zvuková zařízení",
    "Wygląd": "Vzhled",
    "Wyjście audio": "Zvukový výstup",
    "AutoConnect": "Automaticky připojit",
    "Szukanie plików WAV i MP3…": "Hledání souborů WAV a MP3…",
    "Anulowanie…": "Rušení…",
    "Nie wykryto pendrive’a.": "USB disk nebyl rozpoznán.",
    "Odczyt pendrive’a nie powiódł się.": "Nelze přečíst jednotku USB.",
    "Anulowano.": "Zrušeno.",
    "Brak plików WAV i MP3 w katalogu głównym.": "V kořenové složce nejsou žádné soubory WAV nebo MP3.",
    "Można wyjąć pendrive.": "Jednotku USB můžete vyjmout.",
    "Nie można uruchomić importu USB.": "Import USB nelze spustit.",
    "Dodano": "Přidáno",
    "duplikaty": "duplikáty",
    "błędy": "chyby",
    "Błąd importu": "Import se nezdařil",
    "Moje dźwięki": "Moje zvuky",
    "Pliki WAV i MP3": "WAV a MP3 soubory",
    "Dodaj dźwięki": "Přidejte zvuky",
    "Importuj z USB": "Import z USB",
    "Import z USB": "USB import",
    "Anuluj": "Zrušit",
    "Klawiatura": "klávesnice",
    "Kontroler": "Ovladač",
    "Wskaźnik": "Ukazatel",
    "Dźwięki drukarki": "Zvuky tiskárny",
    "Głośność": "Hlasitost",
    "Radio internetowe": "Internetové rádio",
    "Stacja": "stanice",
    "Głośność radia": "Hlasitost rádia",
    "Odtwórz": "hrát",
    "Zatrzymaj radio": "Zastavte rádio",
    "Dodaj do ulubionych": "Přidat k oblíbeným",
    "Nazwa stacji": "Název stanice",
    "Szukaj": "Hledat",
    "Kraje": "země",
    "Ulubione": "Oblíbené",
    "Wstecz": "Předchozí",
    "Dalej": "Další",
    "Wyłączony": "Vypnuto",
    "Wznosząca": "Vzestupně",
    "Fanfara": "Fanfáry",
    "Podwójny ton": "Dvojitý tón",
    "Alarm": "Alarm",
    "Start": "Začátek tisku",
    "Zakończenie": "Tisk dokončen",
    "Pauza": "Pauza",
    "Błąd": "Chyba",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Zvuková služba je nedostupná nebo příkaz odmítnut.",
    "Stop": "Přestaň",
    "Odsłuch": "Náhled",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Reproduktor USB Audio Class nebyl rozpoznán. Připojte reproduktor k U1.",
    "Błąd odtwarzania": "Chyba přehrávání",
    "Radio gra": "Rádio hraje",
    "Łączenie ze stacją…": "Připojování ke stanici…",
    "Głośnik USB gotowy": "USB reproduktor připraven",
    "Usuń z ulubionych": "Odebrat z oblíbených",
    "Graj": "hrát",
    "Pobieranie katalogu…": "Načítání katalogu…",
    "Brak stacji na tej stronie.": "Na této stránce nejsou žádné stanice.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Katalog nelze načíst. Zkuste to znovu.",
    "Touchpad": "Touchpad",
    "Język": "Jazyk",
    "Paruj Bluetooth": "Spárujte Bluetooth",
    "Głośnik Bluetooth": "Bluetooth reproduktor",
    "Połącz i użyj": "Připojte a použijte",
    "Użyj USB": "Použijte USB",
    "Zamknij": "Zavřít",
    "Szukanie głośników Bluetooth…": "Vyhledávání reproduktorů Bluetooth…",
    "Łączenie…": "Připojování…",
    "Brak adaptera Bluetooth USB.": "Nebyl zjištěn žádný USB Bluetooth adaptér.",
    "Wybierz głośnik.": "Vyberte reproduktor.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Nebyl nalezen žádný reproduktor. Povolit režim párování.",
    "Wybrano Bluetooth.": "Vybrán Bluetooth výstup.",
    "Wybrano USB.": "Vybrán USB výstup.",
    "Operacja Bluetooth nie powiodła się.": "Operace Bluetooth se nezdařila.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Přepněte reproduktor do režimu párování a vyhledejte jej.",
    "Wejście audio": "Zvukový vstup",
    "Test mikrofonu": "Test mikrofonu",
    "Automatycznie": "Automaticky",
    "Odłączono": "Odpojeno",
    "Inna aplikacja używa mikrofonu.": "Mikrofon používá jiná aplikace."
  },
  "da-DK": {
    "Urządzenia audio": "Lydenheder",
    "Wygląd": "Udseende",
    "Wyjście audio": "Lydudgang",
    "AutoConnect": "Forbind automatisk",
    "Szukanie plików WAV i MP3…": "Leder efter WAV- og MP3-filer...",
    "Anulowanie…": "Annullerer...",
    "Nie wykryto pendrive’a.": "USB-drev ikke fundet.",
    "Odczyt pendrive’a nie powiódł się.": "Kunne ikke læse USB-drevet.",
    "Anulowano.": "Annulleret.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Ingen WAV- eller MP3-filer i rodmappen.",
    "Można wyjąć pendrive.": "Du kan fjerne USB-drevet.",
    "Nie można uruchomić importu USB.": "Kunne ikke starte USB-import.",
    "Dodano": "Tilføjet",
    "duplikaty": "dubletter",
    "błędy": "fejl",
    "Błąd importu": "Import mislykkedes",
    "Moje dźwięki": "Mine lyde",
    "Pliki WAV i MP3": "WAV- og MP3-filer",
    "Dodaj dźwięki": "Tilføj lyde",
    "Importuj z USB": "Importer fra USB",
    "Import z USB": "USB import",
    "Anuluj": "Annuller",
    "Klawiatura": "Tastatur",
    "Kontroler": "Controller",
    "Wskaźnik": "Pointer",
    "Dźwięki drukarki": "Printeren lyder",
    "Głośność": "Volumen",
    "Radio internetowe": "Internet radio",
    "Stacja": "Station",
    "Głośność radia": "Radiolydstyrke",
    "Odtwórz": "Spil",
    "Zatrzymaj radio": "Stop radioen",
    "Dodaj do ulubionych": "Tilføj til favoritter",
    "Nazwa stacji": "Stationens navn",
    "Szukaj": "Søg",
    "Kraje": "lande",
    "Ulubione": "Favoritter",
    "Wstecz": "Forrige",
    "Dalej": "Næste",
    "Wyłączony": "Fra",
    "Wznosząca": "Stigende",
    "Fanfara": "Fanfare",
    "Podwójny ton": "Dobbelt tone",
    "Alarm": "Alarm",
    "Start": "Print start",
    "Zakończenie": "Print færdig",
    "Pauza": "Pause",
    "Błąd": "Fejl",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Lydtjenesten er ikke tilgængelig eller kommandoen afvist.",
    "Stop": "Stop",
    "Odsłuch": "Forhåndsvisning",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "USB Audio Class-højttaler ikke fundet. Tilslut en højttaler til U1.",
    "Błąd odtwarzania": "Afspilningsfejl",
    "Radio gra": "Radio spiller",
    "Łączenie ze stacją…": "Opretter forbindelse til stationen...",
    "Głośnik USB gotowy": "USB højttaler klar",
    "Usuń z ulubionych": "Fjern fra favoritter",
    "Graj": "Spil",
    "Pobieranie katalogu…": "Indlæser katalog...",
    "Brak stacji na tej stronie.": "Ingen stationer på denne side.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Kunne ikke indlæse kataloget. Prøv igen.",
    "Touchpad": "Touchpad",
    "Język": "Sprog",
    "Paruj Bluetooth": "Par Bluetooth",
    "Głośnik Bluetooth": "Bluetooth højttaler",
    "Połącz i użyj": "Tilslut og brug",
    "Użyj USB": "Brug USB",
    "Zamknij": "Luk",
    "Szukanie głośników Bluetooth…": "Søger efter Bluetooth-højttalere...",
    "Łączenie…": "Opretter forbindelse...",
    "Brak adaptera Bluetooth USB.": "Ingen USB Bluetooth-adapter fundet.",
    "Wybierz głośnik.": "Vælg en højttaler.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Ingen højttaler fundet. Aktiver parringstilstand.",
    "Wybrano Bluetooth.": "Bluetooth-udgang valgt.",
    "Wybrano USB.": "USB-udgang valgt.",
    "Operacja Bluetooth nie powiodła się.": "Bluetooth-handling mislykkedes.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Sæt højttaleren i parringstilstand, og søg efter den.",
    "Wejście audio": "Lydindgang",
    "Test mikrofonu": "Test mikrofon",
    "Automatycznie": "Automatisk",
    "Odłączono": "Frakoblet",
    "Inna aplikacja używa mikrofonu.": "En anden app bruger mikrofonen."
  },
  "de-DE": {
    "Urządzenia audio": "Audiogeräte",
    "Wygląd": "Darstellung",
    "Wyjście audio": "Audioausgabe",
    "AutoConnect": "Automatisch verbinden",
    "Szukanie plików WAV i MP3…": "Auf der Suche nach WAV- und MP3-Dateien…",
    "Anulowanie…": "Stornieren…",
    "Nie wykryto pendrive’a.": "USB-Laufwerk nicht erkannt.",
    "Odczyt pendrive’a nie powiódł się.": "Das USB-Laufwerk konnte nicht gelesen werden.",
    "Anulowano.": "Abgesagt.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Keine WAV- oder MP3-Dateien im Stammordner.",
    "Można wyjąć pendrive.": "Sie können das USB-Laufwerk entfernen.",
    "Nie można uruchomić importu USB.": "Der USB-Import konnte nicht gestartet werden.",
    "Dodano": "Hinzugefügt",
    "duplikaty": "Duplikate",
    "błędy": "Fehler",
    "Błąd importu": "Der Import ist fehlgeschlagen",
    "Moje dźwięki": "Meine Geräusche",
    "Pliki WAV i MP3": "WAV- und MP3-Dateien",
    "Dodaj dźwięki": "Fügen Sie Geräusche hinzu",
    "Importuj z USB": "Von USB importieren",
    "Import z USB": "USB-Import",
    "Anuluj": "Abbrechen",
    "Klawiatura": "Tastatur",
    "Kontroler": "Controller",
    "Wskaźnik": "Zeiger",
    "Dźwięki drukarki": "Druckergeräusche",
    "Głośność": "Lautstärke",
    "Radio internetowe": "Internetradio",
    "Stacja": "Bahnhof",
    "Głośność radia": "Radiolautstärke",
    "Odtwórz": "Spielen",
    "Zatrzymaj radio": "Radio stoppen",
    "Dodaj do ulubionych": "Zu Favoriten hinzufügen",
    "Nazwa stacji": "Stationsname",
    "Szukaj": "Suchen",
    "Kraje": "Länder",
    "Ulubione": "Favoriten",
    "Wstecz": "Zurück",
    "Dalej": "Weiter",
    "Wyłączony": "Aus",
    "Wznosząca": "Aufsteigend",
    "Fanfara": "Fanfare",
    "Podwójny ton": "Doppelter Ton",
    "Alarm": "Alarm",
    "Start": "Druckstart",
    "Zakończenie": "Druck abgeschlossen",
    "Pauza": "Pause",
    "Błąd": "Fehler",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Audiodienst nicht verfügbar oder Befehl abgelehnt.",
    "Stop": "Stopp",
    "Odsłuch": "Vorschau",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Lautsprecher der USB-Audioklasse nicht erkannt. Schließen Sie einen Lautsprecher an U1 an.",
    "Błąd odtwarzania": "Wiedergabefehler",
    "Radio gra": "Hörspiel",
    "Łączenie ze stacją…": "Verbindung zur Station herstellen…",
    "Głośnik USB gotowy": "USB-Lautsprecher bereit",
    "Usuń z ulubionych": "Aus Favoriten entfernen",
    "Graj": "Spielen",
    "Pobieranie katalogu…": "Katalog wird geladen…",
    "Brak stacji na tej stronie.": "Keine Sender auf dieser Seite.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Katalog konnte nicht geladen werden. Versuchen Sie es erneut.",
    "Touchpad": "Touchpad",
    "Język": "Sprache",
    "Paruj Bluetooth": "Koppeln Sie Bluetooth",
    "Głośnik Bluetooth": "Bluetooth-Lautsprecher",
    "Połącz i użyj": "Anschließen und nutzen",
    "Użyj USB": "Verwenden Sie USB",
    "Zamknij": "Schließen",
    "Szukanie głośników Bluetooth…": "Suche nach Bluetooth-Lautsprechern…",
    "Łączenie…": "Verbinden…",
    "Brak adaptera Bluetooth USB.": "Kein USB-Bluetooth-Adapter erkannt.",
    "Wybierz głośnik.": "Wählen Sie einen Lautsprecher aus.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Kein Lautsprecher gefunden. Aktivieren Sie den Pairing-Modus.",
    "Wybrano Bluetooth.": "Bluetooth-Ausgang ausgewählt.",
    "Wybrano USB.": "USB-Ausgang ausgewählt.",
    "Operacja Bluetooth nie powiodła się.": "Der Bluetooth-Vorgang ist fehlgeschlagen.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Versetzen Sie den Lautsprecher in den Pairing-Modus und suchen Sie danach.",
    "Wejście audio": "Audioeingang",
    "Test mikrofonu": "Mikrofon testen",
    "Automatycznie": "Automatisch",
    "Odłączono": "Getrennt",
    "Inna aplikacja używa mikrofonu.": "Eine andere Anwendung verwendet das Mikrofon."
  },
  "el-GR": {
    "Urządzenia audio": "Συσκευές ήχου",
    "Wygląd": "Εμφάνιση",
    "Wyjście audio": "Έξοδος ήχου",
    "AutoConnect": "Αυτόματη σύνδεση",
    "Szukanie plików WAV i MP3…": "Αναζήτηση αρχείων WAV και MP3…",
    "Anulowanie…": "Ακύρωση…",
    "Nie wykryto pendrive’a.": "Δεν εντοπίστηκε μονάδα USB.",
    "Odczyt pendrive’a nie powiódł się.": "Δεν ήταν δυνατή η ανάγνωση της μονάδας USB.",
    "Anulowano.": "Ακυρώθηκε.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Δεν υπάρχουν αρχεία WAV ή MP3 στον ριζικό φάκελο.",
    "Można wyjąć pendrive.": "Μπορείτε να αφαιρέσετε τη μονάδα USB.",
    "Nie można uruchomić importu USB.": "Δεν ήταν δυνατή η έναρξη εισαγωγής USB.",
    "Dodano": "Προστέθηκε",
    "duplikaty": "διπλότυπα",
    "błędy": "λάθη",
    "Błąd importu": "Η εισαγωγή απέτυχε",
    "Moje dźwięki": "Οι ήχοι μου",
    "Pliki WAV i MP3": "Αρχεία WAV και MP3",
    "Dodaj dźwięki": "Προσθέστε ήχους",
    "Importuj z USB": "Εισαγωγή από USB",
    "Import z USB": "Εισαγωγή USB",
    "Anuluj": "Ακύρωση",
    "Klawiatura": "Πληκτρολόγιο",
    "Kontroler": "Ελεγκτής",
    "Wskaźnik": "Δείκτης",
    "Dźwięki drukarki": "Ήχοι εκτυπωτή",
    "Głośność": "Όγκος",
    "Radio internetowe": "Διαδικτυακό ραδιόφωνο",
    "Stacja": "Σταθμός",
    "Głośność radia": "Ένταση ραδιοφώνου",
    "Odtwórz": "Παίξτε",
    "Zatrzymaj radio": "Σταματήστε το ραδιόφωνο",
    "Dodaj do ulubionych": "Προσθήκη στα αγαπημένα",
    "Nazwa stacji": "Όνομα σταθμού",
    "Szukaj": "Αναζήτηση",
    "Kraje": "χωρών",
    "Ulubione": "Αγαπημένα",
    "Wstecz": "Προηγούμενο",
    "Dalej": "Επόμενο",
    "Wyłączony": "Απενεργοποίηση",
    "Wznosząca": "Αύξουσα",
    "Fanfara": "Φανφάρα",
    "Podwójny ton": "Διπλός τόνος",
    "Alarm": "Συναγερμός",
    "Start": "Έναρξη εκτύπωσης",
    "Zakończenie": "Η εκτύπωση ολοκληρώθηκε",
    "Pauza": "Παύση",
    "Błąd": "Σφάλμα",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Η υπηρεσία ήχου δεν είναι διαθέσιμη ή η εντολή απορρίφθηκε.",
    "Stop": "Σταμάτα",
    "Odsłuch": "Προεπισκόπηση",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Το ηχείο USB Audio Class δεν εντοπίστηκε. Συνδέστε ένα ηχείο στο U1.",
    "Błąd odtwarzania": "Σφάλμα αναπαραγωγής",
    "Radio gra": "Παίζει ραδιόφωνο",
    "Łączenie ze stacją…": "Σύνδεση με σταθμό…",
    "Głośnik USB gotowy": "Έτοιμο ηχείο USB",
    "Usuń z ulubionych": "Αφαίρεση από τα αγαπημένα",
    "Graj": "Παίξτε",
    "Pobieranie katalogu…": "Φόρτωση καταλόγου…",
    "Brak stacji na tej stronie.": "Δεν υπάρχουν σταθμοί σε αυτήν τη σελίδα.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Δεν ήταν δυνατή η φόρτωση του καταλόγου. Προσπαθήστε ξανά.",
    "Touchpad": "Touchpad",
    "Język": "Γλώσσα",
    "Paruj Bluetooth": "Σύζευξη Bluetooth",
    "Głośnik Bluetooth": "Ηχείο Bluetooth",
    "Połącz i użyj": "Συνδέστε και χρησιμοποιήστε",
    "Użyj USB": "Χρησιμοποιήστε USB",
    "Zamknij": "Κλείσιμο",
    "Szukanie głośników Bluetooth…": "Αναζήτηση για ηχεία Bluetooth…",
    "Łączenie…": "Σύνδεση…",
    "Brak adaptera Bluetooth USB.": "Δεν εντοπίστηκε προσαρμογέας USB Bluetooth.",
    "Wybierz głośnik.": "Επιλέξτε ένα ηχείο.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Δεν βρέθηκε ηχείο. Ενεργοποίηση λειτουργίας σύζευξης.",
    "Wybrano Bluetooth.": "Επιλέχθηκε η έξοδος Bluetooth.",
    "Wybrano USB.": "Επιλέχθηκε η έξοδος USB.",
    "Operacja Bluetooth nie powiodła się.": "Η λειτουργία Bluetooth απέτυχε.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Θέστε το ηχείο σε λειτουργία σύζευξης και αναζητήστε το.",
    "Wejście audio": "Είσοδος ήχου",
    "Test mikrofonu": "Δοκιμή μικροφώνου",
    "Automatycznie": "Αυτόματα",
    "Odłączono": "Αποσυνδέθηκε",
    "Inna aplikacja używa mikrofonu.": "Το μικρόφωνο χρησιμοποιείται από άλλη εφαρμογή."
  },
  "en-GB": {
    "Urządzenia audio": "Audio devices",
    "Wygląd": "Appearance",
    "Wyjście audio": "Audio output",
    "AutoConnect": "AutoConnect",
    "Szukanie plików WAV i MP3…": "Looking for WAV and MP3 files…",
    "Anulowanie…": "Cancelling…",
    "Nie wykryto pendrive’a.": "USB drive not detected.",
    "Odczyt pendrive’a nie powiódł się.": "Could not read the USB drive.",
    "Anulowano.": "Cancelled.",
    "Brak plików WAV i MP3 w katalogu głównym.": "No WAV or MP3 files in the root folder.",
    "Można wyjąć pendrive.": "You can remove the USB drive.",
    "Nie można uruchomić importu USB.": "Could not start USB import.",
    "Dodano": "Added",
    "duplikaty": "duplicates",
    "błędy": "errors",
    "Błąd importu": "Import failed",
    "Moje dźwięki": "My sounds",
    "Pliki WAV i MP3": "WAV and MP3 files",
    "Dodaj dźwięki": "Add sounds",
    "Importuj z USB": "Import from USB",
    "Import z USB": "USB import",
    "Anuluj": "Cancel",
    "Klawiatura": "Keyboard",
    "Kontroler": "Controller",
    "Wskaźnik": "Pointer",
    "Dźwięki drukarki": "Printer sounds",
    "Głośność": "Volume",
    "Radio internetowe": "Internet radio",
    "Stacja": "Station",
    "Głośność radia": "Radio volume",
    "Odtwórz": "Play",
    "Zatrzymaj radio": "Stop radio",
    "Dodaj do ulubionych": "Add to favorites",
    "Nazwa stacji": "Station name",
    "Szukaj": "Search",
    "Kraje": "Countries",
    "Ulubione": "Favorites",
    "Wstecz": "Previous",
    "Dalej": "Next",
    "Wyłączony": "Off",
    "Wznosząca": "Ascending",
    "Fanfara": "Fanfare",
    "Podwójny ton": "Double tone",
    "Alarm": "Alarm",
    "Start": "Print start",
    "Zakończenie": "Print complete",
    "Pauza": "Pause",
    "Błąd": "Error",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Audio service unavailable or command rejected.",
    "Stop": "Stop",
    "Odsłuch": "Preview",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "USB Audio Class speaker not detected. Connect a speaker to the U1.",
    "Błąd odtwarzania": "Playback error",
    "Radio gra": "Radio playing",
    "Łączenie ze stacją…": "Connecting to station…",
    "Głośnik USB gotowy": "USB speaker ready",
    "Usuń z ulubionych": "Remove from favorites",
    "Graj": "Play",
    "Pobieranie katalogu…": "Loading catalogue…",
    "Brak stacji na tej stronie.": "No stations on this page.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Could not load catalogue. Try again.",
    "Touchpad": "Touchpad",
    "Język": "Language",
    "Paruj Bluetooth": "Pair Bluetooth",
    "Głośnik Bluetooth": "Bluetooth speaker",
    "Połącz i użyj": "Connect and use",
    "Użyj USB": "Use USB",
    "Zamknij": "Close",
    "Szukanie głośników Bluetooth…": "Searching for Bluetooth speakers…",
    "Łączenie…": "Connecting…",
    "Brak adaptera Bluetooth USB.": "No USB Bluetooth adapter detected.",
    "Wybierz głośnik.": "Select a speaker.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "No speaker found. Enable pairing mode.",
    "Wybrano Bluetooth.": "Bluetooth output selected.",
    "Wybrano USB.": "USB output selected.",
    "Operacja Bluetooth nie powiodła się.": "Bluetooth operation failed.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Put the speaker in pairing mode and search for it.",
    "Wejście audio": "Audio input",
    "Test mikrofonu": "Test microphone",
    "Automatycznie": "Auto",
    "Odłączono": "Disconnected",
    "Inna aplikacja używa mikrofonu.": "Another application is using the microphone."
  },
  "es-ES": {
    "Urządzenia audio": "Dispositivos de audio",
    "Wygląd": "Apariencia",
    "Wyjście audio": "Salida de audio",
    "AutoConnect": "Conectar automáticamente",
    "Szukanie plików WAV i MP3…": "Buscando archivos WAV y MP3...",
    "Anulowanie…": "Cancelando…",
    "Nie wykryto pendrive’a.": "Unidad USB no detectada.",
    "Odczyt pendrive’a nie powiódł się.": "No se pudo leer la unidad USB.",
    "Anulowano.": "Cancelado.",
    "Brak plików WAV i MP3 w katalogu głównym.": "No hay archivos WAV o MP3 en la carpeta raíz.",
    "Można wyjąć pendrive.": "Puede quitar la unidad USB.",
    "Nie można uruchomić importu USB.": "No se pudo iniciar la importación USB.",
    "Dodano": "Añadido",
    "duplikaty": "duplicados",
    "błędy": "errores",
    "Błąd importu": "Importación fallida",
    "Moje dźwięki": "mis sonidos",
    "Pliki WAV i MP3": "Archivos WAV y MP3",
    "Dodaj dźwięki": "Agregar sonidos",
    "Importuj z USB": "Importar desde USB",
    "Import z USB": "importación USB",
    "Anuluj": "Cancelar",
    "Klawiatura": "Teclado",
    "Kontroler": "Controlador",
    "Wskaźnik": "puntero",
    "Dźwięki drukarki": "Sonidos de impresora",
    "Głośność": "Volumen",
    "Radio internetowe": "radio por internet",
    "Stacja": "Estación",
    "Głośność radia": "Volumen de la radio",
    "Odtwórz": "Jugar",
    "Zatrzymaj radio": "detener la radio",
    "Dodaj do ulubionych": "Añadir a favoritos",
    "Nazwa stacji": "Nombre de la estación",
    "Szukaj": "Buscar",
    "Kraje": "Países",
    "Ulubione": "Favoritos",
    "Wstecz": "Anterior",
    "Dalej": "Siguiente",
    "Wyłączony": "Apagado",
    "Wznosząca": "Ascendente",
    "Fanfara": "Fanfarria",
    "Podwójny ton": "doble tono",
    "Alarm": "alarma",
    "Start": "Inicio de impresión",
    "Zakończenie": "Impresión completa",
    "Pauza": "Pausa",
    "Błąd": "error",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Servicio de audio no disponible o comando rechazado.",
    "Stop": "Detener",
    "Odsłuch": "Vista previa",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Altavoz USB Audio Class no detectado. Conecte un altavoz al U1.",
    "Błąd odtwarzania": "Error de reproducción",
    "Radio gra": "Reproducción de radio",
    "Łączenie ze stacją…": "Conectando a la estación…",
    "Głośnik USB gotowy": "Altavoz USB listo",
    "Usuń z ulubionych": "Quitar de favoritos",
    "Graj": "Jugar",
    "Pobieranie katalogu…": "Cargando catálogo…",
    "Brak stacji na tej stronie.": "No hay estaciones en esta página.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "No se pudo cargar el catálogo. Intentar otra vez.",
    "Touchpad": "Panel táctil",
    "Język": "Idioma",
    "Paruj Bluetooth": "Emparejar Bluetooth",
    "Głośnik Bluetooth": "altavoz bluetooth",
    "Połącz i użyj": "Conectar y usar",
    "Użyj USB": "Usar USB",
    "Zamknij": "Cerrar",
    "Szukanie głośników Bluetooth…": "Buscando altavoces Bluetooth...",
    "Łączenie…": "Conectando…",
    "Brak adaptera Bluetooth USB.": "No se detectó ningún adaptador Bluetooth USB.",
    "Wybierz głośnik.": "Seleccione un orador.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "No se encontró ningún altavoz. Habilite el modo de emparejamiento.",
    "Wybrano Bluetooth.": "Salida Bluetooth seleccionada.",
    "Wybrano USB.": "Salida USB seleccionada.",
    "Operacja Bluetooth nie powiodła się.": "La operación de Bluetooth falló.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Pon el altavoz en modo de emparejamiento y búscalo.",
    "Wejście audio": "Entrada de audio",
    "Test mikrofonu": "Probar micrófono",
    "Automatycznie": "Automático",
    "Odłączono": "Desconectado",
    "Inna aplikacja używa mikrofonu.": "Otra aplicación está usando el micrófono."
  },
  "fi-FI": {
    "Urządzenia audio": "Äänilaitteet",
    "Wygląd": "Ulkoasu",
    "Wyjście audio": "Äänilähtö",
    "AutoConnect": "Yhdistä automaattisesti",
    "Szukanie plików WAV i MP3…": "Etsitään WAV- ja MP3-tiedostoja…",
    "Anulowanie…": "Peruutetaan…",
    "Nie wykryto pendrive’a.": "USB-asemaa ei havaittu.",
    "Odczyt pendrive’a nie powiódł się.": "USB-asemaa ei voitu lukea.",
    "Anulowano.": "Peruutettu.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Ei WAV- tai MP3-tiedostoja juurikansiossa.",
    "Można wyjąć pendrive.": "Voit poistaa USB-aseman.",
    "Nie można uruchomić importu USB.": "USB-tuontia ei voitu käynnistää.",
    "Dodano": "Lisätty",
    "duplikaty": "kaksoiskappaleet",
    "błędy": "virheitä",
    "Błąd importu": "Tuonti epäonnistui",
    "Moje dźwięki": "Minun äänet",
    "Pliki WAV i MP3": "WAV- ja MP3-tiedostoja",
    "Dodaj dźwięki": "Lisää ääniä",
    "Importuj z USB": "Tuo USB:stä",
    "Import z USB": "USB-tuonti",
    "Anuluj": "Peruuta",
    "Klawiatura": "Näppäimistö",
    "Kontroler": "Ohjain",
    "Wskaźnik": "Osoitin",
    "Dźwięki drukarki": "Tulostimen äänet",
    "Głośność": "Äänenvoimakkuus",
    "Radio internetowe": "Internet-radio",
    "Stacja": "asema",
    "Głośność radia": "Radion äänenvoimakkuus",
    "Odtwórz": "Pelaa",
    "Zatrzymaj radio": "Lopeta radio",
    "Dodaj do ulubionych": "Lisää suosikkeihin",
    "Nazwa stacji": "Aseman nimi",
    "Szukaj": "Etsi",
    "Kraje": "maat",
    "Ulubione": "Suosikit",
    "Wstecz": "Edellinen",
    "Dalej": "Seuraava",
    "Wyłączony": "Pois päältä",
    "Wznosząca": "Nouseva",
    "Fanfara": "Fanfaari",
    "Podwójny ton": "Kaksinkertainen sävy",
    "Alarm": "Hälytys",
    "Start": "Tulostuksen aloitus",
    "Zakończenie": "Tulostus valmis",
    "Pauza": "Tauko",
    "Błąd": "Virhe",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Äänipalvelu ei ole käytettävissä tai komento hylätty.",
    "Stop": "Pysähdy",
    "Odsłuch": "Esikatselu",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "USB-ääniluokan kaiutinta ei tunnistettu. Liitä kaiutin U1:een.",
    "Błąd odtwarzania": "Toistovirhe",
    "Radio gra": "Radion soitto",
    "Łączenie ze stacją…": "Yhdistetään asemaan…",
    "Głośnik USB gotowy": "USB-kaiutin valmiina",
    "Usuń z ulubionych": "Poista suosikeista",
    "Graj": "Pelaa",
    "Pobieranie katalogu…": "Ladataan luetteloa…",
    "Brak stacji na tej stronie.": "Tällä sivulla ei ole asemia.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Katalogia ei voitu ladata. Yritä uudelleen.",
    "Touchpad": "Kosketuslevy",
    "Język": "Kieli",
    "Paruj Bluetooth": "Yhdistä Bluetooth",
    "Głośnik Bluetooth": "Bluetooth kaiutin",
    "Połącz i użyj": "Yhdistä ja käytä",
    "Użyj USB": "Käytä USB:tä",
    "Zamknij": "Sulje",
    "Szukanie głośników Bluetooth…": "Haetaan Bluetooth-kaiuttimia…",
    "Łączenie…": "Yhdistetään…",
    "Brak adaptera Bluetooth USB.": "USB Bluetooth -sovitinta ei havaittu.",
    "Wybierz głośnik.": "Valitse kaiutin.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Kaiutinta ei löytynyt. Ota pariliitostila käyttöön.",
    "Wybrano Bluetooth.": "Bluetooth-lähtö valittu.",
    "Wybrano USB.": "USB-lähtö valittu.",
    "Operacja Bluetooth nie powiodła się.": "Bluetooth-toiminto epäonnistui.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Aseta kaiutin pariliitostilaan ja etsi se.",
    "Wejście audio": "Äänitulo",
    "Test mikrofonu": "Testaa mikrofonia",
    "Automatycznie": "Automaattinen",
    "Odłączono": "Irrotettu",
    "Inna aplikacja używa mikrofonu.": "Toinen sovellus käyttää mikrofonia."
  },
  "fr-FR": {
    "Urządzenia audio": "Appareils audio",
    "Wygląd": "Apparence",
    "Wyjście audio": "Sortie audio",
    "AutoConnect": "Connexion automatique",
    "Szukanie plików WAV i MP3…": "Vous recherchez des fichiers WAV et MP3…",
    "Anulowanie…": "Annulation…",
    "Nie wykryto pendrive’a.": "Clé USB non détectée.",
    "Odczyt pendrive’a nie powiódł się.": "Impossible de lire la clé USB.",
    "Anulowano.": "Annulé.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Aucun fichier WAV ou MP3 dans le dossier racine.",
    "Można wyjąć pendrive.": "Vous pouvez retirer la clé USB.",
    "Nie można uruchomić importu USB.": "Impossible de démarrer l'importation USB.",
    "Dodano": "Ajouté",
    "duplikaty": "doublons",
    "błędy": "erreurs",
    "Błąd importu": "Échec de l'importation",
    "Moje dźwięki": "Mes sons",
    "Pliki WAV i MP3": "Fichiers WAV et MP3",
    "Dodaj dźwięki": "Ajouter des sons",
    "Importuj z USB": "Importer depuis USB",
    "Import z USB": "Importation USB",
    "Anuluj": "Annuler",
    "Klawiatura": "Clavier",
    "Kontroler": "Contrôleur",
    "Wskaźnik": "Pointeur",
    "Dźwięki drukarki": "Sons d'imprimante",
    "Głośność": "Volume",
    "Radio internetowe": "Radio Internet",
    "Stacja": "Gare",
    "Głośność radia": "Volume radio",
    "Odtwórz": "Jouer",
    "Zatrzymaj radio": "Arrêter la radio",
    "Dodaj do ulubionych": "Ajouter aux favoris",
    "Nazwa stacji": "Nom de la station",
    "Szukaj": "Rechercher",
    "Kraje": "Pays",
    "Ulubione": "Favoris",
    "Wstecz": "Précédent",
    "Dalej": "Suivant",
    "Wyłączony": "Désactivé",
    "Wznosząca": "Ascendant",
    "Fanfara": "Fanfare",
    "Podwójny ton": "Double ton",
    "Alarm": "Alarme",
    "Start": "Début de l'impression",
    "Zakończenie": "Impression terminée",
    "Pauza": "Pause",
    "Błąd": "Erreur",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Service audio indisponible ou commande rejetée.",
    "Stop": "Arrêter",
    "Odsłuch": "Aperçu",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Haut-parleur USB Audio Class non détecté. Connectez un haut-parleur au U1.",
    "Błąd odtwarzania": "Erreur de lecture",
    "Radio gra": "Lecture de la radio",
    "Łączenie ze stacją…": "Connexion à la gare…",
    "Głośnik USB gotowy": "Haut-parleur USB prêt",
    "Usuń z ulubionych": "Supprimer des favoris",
    "Graj": "Jouer",
    "Pobieranie katalogu…": "Chargement du catalogue…",
    "Brak stacji na tej stronie.": "Aucune station sur cette page.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Impossible de charger le catalogue. Essayer à nouveau.",
    "Touchpad": "Pavé tactile",
    "Język": "Langue",
    "Paruj Bluetooth": "Associer Bluetooth",
    "Głośnik Bluetooth": "Haut-parleur Bluetooth",
    "Połącz i użyj": "Connectez-vous et utilisez",
    "Użyj USB": "Utiliser USB",
    "Zamknij": "Fermer",
    "Szukanie głośników Bluetooth…": "Recherche de haut-parleurs Bluetooth…",
    "Łączenie…": "Connexion…",
    "Brak adaptera Bluetooth USB.": "Aucun adaptateur USB Bluetooth détecté.",
    "Wybierz głośnik.": "Sélectionnez un haut-parleur.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Aucun haut-parleur trouvé. Activez le mode d'appairage.",
    "Wybrano Bluetooth.": "Sortie Bluetooth sélectionnée.",
    "Wybrano USB.": "Sortie USB sélectionnée.",
    "Operacja Bluetooth nie powiodła się.": "L'opération Bluetooth a échoué.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Mettez l'enceinte en mode d'appairage et recherchez-la.",
    "Wejście audio": "Entrée audio",
    "Test mikrofonu": "Tester le micro",
    "Automatycznie": "Automatique",
    "Odłączono": "Déconnecté",
    "Inna aplikacja używa mikrofonu.": "Une autre application utilise le microphone."
  },
  "he-IL": {
    "Urządzenia audio": "התקני שמע",
    "Wygląd": "מראה",
    "Wyjście audio": "פלט שמע",
    "AutoConnect": "חיבור אוטומטי",
    "Szukanie plików WAV i MP3…": "מחפש קבצי WAV ו-MP3...",
    "Anulowanie…": "מבטל...",
    "Nie wykryto pendrive’a.": "כונן USB לא זוהה.",
    "Odczyt pendrive’a nie powiódł się.": "לא ניתן היה לקרוא את כונן ה-USB.",
    "Anulowano.": "בּוּטלָה.",
    "Brak plików WAV i MP3 w katalogu głównym.": "אין קבצי WAV או MP3 בתיקיית השורש.",
    "Można wyjąć pendrive.": "אתה יכול להסיר את כונן ה-USB.",
    "Nie można uruchomić importu USB.": "לא ניתן היה להפעיל ייבוא ​​USB.",
    "Dodano": "נוסף",
    "duplikaty": "כפילויות",
    "błędy": "שגיאות",
    "Błąd importu": "הייבוא נכשל",
    "Moje dźwięki": "הצלילים שלי",
    "Pliki WAV i MP3": "קבצי WAV ו-MP3",
    "Dodaj dźwięki": "הוסף צלילים",
    "Importuj z USB": "ייבוא מ-USB",
    "Import z USB": "ייבוא USB",
    "Anuluj": "ביטול",
    "Klawiatura": "מקלדת",
    "Kontroler": "בקר",
    "Wskaźnik": "מצביע",
    "Dźwięki drukarki": "צלילי המדפסת",
    "Głośność": "נפח",
    "Radio internetowe": "רדיו אינטרנט",
    "Stacja": "תחנה",
    "Głośność radia": "עוצמת הרדיו",
    "Odtwórz": "שחק",
    "Zatrzymaj radio": "תפסיק את הרדיו",
    "Dodaj do ulubionych": "הוסף למועדפים",
    "Nazwa stacji": "שם התחנה",
    "Szukaj": "חפש",
    "Kraje": "מדינות",
    "Ulubione": "מועדפים",
    "Wstecz": "הקודם",
    "Dalej": "הבא",
    "Wyłączony": "כבוי",
    "Wznosząca": "עולה",
    "Fanfara": "תרועה",
    "Podwójny ton": "טון כפול",
    "Alarm": "אזעקה",
    "Start": "התחלת הדפסה",
    "Zakończenie": "ההדפסה הושלמה",
    "Pauza": "השהה",
    "Błąd": "שגיאה",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "שירות השמע אינו זמין או הפקודה נדחתה.",
    "Stop": "עצור",
    "Odsłuch": "תצוגה מקדימה",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "רמקול USB Audio Class לא זוהה. חבר רמקול ל-U1.",
    "Błąd odtwarzania": "שגיאת השמעה",
    "Radio gra": "רדיו מתנגן",
    "Łączenie ze stacją…": "מתחבר לתחנה...",
    "Głośnik USB gotowy": "רמקול USB מוכן",
    "Usuń z ulubionych": "הסר מהמועדפים",
    "Graj": "שחק",
    "Pobieranie katalogu…": "טוען קטלוג...",
    "Brak stacji na tej stronie.": "אין תחנות בדף זה.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "לא ניתן היה לטעון את הקטלוג. נסה שוב.",
    "Touchpad": "משטח מגע",
    "Język": "שפה",
    "Paruj Bluetooth": "התאם Bluetooth",
    "Głośnik Bluetooth": "רמקול בלוטות'",
    "Połącz i użyj": "התחבר והשתמש",
    "Użyj USB": "השתמש ב-USB",
    "Zamknij": "סגור",
    "Szukanie głośników Bluetooth…": "מחפש רמקולים Bluetooth...",
    "Łączenie…": "מתחבר...",
    "Brak adaptera Bluetooth USB.": "לא זוהה מתאם USB Bluetooth.",
    "Wybierz głośnik.": "בחר רמקול.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "לא נמצא רמקול. אפשר מצב התאמה.",
    "Wybrano Bluetooth.": "פלט Bluetooth נבחר.",
    "Wybrano USB.": "פלט USB נבחר.",
    "Operacja Bluetooth nie powiodła się.": "פעולת Bluetooth נכשלה.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "הכניסו את הרמקול למצב צימוד וחפשו אותו.",
    "Wejście audio": "קלט שמע",
    "Test mikrofonu": "בדיקת מיקרופון",
    "Automatycznie": "אוטומטי",
    "Odłączono": "מנותק",
    "Inna aplikacja używa mikrofonu.": "יישום אחר משתמש במיקרופון."
  },
  "hu-HU": {
    "Urządzenia audio": "Hangeszközök",
    "Wygląd": "Megjelenés",
    "Wyjście audio": "Hangkimenet",
    "AutoConnect": "Automatikus csatlakozás",
    "Szukanie plików WAV i MP3…": "WAV és MP3 fájlok keresése…",
    "Anulowanie…": "Lemondás…",
    "Nie wykryto pendrive’a.": "USB-meghajtó nem észlelhető.",
    "Odczyt pendrive’a nie powiódł się.": "Nem sikerült beolvasni az USB-meghajtót.",
    "Anulowano.": "Törölve.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Nincsenek WAV vagy MP3 fájlok a gyökérmappában.",
    "Można wyjąć pendrive.": "Eltávolíthatja az USB-meghajtót.",
    "Nie można uruchomić importu USB.": "Nem sikerült elindítani az USB-importálást.",
    "Dodano": "Hozzáadva",
    "duplikaty": "másolatok",
    "błędy": "hibákat",
    "Błąd importu": "Az importálás sikertelen",
    "Moje dźwięki": "A hangjaim",
    "Pliki WAV i MP3": "WAV és MP3 fájlok",
    "Dodaj dźwięki": "Hangok hozzáadása",
    "Importuj z USB": "Importálás USB-ről",
    "Import z USB": "USB importálás",
    "Anuluj": "Mégse",
    "Klawiatura": "Billentyűzet",
    "Kontroler": "Vezérlő",
    "Wskaźnik": "Mutató",
    "Dźwięki drukarki": "Nyomtató hangok",
    "Głośność": "kötet",
    "Radio internetowe": "Internetes rádió",
    "Stacja": "Állomás",
    "Głośność radia": "Rádió hangereje",
    "Odtwórz": "Játssz",
    "Zatrzymaj radio": "Állítsa le a rádiót",
    "Dodaj do ulubionych": "Hozzáadás a kedvencekhez",
    "Nazwa stacji": "Állomás neve",
    "Szukaj": "Keresés",
    "Kraje": "Országok",
    "Ulubione": "Kedvencek",
    "Wstecz": "Előző",
    "Dalej": "Következő",
    "Wyłączony": "Ki",
    "Wznosząca": "Emelkedő",
    "Fanfara": "Fanfár",
    "Podwójny ton": "Dupla hang",
    "Alarm": "Riasztás",
    "Start": "Nyomtatás indítása",
    "Zakończenie": "Nyomtatás kész",
    "Pauza": "Szünet",
    "Błąd": "Hiba",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Az audioszolgáltatás nem érhető el, vagy a parancs elutasítva.",
    "Stop": "Állj",
    "Odsłuch": "Előnézet",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Az USB audioosztályú hangszóró nem észlelhető. Csatlakoztasson hangszórót az U1-hez.",
    "Błąd odtwarzania": "Lejátszási hiba",
    "Radio gra": "Rádió szól",
    "Łączenie ze stacją…": "Csatlakozás az állomáshoz…",
    "Głośnik USB gotowy": "USB hangszóró készen áll",
    "Usuń z ulubionych": "Eltávolítás a kedvencek közül",
    "Graj": "Játssz",
    "Pobieranie katalogu…": "Katalógus betöltése…",
    "Brak stacji na tej stronie.": "Nincsenek állomások ezen az oldalon.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Nem sikerült betölteni a katalógust. Próbáld újra.",
    "Touchpad": "Érintőpad",
    "Język": "Nyelv",
    "Paruj Bluetooth": "Bluetooth párosítás",
    "Głośnik Bluetooth": "Bluetooth hangszóró",
    "Połącz i użyj": "Csatlakoztassa és használja",
    "Użyj USB": "Használjon USB-t",
    "Zamknij": "Bezárás",
    "Szukanie głośników Bluetooth…": "Bluetooth hangszórók keresése…",
    "Łączenie…": "Csatlakozás…",
    "Brak adaptera Bluetooth USB.": "Nem észlelhető USB Bluetooth adapter.",
    "Wybierz głośnik.": "Válasszon ki egy hangszórót.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Nem található hangszóró. A párosítási mód engedélyezése.",
    "Wybrano Bluetooth.": "Bluetooth kimenet kiválasztva.",
    "Wybrano USB.": "USB kimenet kiválasztva.",
    "Operacja Bluetooth nie powiodła się.": "A Bluetooth művelet meghiúsult.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Állítsa a hangszórót párosítási módba, és keresse meg.",
    "Wejście audio": "Hangbemenet",
    "Test mikrofonu": "Mikrofon tesztelése",
    "Automatycznie": "Automatikus",
    "Odłączono": "Leválasztva",
    "Inna aplikacja używa mikrofonu.": "Egy másik alkalmazás használja a mikrofont."
  },
  "id-ID": {
    "Urządzenia audio": "Perangkat audio",
    "Wygląd": "Tampilan",
    "Wyjście audio": "Keluaran audio",
    "AutoConnect": "Hubungkan otomatis",
    "Szukanie plików WAV i MP3…": "Mencari file WAV dan MP3…",
    "Anulowanie…": "Membatalkan…",
    "Nie wykryto pendrive’a.": "Drive USB tidak terdeteksi.",
    "Odczyt pendrive’a nie powiódł się.": "Tidak dapat membaca drive USB.",
    "Anulowano.": "Dibatalkan.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Tidak ada file WAV atau MP3 di folder root.",
    "Można wyjąć pendrive.": "Anda dapat melepas drive USB.",
    "Nie można uruchomić importu USB.": "Tidak dapat memulai impor USB.",
    "Dodano": "Ditambahkan",
    "duplikaty": "duplikat",
    "błędy": "kesalahan",
    "Błąd importu": "Impor gagal",
    "Moje dźwięki": "Suaraku",
    "Pliki WAV i MP3": "File WAV dan MP3",
    "Dodaj dźwięki": "Tambahkan suara",
    "Importuj z USB": "Impor dari USB",
    "Import z USB": "Impor USB",
    "Anuluj": "Batal",
    "Klawiatura": "papan ketik",
    "Kontroler": "Pengendali",
    "Wskaźnik": "penunjuk",
    "Dźwięki drukarki": "Suara pencetak",
    "Głośność": "Volume",
    "Radio internetowe": "radio internet",
    "Stacja": "Stasiun",
    "Głośność radia": "volume radio",
    "Odtwórz": "Mainkan",
    "Zatrzymaj radio": "Hentikan radionya",
    "Dodaj do ulubionych": "Tambahkan ke favorit",
    "Nazwa stacji": "Nama stasiun",
    "Szukaj": "Cari",
    "Kraje": "Negara",
    "Ulubione": "Favorit",
    "Wstecz": "Sebelumnya",
    "Dalej": "Berikutnya",
    "Wyłączony": "Mati",
    "Wznosząca": "Naik",
    "Fanfara": "Kemeriahan",
    "Podwójny ton": "Nada ganda",
    "Alarm": "Alarm",
    "Start": "Percetakan dimulai",
    "Zakończenie": "Pencetakan selesai",
    "Pauza": "Jeda",
    "Błąd": "Kesalahan",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Layanan audio tidak tersedia atau perintah ditolak.",
    "Stop": "Berhenti",
    "Odsłuch": "Pratinjau",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Speaker Kelas Audio USB tidak terdeteksi. Hubungkan speaker ke U1.",
    "Błąd odtwarzania": "Kesalahan pemutaran",
    "Radio gra": "Pemutaran radio",
    "Łączenie ze stacją…": "Menghubungkan ke stasiun…",
    "Głośnik USB gotowy": "Speaker USB sudah siap",
    "Usuń z ulubionych": "Hapus dari favorit",
    "Graj": "Mainkan",
    "Pobieranie katalogu…": "Memuat katalog…",
    "Brak stacji na tej stronie.": "Tidak ada stasiun di halaman ini.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Tidak dapat memuat katalog. Coba lagi.",
    "Touchpad": "Panel sentuh",
    "Język": "Bahasa",
    "Paruj Bluetooth": "Pasangkan Bluetooth",
    "Głośnik Bluetooth": "pengeras suara Bluetooth",
    "Połącz i użyj": "Hubungkan dan gunakan",
    "Użyj USB": "Gunakan USB",
    "Zamknij": "Tutup",
    "Szukanie głośników Bluetooth…": "Mencari speaker Bluetooth…",
    "Łączenie…": "Menghubungkan…",
    "Brak adaptera Bluetooth USB.": "Tidak ada adaptor USB Bluetooth yang terdeteksi.",
    "Wybierz głośnik.": "Pilih pembicara.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Tidak ada pembicara yang ditemukan. Aktifkan mode berpasangan.",
    "Wybrano Bluetooth.": "Keluaran Bluetooth dipilih.",
    "Wybrano USB.": "Keluaran USB dipilih.",
    "Operacja Bluetooth nie powiodła się.": "Operasi Bluetooth gagal.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Letakkan speaker dalam mode berpasangan dan cari.",
    "Wejście audio": "Masukan audio",
    "Test mikrofonu": "Uji mikrofon",
    "Automatycznie": "Otomatis",
    "Odłączono": "Terputus",
    "Inna aplikacja używa mikrofonu.": "Mikrofon sedang digunakan oleh aplikasi lain."
  },
  "it-IT": {
    "Urządzenia audio": "Dispositivi audio",
    "Wygląd": "Aspetto",
    "Wyjście audio": "Uscita audio",
    "AutoConnect": "Connessione automatica",
    "Szukanie plików WAV i MP3…": "Ricerca di file WAV e MP3…",
    "Anulowanie…": "Annullamento…",
    "Nie wykryto pendrive’a.": "Chiavetta USB non rilevata.",
    "Odczyt pendrive’a nie powiódł się.": "Impossibile leggere la chiavetta USB.",
    "Anulowano.": "Annullato.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Nessun file WAV o MP3 nella cartella principale.",
    "Można wyjąć pendrive.": "Puoi rimuovere la chiavetta USB.",
    "Nie można uruchomić importu USB.": "Impossibile avviare l’importazione USB.",
    "Dodano": "Aggiunti",
    "duplikaty": "duplicati",
    "błędy": "errori",
    "Błąd importu": "Importazione non riuscita",
    "Moje dźwięki": "I miei suoni",
    "Pliki WAV i MP3": "File WAV e MP3",
    "Dodaj dźwięki": "Aggiungi suoni",
    "Importuj z USB": "Importa da USB",
    "Import z USB": "Importazione USB",
    "Anuluj": "Annulla",
    "Klawiatura": "Tastiera",
    "Kontroler": "Controller",
    "Wskaźnik": "Puntatore",
    "Dźwięki drukarki": "Suoni della stampante",
    "Głośność": "Volume",
    "Radio internetowe": "Radio Internet",
    "Stacja": "Stazione",
    "Głośność radia": "Volume radio",
    "Odtwórz": "Riproduci",
    "Zatrzymaj radio": "Ferma radio",
    "Dodaj do ulubionych": "Aggiungi ai preferiti",
    "Nazwa stacji": "Nome della stazione",
    "Szukaj": "Cerca",
    "Kraje": "Paesi",
    "Ulubione": "Preferiti",
    "Wstecz": "Indietro",
    "Dalej": "Avanti",
    "Wyłączony": "Disattivato",
    "Wznosząca": "Melodia crescente",
    "Fanfara": "Fanfara",
    "Podwójny ton": "Doppio tono",
    "Alarm": "Allarme",
    "Start": "Inizio stampa",
    "Zakończenie": "Fine stampa",
    "Pauza": "Pausa",
    "Błąd": "Errore",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Servizio audio non disponibile o comando rifiutato.",
    "Stop": "Ferma",
    "Odsłuch": "Ascolta",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Altoparlante USB Audio Class non rilevato. Collega un altoparlante alla U1.",
    "Błąd odtwarzania": "Errore di riproduzione",
    "Radio gra": "Radio in riproduzione",
    "Łączenie ze stacją…": "Connessione alla stazione…",
    "Głośnik USB gotowy": "Altoparlante USB pronto",
    "Usuń z ulubionych": "Rimuovi dai preferiti",
    "Graj": "Riproduci",
    "Pobieranie katalogu…": "Caricamento del catalogo…",
    "Brak stacji na tej stronie.": "Nessuna stazione in questa pagina.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Impossibile caricare il catalogo. Riprova.",
    "Touchpad": "Touchpad",
    "Język": "Lingua",
    "Paruj Bluetooth": "Associa Bluetooth",
    "Głośnik Bluetooth": "Altoparlante Bluetooth",
    "Połącz i użyj": "Connetti e usa",
    "Użyj USB": "Usa USB",
    "Zamknij": "Chiudi",
    "Szukanie głośników Bluetooth…": "Ricerca di altoparlanti Bluetooth…",
    "Łączenie…": "Connessione…",
    "Brak adaptera Bluetooth USB.": "Adattatore Bluetooth USB non rilevato.",
    "Wybierz głośnik.": "Seleziona un altoparlante.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Nessun altoparlante trovato. Attiva la modalità di associazione.",
    "Wybrano Bluetooth.": "Uscita Bluetooth selezionata.",
    "Wybrano USB.": "Uscita USB selezionata.",
    "Operacja Bluetooth nie powiodła się.": "Operazione Bluetooth non riuscita.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Attiva la modalità di associazione e cerca l’altoparlante.",
    "Wejście audio": "Ingresso audio",
    "Test mikrofonu": "Prova microfono",
    "Automatycznie": "Automatico",
    "Odłączono": "Scollegato",
    "Inna aplikacja używa mikrofonu.": "Un’altra applicazione sta usando il microfono."
  },
  "nb-NO": {
    "Urządzenia audio": "Lydenheter",
    "Wygląd": "Utseende",
    "Wyjście audio": "Lydutgang",
    "AutoConnect": "Koble til automatisk",
    "Szukanie plików WAV i MP3…": "Ser etter WAV- og MP3-filer...",
    "Anulowanie…": "Avbryter …",
    "Nie wykryto pendrive’a.": "USB-stasjon ble ikke oppdaget.",
    "Odczyt pendrive’a nie powiódł się.": "Kunne ikke lese USB-stasjonen.",
    "Anulowano.": "Kansellert.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Ingen WAV- eller MP3-filer i rotmappen.",
    "Można wyjąć pendrive.": "Du kan fjerne USB-stasjonen.",
    "Nie można uruchomić importu USB.": "Kunne ikke starte USB-import.",
    "Dodano": "Lagt til",
    "duplikaty": "duplikater",
    "błędy": "feil",
    "Błąd importu": "Import mislyktes",
    "Moje dźwięki": "Lydene mine",
    "Pliki WAV i MP3": "WAV- og MP3-filer",
    "Dodaj dźwięki": "Legg til lyder",
    "Importuj z USB": "Importer fra USB",
    "Import z USB": "USB import",
    "Anuluj": "Avbryt",
    "Klawiatura": "Tastatur",
    "Kontroler": "Kontroller",
    "Wskaźnik": "Peker",
    "Dźwięki drukarki": "Skriveren lyder",
    "Głośność": "Volum",
    "Radio internetowe": "Internett-radio",
    "Stacja": "Stasjon",
    "Głośność radia": "Radiovolum",
    "Odtwórz": "Spill",
    "Zatrzymaj radio": "Stopp radioen",
    "Dodaj do ulubionych": "Legg til i favoritter",
    "Nazwa stacji": "Stasjonsnavn",
    "Szukaj": "Søk",
    "Kraje": "Land",
    "Ulubione": "Favoritter",
    "Wstecz": "Forrige",
    "Dalej": "Neste",
    "Wyłączony": "Av",
    "Wznosząca": "Stigende",
    "Fanfara": "Fanfare",
    "Podwójny ton": "Dobbel tone",
    "Alarm": "Alarm",
    "Start": "Start utskrift",
    "Zakończenie": "Utskriften er fullført",
    "Pauza": "Pause",
    "Błąd": "Feil",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Lydtjenesten er utilgjengelig eller kommandoen er avvist.",
    "Stop": "Stopp",
    "Odsłuch": "Forhåndsvisning",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "USB Audio Class-høyttaler ikke oppdaget. Koble en høyttaler til U1.",
    "Błąd odtwarzania": "Avspillingsfeil",
    "Radio gra": "Radio spiller",
    "Łączenie ze stacją…": "Kobler til stasjonen …",
    "Głośnik USB gotowy": "USB-høyttaler klar",
    "Usuń z ulubionych": "Fjern fra favoritter",
    "Graj": "Spill",
    "Pobieranie katalogu…": "Laster katalog …",
    "Brak stacji na tej stronie.": "Ingen stasjoner på denne siden.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Kunne ikke laste katalogen. Prøv igjen.",
    "Touchpad": "Touchpad",
    "Język": "Språk",
    "Paruj Bluetooth": "Par Bluetooth",
    "Głośnik Bluetooth": "Bluetooth høyttaler",
    "Połącz i użyj": "Koble til og bruk",
    "Użyj USB": "Bruk USB",
    "Zamknij": "Lukk",
    "Szukanie głośników Bluetooth…": "Søker etter Bluetooth-høyttalere …",
    "Łączenie…": "Kobler til …",
    "Brak adaptera Bluetooth USB.": "Ingen USB Bluetooth-adapter oppdaget.",
    "Wybierz głośnik.": "Velg en høyttaler.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Ingen høyttaler funnet. Aktiver sammenkoblingsmodus.",
    "Wybrano Bluetooth.": "Bluetooth-utgang valgt.",
    "Wybrano USB.": "USB-utgang valgt.",
    "Operacja Bluetooth nie powiodła się.": "Bluetooth-operasjonen mislyktes.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Sett høyttaleren i sammenkoblingsmodus og søk etter den.",
    "Wejście audio": "Lydinngang",
    "Test mikrofonu": "Test mikrofon",
    "Automatycznie": "Automatisk",
    "Odłączono": "Frakoblet",
    "Inna aplikacja używa mikrofonu.": "En annen app bruker mikrofonen."
  },
  "nl-NL": {
    "Urządzenia audio": "Audioapparaten",
    "Wygląd": "Weergave",
    "Wyjście audio": "Audio-uitgang",
    "AutoConnect": "Automatisch verbinden",
    "Szukanie plików WAV i MP3…": "Op zoek naar WAV- en MP3-bestanden…",
    "Anulowanie…": "Annuleren…",
    "Nie wykryto pendrive’a.": "USB-station niet gedetecteerd.",
    "Odczyt pendrive’a nie powiódł się.": "Kon het USB-station niet lezen.",
    "Anulowano.": "Geannuleerd.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Geen WAV- of MP3-bestanden in de hoofdmap.",
    "Można wyjąć pendrive.": "U kunt het USB-station verwijderen.",
    "Nie można uruchomić importu USB.": "Kan USB-import niet starten.",
    "Dodano": "Toegevoegd",
    "duplikaty": "duplicaten",
    "błędy": "fouten",
    "Błąd importu": "Importeren is mislukt",
    "Moje dźwięki": "Mijn geluiden",
    "Pliki WAV i MP3": "WAV- en MP3-bestanden",
    "Dodaj dźwięki": "Voeg geluiden toe",
    "Importuj z USB": "Importeren vanaf USB",
    "Import z USB": "USB-import",
    "Anuluj": "Annuleren",
    "Klawiatura": "Toetsenbord",
    "Kontroler": "Controleur",
    "Wskaźnik": "Aanwijzer",
    "Dźwięki drukarki": "Printergeluiden",
    "Głośność": "Volume",
    "Radio internetowe": "Internetradio",
    "Stacja": "Station",
    "Głośność radia": "Radiovolume",
    "Odtwórz": "Spelen",
    "Zatrzymaj radio": "Radio stoppen",
    "Dodaj do ulubionych": "Toevoegen aan favorieten",
    "Nazwa stacji": "Stationsnaam",
    "Szukaj": "Zoeken",
    "Kraje": "Landen",
    "Ulubione": "Favorieten",
    "Wstecz": "Vorige",
    "Dalej": "Volgende",
    "Wyłączony": "Uit",
    "Wznosząca": "Oplopend",
    "Fanfara": "Fanfare",
    "Podwójny ton": "Dubbele toon",
    "Alarm": "Alarm",
    "Start": "Afdrukken starten",
    "Zakończenie": "Afdrukken voltooid",
    "Pauza": "Pauze",
    "Błąd": "Fout",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Audioservice niet beschikbaar of opdracht afgewezen.",
    "Stop": "Stop",
    "Odsłuch": "Voorbeeld",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "USB Audio Class-luidspreker niet gedetecteerd. Sluit een luidspreker aan op de U1.",
    "Błąd odtwarzania": "Afspeelfout",
    "Radio gra": "Radio speelt",
    "Łączenie ze stacją…": "Verbinding maken met station…",
    "Głośnik USB gotowy": "USB-luidspreker gereed",
    "Usuń z ulubionych": "Verwijderen uit favorieten",
    "Graj": "Spelen",
    "Pobieranie katalogu…": "Catalogus laden...",
    "Brak stacji na tej stronie.": "Geen stations op deze pagina.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Kan catalogus niet laden. Probeer het opnieuw.",
    "Touchpad": "Touchpad",
    "Język": "Taal",
    "Paruj Bluetooth": "Koppel Bluetooth",
    "Głośnik Bluetooth": "Bluetooth-luidspreker",
    "Połącz i użyj": "Verbinden en gebruiken",
    "Użyj USB": "Gebruik USB",
    "Zamknij": "Sluiten",
    "Szukanie głośników Bluetooth…": "Zoeken naar Bluetooth-luidsprekers…",
    "Łączenie…": "Verbinden…",
    "Brak adaptera Bluetooth USB.": "Geen USB Bluetooth-adapter gedetecteerd.",
    "Wybierz głośnik.": "Selecteer een luidspreker.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Geen luidspreker gevonden. Schakel de koppelingsmodus in.",
    "Wybrano Bluetooth.": "Bluetooth-uitgang geselecteerd.",
    "Wybrano USB.": "USB-uitgang geselecteerd.",
    "Operacja Bluetooth nie powiodła się.": "Bluetooth-bewerking is mislukt.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Zet de speaker in de koppelmodus en zoek ernaar.",
    "Wejście audio": "Audio-ingang",
    "Test mikrofonu": "Microfoon testen",
    "Automatycznie": "Automatisch",
    "Odłączono": "Losgekoppeld",
    "Inna aplikacja używa mikrofonu.": "Een andere toepassing gebruikt de microfoon."
  },
  "pl-PL": {
    "Urządzenia audio": "Urządzenia audio",
    "Wygląd": "Wygląd",
    "Wyjście audio": "Wyjście audio",
    "AutoConnect": "Łącz automatycznie",
    "Szukanie plików WAV i MP3…": "Szukanie plików WAV i MP3…",
    "Anulowanie…": "Anulowanie…",
    "Nie wykryto pendrive’a.": "Nie wykryto pendrive’a.",
    "Odczyt pendrive’a nie powiódł się.": "Odczyt pendrive’a nie powiódł się.",
    "Anulowano.": "Anulowano.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Brak plików WAV i MP3 w katalogu głównym.",
    "Można wyjąć pendrive.": "Można wyjąć pendrive.",
    "Nie można uruchomić importu USB.": "Nie można uruchomić importu USB.",
    "Dodano": "Dodano",
    "duplikaty": "duplikaty",
    "błędy": "błędy",
    "Błąd importu": "Błąd importu",
    "Moje dźwięki": "Moje dźwięki",
    "Pliki WAV i MP3": "Pliki WAV i MP3",
    "Dodaj dźwięki": "Dodaj dźwięki",
    "Importuj z USB": "Importuj z USB",
    "Import z USB": "Import z USB",
    "Anuluj": "Anuluj",
    "Klawiatura": "Klawiatura",
    "Kontroler": "Kontroler",
    "Wskaźnik": "Wskaźnik",
    "Dźwięki drukarki": "Dźwięki drukarki",
    "Głośność": "Głośność",
    "Radio internetowe": "Radio internetowe",
    "Stacja": "Stacja",
    "Głośność radia": "Głośność radia",
    "Odtwórz": "Odtwórz",
    "Zatrzymaj radio": "Zatrzymaj radio",
    "Dodaj do ulubionych": "Dodaj do ulubionych",
    "Nazwa stacji": "Nazwa stacji",
    "Szukaj": "Szukaj",
    "Kraje": "Kraje",
    "Ulubione": "Ulubione",
    "Wstecz": "Wstecz",
    "Dalej": "Dalej",
    "Wyłączony": "Wyłączony",
    "Wznosząca": "Wznosząca",
    "Fanfara": "Fanfara",
    "Podwójny ton": "Podwójny ton",
    "Alarm": "Alarm",
    "Start": "Start",
    "Zakończenie": "Zakończenie",
    "Pauza": "Pauza",
    "Błąd": "Błąd",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Usługa audio nie odpowiada lub odrzuciła polecenie.",
    "Stop": "Stop",
    "Odsłuch": "Odsłuch",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Brak głośnika USB Audio Class. Podłącz głośnik do U1.",
    "Błąd odtwarzania": "Błąd odtwarzania",
    "Radio gra": "Radio gra",
    "Łączenie ze stacją…": "Łączenie ze stacją…",
    "Głośnik USB gotowy": "Głośnik USB gotowy",
    "Usuń z ulubionych": "Usuń z ulubionych",
    "Graj": "Graj",
    "Pobieranie katalogu…": "Pobieranie katalogu…",
    "Brak stacji na tej stronie.": "Brak stacji na tej stronie.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Nie udało się pobrać katalogu. Spróbuj ponownie.",
    "Touchpad": "Touchpad",
    "Język": "Język",
    "Paruj Bluetooth": "Paruj Bluetooth",
    "Głośnik Bluetooth": "Głośnik Bluetooth",
    "Połącz i użyj": "Połącz i użyj",
    "Użyj USB": "Użyj USB",
    "Zamknij": "Zamknij",
    "Szukanie głośników Bluetooth…": "Szukanie głośników Bluetooth…",
    "Łączenie…": "Łączenie…",
    "Brak adaptera Bluetooth USB.": "Brak adaptera Bluetooth USB.",
    "Wybierz głośnik.": "Wybierz głośnik.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Nie znaleziono głośnika. Włącz tryb parowania.",
    "Wybrano Bluetooth.": "Wybrano Bluetooth.",
    "Wybrano USB.": "Wybrano USB.",
    "Operacja Bluetooth nie powiodła się.": "Operacja Bluetooth nie powiodła się.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Włącz tryb parowania głośnika i wyszukaj go.",
    "Wejście audio": "Wejście audio",
    "Test mikrofonu": "Test mikrofonu",
    "Automatycznie": "Automatycznie",
    "Odłączono": "Odłączono",
    "Inna aplikacja używa mikrofonu.": "Inna aplikacja używa mikrofonu."
  },
  "pt-BR": {
    "Urządzenia audio": "Dispositivos de áudio",
    "Wygląd": "Aparência",
    "Wyjście audio": "Saída de áudio",
    "AutoConnect": "Conectar automaticamente",
    "Szukanie plików WAV i MP3…": "Procurando por arquivos WAV e MP3…",
    "Anulowanie…": "Cancelando…",
    "Nie wykryto pendrive’a.": "Unidade USB não detectada.",
    "Odczyt pendrive’a nie powiódł się.": "Não foi possível ler a unidade USB.",
    "Anulowano.": "Cancelado.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Nenhum arquivo WAV ou MP3 na pasta raiz.",
    "Można wyjąć pendrive.": "Você pode remover a unidade USB.",
    "Nie można uruchomić importu USB.": "Não foi possível iniciar a importação USB.",
    "Dodano": "Adicionado",
    "duplikaty": "duplicatas",
    "błędy": "erros",
    "Błąd importu": "Falha na importação",
    "Moje dźwięki": "Meus sons",
    "Pliki WAV i MP3": "Arquivos WAV e MP3",
    "Dodaj dźwięki": "Adicionar sons",
    "Importuj z USB": "Importar de USB",
    "Import z USB": "Importação USB",
    "Anuluj": "Cancelar",
    "Klawiatura": "Teclado",
    "Kontroler": "Controlador",
    "Wskaźnik": "Ponteiro",
    "Dźwięki drukarki": "Sons de impressora",
    "Głośność": "Volume",
    "Radio internetowe": "Rádio na Internet",
    "Stacja": "Estação",
    "Głośność radia": "Volume do rádio",
    "Odtwórz": "Jogar",
    "Zatrzymaj radio": "Pare o rádio",
    "Dodaj do ulubionych": "Adicionar aos favoritos",
    "Nazwa stacji": "Nome da estação",
    "Szukaj": "Pesquisar",
    "Kraje": "Países",
    "Ulubione": "Favoritos",
    "Wstecz": "Anterior",
    "Dalej": "Avançar",
    "Wyłączony": "Desligado",
    "Wznosząca": "Ascendente",
    "Fanfara": "Fanfarra",
    "Podwójny ton": "Tom duplo",
    "Alarm": "Alarme",
    "Start": "Início da impressão",
    "Zakończenie": "Impressão concluída",
    "Pauza": "Pausa",
    "Błąd": "Erro",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Serviço de áudio indisponível ou comando rejeitado.",
    "Stop": "Pare",
    "Odsłuch": "Visualização",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Alto-falante USB Audio Class não detectado. Conecte um alto-falante ao U1.",
    "Błąd odtwarzania": "Erro de reprodução",
    "Radio gra": "Rádio tocando",
    "Łączenie ze stacją…": "Conectando à estação…",
    "Głośnik USB gotowy": "Alto-falante USB pronto",
    "Usuń z ulubionych": "Remover dos favoritos",
    "Graj": "Jogar",
    "Pobieranie katalogu…": "Carregando catálogo…",
    "Brak stacji na tej stronie.": "Não há estações nesta página.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Não foi possível carregar o catálogo. Tente novamente.",
    "Touchpad": "Touchpad",
    "Język": "Idioma",
    "Paruj Bluetooth": "Emparelhar Bluetooth",
    "Głośnik Bluetooth": "Alto-falante Bluetooth",
    "Połącz i użyj": "Conecte e use",
    "Użyj USB": "Usar USB",
    "Zamknij": "Fechar",
    "Szukanie głośników Bluetooth…": "Procurando alto-falantes Bluetooth…",
    "Łączenie…": "Conectando…",
    "Brak adaptera Bluetooth USB.": "Nenhum adaptador USB Bluetooth detectado.",
    "Wybierz głośnik.": "Selecione um alto-falante.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Nenhum alto-falante encontrado. Ative o modo de emparelhamento.",
    "Wybrano Bluetooth.": "Saída Bluetooth selecionada.",
    "Wybrano USB.": "Saída USB selecionada.",
    "Operacja Bluetooth nie powiodła się.": "A operação do Bluetooth falhou.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Coloque o alto-falante no modo de emparelhamento e procure-o.",
    "Wejście audio": "Entrada de áudio",
    "Test mikrofonu": "Testar microfone",
    "Automatycznie": "Automático",
    "Odłączono": "Desconectado",
    "Inna aplikacja używa mikrofonu.": "Outro aplicativo está usando o microfone."
  },
  "pt-PT": {
    "Urządzenia audio": "Dispositivos de áudio",
    "Wygląd": "Aparência",
    "Wyjście audio": "Saída de áudio",
    "AutoConnect": "Ligar automaticamente",
    "Szukanie plików WAV i MP3…": "Procurando ficheiros WAV e MP3…",
    "Anulowanie…": "Cancelando…",
    "Nie wykryto pendrive’a.": "Unidade USB não detetada.",
    "Odczyt pendrive’a nie powiódł się.": "Não foi possível ler a unidade USB.",
    "Anulowano.": "Cancelado.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Sem ficheiro WAV ou MP3 na pasta raiz.",
    "Można wyjąć pendrive.": "Pode remover a unidade USB.",
    "Nie można uruchomić importu USB.": "Não foi possível iniciar a importação USB.",
    "Dodano": "Adicionado",
    "duplikaty": "duplicatas",
    "błędy": "erros",
    "Błąd importu": "Falha na importação",
    "Moje dźwięki": "Os meus sons",
    "Pliki WAV i MP3": "Ficheiros WAV e MP3",
    "Dodaj dźwięki": "Adicionar sons",
    "Importuj z USB": "Importar de USB",
    "Import z USB": "Importação USB",
    "Anuluj": "Cancelar",
    "Klawiatura": "Teclado",
    "Kontroler": "Controlador",
    "Wskaźnik": "Ponteiro",
    "Dźwięki drukarki": "Sons de impressora",
    "Głośność": "Volume",
    "Radio internetowe": "Rádio na Internet",
    "Stacja": "Estação",
    "Głośność radia": "Volume do rádio",
    "Odtwórz": "Jogar",
    "Zatrzymaj radio": "Pare o rádio",
    "Dodaj do ulubionych": "Adicionar aos favoritos",
    "Nazwa stacji": "Nome da estação",
    "Szukaj": "Pesquisar",
    "Kraje": "Países",
    "Ulubione": "Favoritos",
    "Wstecz": "Anterior",
    "Dalej": "Avançar",
    "Wyłączony": "Desligado",
    "Wznosząca": "Ascendente",
    "Fanfara": "Fanfarra",
    "Podwójny ton": "Tom duplo",
    "Alarm": "Alarme",
    "Start": "Início da impressão",
    "Zakończenie": "Impressão concluída",
    "Pauza": "Pausa",
    "Błąd": "Erro",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Serviço de áudio indisponível ou comando rejeitado.",
    "Stop": "Pare",
    "Odsłuch": "Visualização",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Altifalante USB Audio Class não detetado. Ligue um altifalante ao U1.",
    "Błąd odtwarzania": "Erro de reprodução",
    "Radio gra": "Rádio a tocar",
    "Łączenie ze stacją…": "Ligar à estação…",
    "Głośnik USB gotowy": "Altifalante USB pronto",
    "Usuń z ulubionych": "Remover dos favoritos",
    "Graj": "Jogar",
    "Pobieranie katalogu…": "Carregando catálogo…",
    "Brak stacji na tej stronie.": "Não existem estações nesta página.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Não foi possível carregar o catálogo. Tente novamente.",
    "Touchpad": "Touchpad",
    "Język": "Idioma",
    "Paruj Bluetooth": "Emparelhar Bluetooth",
    "Głośnik Bluetooth": "Altifalante Bluetooth",
    "Połącz i użyj": "Ligue e use",
    "Użyj USB": "Usar USB",
    "Zamknij": "Fechar",
    "Szukanie głośników Bluetooth…": "Procura colunas Bluetooth…",
    "Łączenie…": "Conectando…",
    "Brak adaptera Bluetooth USB.": "Nenhum adaptador USB Bluetooth detetado.",
    "Wybierz głośnik.": "Selecione um altifalante.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Nenhum altifalante encontrado. Ative o modo de emparelhamento.",
    "Wybrano Bluetooth.": "Saída Bluetooth selecionada.",
    "Wybrano USB.": "Saída USB selecionada.",
    "Operacja Bluetooth nie powiodła się.": "A operação Bluetooth falhou.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Coloque o altifalante no modo de emparelhamento e procure-o.",
    "Wejście audio": "Entrada de áudio",
    "Test mikrofonu": "Testar microfone",
    "Automatycznie": "Automático",
    "Odłączono": "Desligado",
    "Inna aplikacja używa mikrofonu.": "Outra aplicação está a utilizar o microfone."
  },
  "ro-RO": {
    "Urządzenia audio": "Dispozitive audio",
    "Wygląd": "Aspect",
    "Wyjście audio": "Ieșire audio",
    "AutoConnect": "Conectare automată",
    "Szukanie plików WAV i MP3…": "Se caută fișiere WAV și MP3...",
    "Anulowanie…": "Se anulează…",
    "Nie wykryto pendrive’a.": "Unitatea USB nu a fost detectată.",
    "Odczyt pendrive’a nie powiódł się.": "Nu s-a putut citi unitatea USB.",
    "Anulowano.": "Anulat.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Nu există fișiere WAV sau MP3 în folderul rădăcină.",
    "Można wyjąć pendrive.": "Puteți scoate unitatea USB.",
    "Nie można uruchomić importu USB.": "Nu s-a putut porni importul USB.",
    "Dodano": "Adăugat",
    "duplikaty": "duplicate",
    "błędy": "erori",
    "Błąd importu": "Importul nu a reușit",
    "Moje dźwięki": "Sunetele mele",
    "Pliki WAV i MP3": "Fișiere WAV și MP3",
    "Dodaj dźwięki": "Adăugați sunete",
    "Importuj z USB": "Import de pe USB",
    "Import z USB": "Import USB",
    "Anuluj": "Anulează",
    "Klawiatura": "Tastatura",
    "Kontroler": "Controler",
    "Wskaźnik": "Indicator",
    "Dźwięki drukarki": "Sunete de imprimantă",
    "Głośność": "Volumul",
    "Radio internetowe": "Radio prin internet",
    "Stacja": "Gara",
    "Głośność radia": "Volumul radioului",
    "Odtwórz": "Joacă",
    "Zatrzymaj radio": "Opriți radioul",
    "Dodaj do ulubionych": "Adăugați la favorite",
    "Nazwa stacji": "Numele stației",
    "Szukaj": "Caută",
    "Kraje": "Țări",
    "Ulubione": "Favorite",
    "Wstecz": "Anterior",
    "Dalej": "Următorul",
    "Wyłączony": "Oprit",
    "Wznosząca": "Crescatoare",
    "Fanfara": "Fanfară",
    "Podwójny ton": "Ton dublu",
    "Alarm": "Alarmă",
    "Start": "Începe imprimarea",
    "Zakończenie": "Imprimare finalizată",
    "Pauza": "Pauză",
    "Błąd": "Eroare",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Serviciu audio indisponibil sau comandă respinsă.",
    "Stop": "Opreste-te",
    "Odsłuch": "Previzualizare",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Difuzorul USB Audio Class nu a fost detectat. Conectați un difuzor la U1.",
    "Błąd odtwarzania": "Eroare de redare",
    "Radio gra": "Redare radio",
    "Łączenie ze stacją…": "Se conectează la stație...",
    "Głośnik USB gotowy": "Difuzor USB gata",
    "Usuń z ulubionych": "Eliminați din favorite",
    "Graj": "Joacă",
    "Pobieranie katalogu…": "Se încarcă catalogul...",
    "Brak stacji na tej stronie.": "Nu există posturi pe această pagină.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Catalogul nu a putut fi încărcat. Încearcă din nou.",
    "Touchpad": "Touchpad",
    "Język": "Limba",
    "Paruj Bluetooth": "Asociați Bluetooth",
    "Głośnik Bluetooth": "Difuzor Bluetooth",
    "Połącz i użyj": "Conectați-vă și utilizați",
    "Użyj USB": "Utilizați USB",
    "Zamknij": "Închide",
    "Szukanie głośników Bluetooth…": "Se caută difuzoare Bluetooth...",
    "Łączenie…": "Se conectează…",
    "Brak adaptera Bluetooth USB.": "Nu a fost detectat niciun adaptor USB Bluetooth.",
    "Wybierz głośnik.": "Selectați un difuzor.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Nu a fost găsit niciun difuzor. Activați modul de asociere.",
    "Wybrano Bluetooth.": "Ieșire Bluetooth selectată.",
    "Wybrano USB.": "Ieșire USB selectată.",
    "Operacja Bluetooth nie powiodła się.": "Funcționarea Bluetooth a eșuat.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Puneți difuzorul în modul de asociere și căutați-l.",
    "Wejście audio": "Intrare audio",
    "Test mikrofonu": "Testează microfonul",
    "Automatycznie": "Automat",
    "Odłączono": "Deconectat",
    "Inna aplikacja używa mikrofonu.": "O altă aplicație folosește microfonul."
  },
  "ru-RU": {
    "Urządzenia audio": "Аудиоустройства",
    "Wygląd": "Оформление",
    "Wyjście audio": "Аудиовыход",
    "AutoConnect": "Автоподключение",
    "Szukanie plików WAV i MP3…": "Ищем файлы WAV и MP3…",
    "Anulowanie…": "Отмена…",
    "Nie wykryto pendrive’a.": "USB-накопитель не обнаружен.",
    "Odczyt pendrive’a nie powiódł się.": "Не удалось прочитать USB-накопитель.",
    "Anulowano.": "Отменено.",
    "Brak plików WAV i MP3 w katalogu głównym.": "В корневой папке нет файлов WAV или MP3.",
    "Można wyjąć pendrive.": "Вы можете удалить USB-накопитель.",
    "Nie można uruchomić importu USB.": "Не удалось начать импорт USB.",
    "Dodano": "Добавлено",
    "duplikaty": "дубликаты",
    "błędy": "ошибки",
    "Błąd importu": "Импорт не удался",
    "Moje dźwięki": "Мои звуки",
    "Pliki WAV i MP3": "Файлы WAV и MP3",
    "Dodaj dźwięki": "Добавить звуки",
    "Importuj z USB": "Импорт с USB",
    "Import z USB": "USB-импорт",
    "Anuluj": "Отмена",
    "Klawiatura": "Клавиатура",
    "Kontroler": "Контроллер",
    "Wskaźnik": "Указатель",
    "Dźwięki drukarki": "Звуки принтера",
    "Głośność": "Объем",
    "Radio internetowe": "Интернет-радио",
    "Stacja": "Станция",
    "Głośność radia": "Громкость радио",
    "Odtwórz": "Играть",
    "Zatrzymaj radio": "Остановить радио",
    "Dodaj do ulubionych": "Добавить в избранное",
    "Nazwa stacji": "Название станции",
    "Szukaj": "Поиск",
    "Kraje": "Страны",
    "Ulubione": "Избранное",
    "Wstecz": "Предыдущий",
    "Dalej": "Далее",
    "Wyłączony": "Выкл.",
    "Wznosząca": "восходящий",
    "Fanfara": "Фанфары",
    "Podwójny ton": "Двойной тон",
    "Alarm": "Сигнализация",
    "Start": "Начало печати",
    "Zakończenie": "Печать завершена",
    "Pauza": "Пауза",
    "Błąd": "Ошибка",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Аудиосервис недоступен или команда отклонена.",
    "Stop": "Стоп",
    "Odsłuch": "Предварительный просмотр",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Динамик USB Audio Class не обнаружен. Подключите динамик к U1.",
    "Błąd odtwarzania": "Ошибка воспроизведения",
    "Radio gra": "Радио играет",
    "Łączenie ze stacją…": "Подключение к станции…",
    "Głośnik USB gotowy": "USB-динамик готов",
    "Usuń z ulubionych": "Удалить из избранного",
    "Graj": "Играть",
    "Pobieranie katalogu…": "Загрузка каталога…",
    "Brak stacji na tej stronie.": "На этой странице нет станций.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Не удалось загрузить каталог. Попробуйте еще раз.",
    "Touchpad": "Тачпад",
    "Język": "Язык",
    "Paruj Bluetooth": "Подключить Bluetooth",
    "Głośnik Bluetooth": "Bluetooth-динамик",
    "Połącz i użyj": "Подключайтесь и пользуйтесь",
    "Użyj USB": "Используйте USB",
    "Zamknij": "Закрыть",
    "Szukanie głośników Bluetooth…": "Поиск динамиков Bluetooth…",
    "Łączenie…": "Подключение…",
    "Brak adaptera Bluetooth USB.": "USB-адаптер Bluetooth не обнаружен.",
    "Wybierz głośnik.": "Выберите динамик.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Динамик не найден. Включите режим сопряжения.",
    "Wybrano Bluetooth.": "Выбран выход Bluetooth.",
    "Wybrano USB.": "Выбран выход USB.",
    "Operacja Bluetooth nie powiodła się.": "Операция Bluetooth не удалась.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Переведите динамик в режим сопряжения и найдите его.",
    "Wejście audio": "Аудиовход",
    "Test mikrofonu": "Проверить микрофон",
    "Automatycznie": "Автоматически",
    "Odłączono": "Отключено",
    "Inna aplikacja używa mikrofonu.": "Микрофон используется другим приложением."
  },
  "sk-SK": {
    "Urządzenia audio": "Zvukové zariadenia",
    "Wygląd": "Vzhľad",
    "Wyjście audio": "Zvukový výstup",
    "AutoConnect": "Pripojiť automaticky",
    "Szukanie plików WAV i MP3…": "Hľadajú sa súbory WAV a MP3...",
    "Anulowanie…": "Prebieha rušenie…",
    "Nie wykryto pendrive’a.": "USB disk nebol rozpoznaný.",
    "Odczyt pendrive’a nie powiódł się.": "Nepodarilo sa prečítať jednotku USB.",
    "Anulowano.": "Zrušené.",
    "Brak plików WAV i MP3 w katalogu głównym.": "V koreňovom priečinku nie sú žiadne súbory WAV alebo MP3.",
    "Można wyjąć pendrive.": "Jednotku USB môžete odstrániť.",
    "Nie można uruchomić importu USB.": "Nepodarilo sa spustiť import USB.",
    "Dodano": "Pridané",
    "duplikaty": "duplikáty",
    "błędy": "chyby",
    "Błąd importu": "Import zlyhal",
    "Moje dźwięki": "Moje zvuky",
    "Pliki WAV i MP3": "WAV a MP3 súbory",
    "Dodaj dźwięki": "Pridajte zvuky",
    "Importuj z USB": "Import z USB",
    "Import z USB": "USB import",
    "Anuluj": "Zrušiť",
    "Klawiatura": "Klávesnica",
    "Kontroler": "Ovládač",
    "Wskaźnik": "Ukazovateľ",
    "Dźwięki drukarki": "Zvuky tlačiarne",
    "Głośność": "Objem",
    "Radio internetowe": "Internetové rádio",
    "Stacja": "Stanica",
    "Głośność radia": "Hlasitosť rádia",
    "Odtwórz": "Hrať",
    "Zatrzymaj radio": "Zastavte rádio",
    "Dodaj do ulubionych": "Pridať k obľúbeným",
    "Nazwa stacji": "Názov stanice",
    "Szukaj": "Hľadať",
    "Kraje": "krajiny",
    "Ulubione": "Obľúbené",
    "Wstecz": "Predchádzajúce",
    "Dalej": "Ďalej",
    "Wyłączony": "Vypnuté",
    "Wznosząca": "Vzostupne",
    "Fanfara": "Fanfáry",
    "Podwójny ton": "Dvojitý tón",
    "Alarm": "Alarm",
    "Start": "Začiatok tlače",
    "Zakończenie": "Tlač dokončená",
    "Pauza": "Pauza",
    "Błąd": "Chyba",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Zvuková služba je nedostupná alebo príkaz bol odmietnutý.",
    "Stop": "Stop",
    "Odsłuch": "Ukážka",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Reproduktor USB Audio Class nebol rozpoznaný. Pripojte reproduktor k U1.",
    "Błąd odtwarzania": "Chyba prehrávania",
    "Radio gra": "Rádio hrá",
    "Łączenie ze stacją…": "Pripája sa k stanici…",
    "Głośnik USB gotowy": "USB reproduktor pripravený",
    "Usuń z ulubionych": "Odstrániť z obľúbených",
    "Graj": "Hrať",
    "Pobieranie katalogu…": "Načítava sa katalóg…",
    "Brak stacji na tej stronie.": "Na tejto stránke nie sú žiadne stanice.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Nepodarilo sa načítať katalóg. Skúste to znova.",
    "Touchpad": "Touchpad",
    "Język": "Jazyk",
    "Paruj Bluetooth": "Spárujte Bluetooth",
    "Głośnik Bluetooth": "Bluetooth reproduktor",
    "Połącz i użyj": "Pripojte a používajte",
    "Użyj USB": "Použite USB",
    "Zamknij": "Zavrieť",
    "Szukanie głośników Bluetooth…": "Hľadajú sa reproduktory Bluetooth…",
    "Łączenie…": "Pripája sa…",
    "Brak adaptera Bluetooth USB.": "Nenašiel sa žiadny USB Bluetooth adaptér.",
    "Wybierz głośnik.": "Vyberte reproduktor.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Nenašiel sa žiadny reproduktor. Povoliť režim párovania.",
    "Wybrano Bluetooth.": "Zvolený výstup Bluetooth.",
    "Wybrano USB.": "Zvolený výstup USB.",
    "Operacja Bluetooth nie powiodła się.": "Operácia Bluetooth zlyhala.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Prepnite reproduktor do režimu párovania a vyhľadajte ho.",
    "Wejście audio": "Zvukový vstup",
    "Test mikrofonu": "Test mikrofónu",
    "Automatycznie": "Automaticky",
    "Odłączono": "Odpojené",
    "Inna aplikacja używa mikrofonu.": "Mikrofón používa iná aplikácia."
  },
  "sv-SE": {
    "Urządzenia audio": "Ljudenheter",
    "Wygląd": "Utseende",
    "Wyjście audio": "Ljudutgång",
    "AutoConnect": "Anslut automatiskt",
    "Szukanie plików WAV i MP3…": "Letar efter WAV- och MP3-filer...",
    "Anulowanie…": "Avbryter...",
    "Nie wykryto pendrive’a.": "USB-enhet upptäcktes inte.",
    "Odczyt pendrive’a nie powiódł się.": "Kunde inte läsa USB-enheten.",
    "Anulowano.": "Avbruten.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Inga WAV- eller MP3-filer i rotmappen.",
    "Można wyjąć pendrive.": "Du kan ta bort USB-enheten.",
    "Nie można uruchomić importu USB.": "Det gick inte att starta USB-import.",
    "Dodano": "Tillagd",
    "duplikaty": "dubbletter",
    "błędy": "fel",
    "Błąd importu": "Importen misslyckades",
    "Moje dźwięki": "Mina ljud",
    "Pliki WAV i MP3": "WAV- och MP3-filer",
    "Dodaj dźwięki": "Lägg till ljud",
    "Importuj z USB": "Importera från USB",
    "Import z USB": "USB-import",
    "Anuluj": "Avbryt",
    "Klawiatura": "Tangentbord",
    "Kontroler": "Styrenhet",
    "Wskaźnik": "Pekare",
    "Dźwięki drukarki": "Skrivaren låter",
    "Głośność": "Volym",
    "Radio internetowe": "Internetradio",
    "Stacja": "Station",
    "Głośność radia": "Radiovolym",
    "Odtwórz": "Spela",
    "Zatrzymaj radio": "Stoppa radion",
    "Dodaj do ulubionych": "Lägg till i favoriter",
    "Nazwa stacji": "Stationens namn",
    "Szukaj": "Sök",
    "Kraje": "Länder",
    "Ulubione": "Favoriter",
    "Wstecz": "Föregående",
    "Dalej": "Nästa",
    "Wyłączony": "Av",
    "Wznosząca": "Stigande",
    "Fanfara": "Fanfar",
    "Podwójny ton": "Dubbel ton",
    "Alarm": "Larm",
    "Start": "Utskriftsstart",
    "Zakończenie": "Utskriften är klar",
    "Pauza": "Pausa",
    "Błąd": "Fel",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Ljudtjänsten är inte tillgänglig eller kommandot avvisats.",
    "Stop": "Sluta",
    "Odsłuch": "Förhandsgranska",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "USB Audio Class-högtalare hittades inte. Anslut en högtalare till U1.",
    "Błąd odtwarzania": "Uppspelningsfel",
    "Radio gra": "Radio spelar",
    "Łączenie ze stacją…": "Ansluter till stationen...",
    "Głośnik USB gotowy": "USB-högtalare klar",
    "Usuń z ulubionych": "Ta bort från favoriter",
    "Graj": "Spela",
    "Pobieranie katalogu…": "Laddar katalog...",
    "Brak stacji na tej stronie.": "Inga stationer på denna sida.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Det gick inte att ladda katalogen. Försök igen.",
    "Touchpad": "Pekplatta",
    "Język": "Språk",
    "Paruj Bluetooth": "Koppla ihop Bluetooth",
    "Głośnik Bluetooth": "Bluetooth-högtalare",
    "Połącz i użyj": "Anslut och använd",
    "Użyj USB": "Använd USB",
    "Zamknij": "Stäng",
    "Szukanie głośników Bluetooth…": "Söker efter Bluetooth-högtalare...",
    "Łączenie…": "Ansluter...",
    "Brak adaptera Bluetooth USB.": "Ingen USB Bluetooth-adapter upptäcktes.",
    "Wybierz głośnik.": "Välj en högtalare.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Ingen högtalare hittades. Aktivera ihopparningsläge.",
    "Wybrano Bluetooth.": "Bluetooth-utgång vald.",
    "Wybrano USB.": "USB-utgång vald.",
    "Operacja Bluetooth nie powiodła się.": "Bluetooth-åtgärden misslyckades.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Sätt högtalaren i parningsläge och sök efter den.",
    "Wejście audio": "Ljudingång",
    "Test mikrofonu": "Testa mikrofon",
    "Automatycznie": "Automatiskt",
    "Odłączono": "Frånkopplad",
    "Inna aplikacja używa mikrofonu.": "En annan app använder mikrofonen."
  },
  "tr-TR": {
    "Urządzenia audio": "Ses aygıtları",
    "Wygląd": "Görünüm",
    "Wyjście audio": "Ses çıkışı",
    "AutoConnect": "Otomatik bağlan",
    "Szukanie plików WAV i MP3…": "WAV ve MP3 dosyaları aranıyor…",
    "Anulowanie…": "İptal ediliyor…",
    "Nie wykryto pendrive’a.": "USB sürücüsü algılanmadı.",
    "Odczyt pendrive’a nie powiódł się.": "USB sürücüsü okunamadı.",
    "Anulowano.": "İptal edildi.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Kök klasörde WAV veya MP3 dosyası yok.",
    "Można wyjąć pendrive.": "USB sürücüyü çıkarabilirsiniz.",
    "Nie można uruchomić importu USB.": "USB'den içe aktarma başlatılamadı.",
    "Dodano": "Eklendi",
    "duplikaty": "kopyalar",
    "błędy": "hatalar",
    "Błąd importu": "İçe aktarma başarısız oldu",
    "Moje dźwięki": "Seslerim",
    "Pliki WAV i MP3": "WAV ve MP3 dosyaları",
    "Dodaj dźwięki": "Ses ekle",
    "Importuj z USB": "USB'den içe aktar",
    "Import z USB": "USB'den içe aktarma",
    "Anuluj": "İptal",
    "Klawiatura": "Klavye",
    "Kontroler": "Denetleyici",
    "Wskaźnik": "İşaretçi",
    "Dźwięki drukarki": "Yazıcı sesleri",
    "Głośność": "Hacim",
    "Radio internetowe": "İnternet radyosu",
    "Stacja": "İstasyon",
    "Głośność radia": "Radyo ses seviyesi",
    "Odtwórz": "Oynat",
    "Zatrzymaj radio": "Radyoyu durdur",
    "Dodaj do ulubionych": "Favorilere ekle",
    "Nazwa stacji": "İstasyon adı",
    "Szukaj": "Ara",
    "Kraje": "Ülkeler",
    "Ulubione": "Favoriler",
    "Wstecz": "Önceki",
    "Dalej": "İleri",
    "Wyłączony": "Kapalı",
    "Wznosząca": "Artan",
    "Fanfara": "Tantana",
    "Podwójny ton": "Çift ton",
    "Alarm": "Alarm",
    "Start": "Yazdırma başlangıcı",
    "Zakończenie": "Yazdırma tamamlandı",
    "Pauza": "Duraklat",
    "Błąd": "Hata",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Ses hizmeti kullanılamıyor veya komut reddedildi.",
    "Stop": "Durdur",
    "Odsłuch": "Önizleme",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "USB Ses Sınıfı hoparlörü algılanmadı. U1'e bir hoparlör bağlayın.",
    "Błąd odtwarzania": "Oynatma hatası",
    "Radio gra": "Radyo çalıyor",
    "Łączenie ze stacją…": "İstasyona bağlanılıyor…",
    "Głośnik USB gotowy": "USB hoparlör hazır",
    "Usuń z ulubionych": "Favorilerden kaldır",
    "Graj": "Oynat",
    "Pobieranie katalogu…": "Katalog yükleniyor…",
    "Brak stacji na tej stronie.": "Bu sayfada istasyon yok.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Katalog yüklenemedi. Tekrar deneyin.",
    "Touchpad": "Dokunmatik yüzey",
    "Język": "Dil",
    "Paruj Bluetooth": "Bluetooth'u eşleştir",
    "Głośnik Bluetooth": "Bluetooth hoparlör",
    "Połącz i użyj": "Bağlan ve kullan",
    "Użyj USB": "USB'yi kullan",
    "Zamknij": "Kapat",
    "Szukanie głośników Bluetooth…": "Bluetooth hoparlörler aranıyor…",
    "Łączenie…": "Bağlanıyor…",
    "Brak adaptera Bluetooth USB.": "Hiçbir USB Bluetooth adaptörü algılanmadı.",
    "Wybierz głośnik.": "Bir hoparlör seçin.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Hoparlör bulunamadı. Eşleştirme modunu etkinleştirin.",
    "Wybrano Bluetooth.": "Bluetooth çıkışı seçildi.",
    "Wybrano USB.": "USB çıkışı seçildi.",
    "Operacja Bluetooth nie powiodła się.": "Bluetooth işlemi başarısız oldu.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Hoparlörü eşleştirme moduna getirin ve arayın.",
    "Wejście audio": "Ses girişi",
    "Test mikrofonu": "Mikrofonu test et",
    "Automatycznie": "Otomatik",
    "Odłączono": "Bağlantı kesildi",
    "Inna aplikacja używa mikrofonu.": "Mikrofon başka bir uygulama tarafından kullanılıyor."
  },
  "uk-UA": {
    "Urządzenia audio": "Аудіопристрої",
    "Wygląd": "Вигляд",
    "Wyjście audio": "Аудіовихід",
    "AutoConnect": "Автопідключення",
    "Szukanie plików WAV i MP3…": "Пошук файлів WAV і MP3…",
    "Anulowanie…": "Скасування…",
    "Nie wykryto pendrive’a.": "USB-накопичувач не виявлено.",
    "Odczyt pendrive’a nie powiódł się.": "Не вдалося прочитати USB-накопичувач.",
    "Anulowano.": "Скасовано.",
    "Brak plików WAV i MP3 w katalogu głównym.": "У кореневій папці немає файлів WAV або MP3.",
    "Można wyjąć pendrive.": "Ви можете вийняти USB-накопичувач.",
    "Nie można uruchomić importu USB.": "Не вдалося розпочати імпорт USB.",
    "Dodano": "Додано",
    "duplikaty": "дублікатів",
    "błędy": "помилки",
    "Błąd importu": "Помилка імпорту",
    "Moje dźwięki": "Мої звуки",
    "Pliki WAV i MP3": "Файли WAV і MP3",
    "Dodaj dźwięki": "Додайте звуки",
    "Importuj z USB": "Імпортувати з USB",
    "Import z USB": "Імпорт USB",
    "Anuluj": "Скасувати",
    "Klawiatura": "Клавіатура",
    "Kontroler": "Контролер",
    "Wskaźnik": "покажчик",
    "Dźwięki drukarki": "Звуки принтера",
    "Głośność": "Обсяг",
    "Radio internetowe": "Інтернет радіо",
    "Stacja": "Станція",
    "Głośność radia": "Гучність радіо",
    "Odtwórz": "грати",
    "Zatrzymaj radio": "Зупиніть радіо",
    "Dodaj do ulubionych": "Додати в обране",
    "Nazwa stacji": "Назва станції",
    "Szukaj": "Пошук",
    "Kraje": "Країни",
    "Ulubione": "Вибране",
    "Wstecz": "Попередній",
    "Dalej": "Далі",
    "Wyłączony": "Вимкнено",
    "Wznosząca": "Висхідний",
    "Fanfara": "Фанфари",
    "Podwójny ton": "Подвійний тон",
    "Alarm": "сигналізація",
    "Start": "Початок друку",
    "Zakończenie": "Друк завершено",
    "Pauza": "Пауза",
    "Błąd": "Помилка",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Аудіослужба недоступна або команда відхилена.",
    "Stop": "Стоп",
    "Odsłuch": "Попередній перегляд",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Динамік USB Audio Class не виявлено. Підключіть динамік до U1.",
    "Błąd odtwarzania": "Помилка відтворення",
    "Radio gra": "Грає радіо",
    "Łączenie ze stacją…": "Підключення до станції…",
    "Głośnik USB gotowy": "USB колонка готова",
    "Usuń z ulubionych": "Видалити з вибраного",
    "Graj": "грати",
    "Pobieranie katalogu…": "Завантаження каталогу…",
    "Brak stacji na tej stronie.": "На цій сторінці немає станцій.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Не вдалося завантажити каталог. Спробуйте знову.",
    "Touchpad": "Сенсорна панель",
    "Język": "Мова",
    "Paruj Bluetooth": "Підключити Bluetooth",
    "Głośnik Bluetooth": "Bluetooth колонка",
    "Połącz i użyj": "Підключіть і використовуйте",
    "Użyj USB": "Використовуйте USB",
    "Zamknij": "Закрити",
    "Szukanie głośników Bluetooth…": "Пошук динаміків Bluetooth…",
    "Łączenie…": "Підключення…",
    "Brak adaptera Bluetooth USB.": "USB-адаптер Bluetooth не виявлено.",
    "Wybierz głośnik.": "Виберіть динамік.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Динамік не знайдено. Увімкніть режим сполучення.",
    "Wybrano Bluetooth.": "Вибрано вихід Bluetooth.",
    "Wybrano USB.": "Вибрано вихід USB.",
    "Operacja Bluetooth nie powiodła się.": "Помилка операції Bluetooth.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Переведіть динамік у режим сполучення та знайдіть його.",
    "Wejście audio": "Аудіовхід",
    "Test mikrofonu": "Перевірити мікрофон",
    "Automatycznie": "Автоматично",
    "Odłączono": "Від’єднано",
    "Inna aplikacja używa mikrofonu.": "Мікрофон використовує інша програма."
  },
  "vi-VN": {
    "Urządzenia audio": "Thiết bị âm thanh",
    "Wygląd": "Giao diện",
    "Wyjście audio": "Đầu ra âm thanh",
    "AutoConnect": "Tự động kết nối",
    "Szukanie plików WAV i MP3…": "Đang tìm kiếm các tập tin WAV và MP3…",
    "Anulowanie…": "Đang hủy…",
    "Nie wykryto pendrive’a.": "Ổ USB không được phát hiện.",
    "Odczyt pendrive’a nie powiódł się.": "Không thể đọc ổ USB.",
    "Anulowano.": "Đã hủy.",
    "Brak plików WAV i MP3 w katalogu głównym.": "Không có tệp WAV hoặc MP3 trong thư mục gốc.",
    "Można wyjąć pendrive.": "Bạn có thể tháo ổ USB.",
    "Nie można uruchomić importu USB.": "Không thể bắt đầu nhập USB.",
    "Dodano": "Đã thêm",
    "duplikaty": "trùng lặp",
    "błędy": "lỗi",
    "Błąd importu": "Nhập không thành công",
    "Moje dźwięki": "Âm thanh của tôi",
    "Pliki WAV i MP3": "Tệp WAV và MP3",
    "Dodaj dźwięki": "Thêm âm thanh",
    "Importuj z USB": "Nhập từ USB",
    "Import z USB": "Nhập USB",
    "Anuluj": "Hủy",
    "Klawiatura": "Bàn phím",
    "Kontroler": "Bộ điều khiển",
    "Wskaźnik": "Con trỏ",
    "Dźwięki drukarki": "Âm thanh máy in",
    "Głośność": "khối lượng",
    "Radio internetowe": "Đài phát thanh Internet",
    "Stacja": "Trạm",
    "Głośność radia": "Âm lượng đài",
    "Odtwórz": "Chơi",
    "Zatrzymaj radio": "Dừng đài",
    "Dodaj do ulubionych": "Thêm vào mục yêu thích",
    "Nazwa stacji": "Tên trạm",
    "Szukaj": "Tìm kiếm",
    "Kraje": "Quốc gia",
    "Ulubione": "Yêu thích",
    "Wstecz": "trước đó",
    "Dalej": "Tiếp theo",
    "Wyłączony": "Tắt",
    "Wznosząca": "Tăng dần",
    "Fanfara": "phô trương",
    "Podwójny ton": "Âm đôi",
    "Alarm": "báo động",
    "Start": "Bắt đầu in",
    "Zakończenie": "In hoàn tất",
    "Pauza": "Tạm dừng",
    "Błąd": "Lỗi",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "Dịch vụ âm thanh không khả dụng hoặc lệnh bị từ chối.",
    "Stop": "Dừng lại",
    "Odsłuch": "Xem trước",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "Không phát hiện thấy loa Lớp Âm thanh USB. Kết nối loa với U1.",
    "Błąd odtwarzania": "Lỗi phát lại",
    "Radio gra": "Đang phát đài",
    "Łączenie ze stacją…": "Đang kết nối với trạm…",
    "Głośnik USB gotowy": "Loa USB đã sẵn sàng",
    "Usuń z ulubionych": "Xóa khỏi mục yêu thích",
    "Graj": "Chơi",
    "Pobieranie katalogu…": "Đang tải danh mục…",
    "Brak stacji na tej stronie.": "Không có trạm trên trang này.",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "Không thể tải danh mục. Hãy thử lại.",
    "Touchpad": "Bàn di chuột",
    "Język": "Ngôn ngữ",
    "Paruj Bluetooth": "Ghép nối Bluetooth",
    "Głośnik Bluetooth": "Loa Bluetooth",
    "Połącz i użyj": "Kết nối và sử dụng",
    "Użyj USB": "Sử dụng USB",
    "Zamknij": "Đóng",
    "Szukanie głośników Bluetooth…": "Đang tìm kiếm loa Bluetooth…",
    "Łączenie…": "Đang kết nối…",
    "Brak adaptera Bluetooth USB.": "Không phát hiện thấy bộ chuyển đổi USB Bluetooth.",
    "Wybierz głośnik.": "Chọn một loa.",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "Không tìm thấy loa. Bật chế độ ghép nối.",
    "Wybrano Bluetooth.": "Đã chọn đầu ra Bluetooth.",
    "Wybrano USB.": "Đã chọn đầu ra USB.",
    "Operacja Bluetooth nie powiodła się.": "Hoạt động Bluetooth không thành công.",
    "Włącz tryb parowania głośnika i wyszukaj go.": "Đặt loa ở chế độ ghép nối và tìm kiếm nó.",
    "Wejście audio": "Đầu vào âm thanh",
    "Test mikrofonu": "Kiểm tra micrô",
    "Automatycznie": "Tự động",
    "Odłączono": "Đã ngắt kết nối",
    "Inna aplikacja używa mikrofonu.": "Một ứng dụng khác đang sử dụng micrô."
  },
  "zh-CN": {
    "Urządzenia audio": "音频设备",
    "Wygląd": "外观",
    "Wyjście audio": "音频输出",
    "AutoConnect": "自动连接",
    "Szukanie plików WAV i MP3…": "正在寻找 WAV 和 MP3 文件...",
    "Anulowanie…": "取消…",
    "Nie wykryto pendrive’a.": "未检测到 USB 驱动器。",
    "Odczyt pendrive’a nie powiódł się.": "无法读取 USB 驱动器。",
    "Anulowano.": "取消。",
    "Brak plików WAV i MP3 w katalogu głównym.": "根文件夹中没有 WAV 或 MP3 文件。",
    "Można wyjąć pendrive.": "您可以移除 USB 驱动器。",
    "Nie można uruchomić importu USB.": "无法启动 USB 导入。",
    "Dodano": "已添加",
    "duplikaty": "重复项",
    "błędy": "错误",
    "Błąd importu": "导入失败",
    "Moje dźwięki": "我的声音",
    "Pliki WAV i MP3": "WAV 和 MP3 文件",
    "Dodaj dźwięki": "添加声音",
    "Importuj z USB": "从 USB 导入",
    "Import z USB": "USB导入",
    "Anuluj": "取消",
    "Klawiatura": "键盘",
    "Kontroler": "控制器",
    "Wskaźnik": "指针",
    "Dźwięki drukarki": "打印机声音",
    "Głośność": "体积",
    "Radio internetowe": "网络广播",
    "Stacja": "车站",
    "Głośność radia": "收音机音量",
    "Odtwórz": "玩",
    "Zatrzymaj radio": "停止广播",
    "Dodaj do ulubionych": "添加到收藏夹",
    "Nazwa stacji": "站名",
    "Szukaj": "搜索",
    "Kraje": "国家",
    "Ulubione": "收藏夹",
    "Wstecz": "上一页",
    "Dalej": "下一步",
    "Wyłączony": "关闭",
    "Wznosząca": "升序",
    "Fanfara": "号角",
    "Podwójny ton": "双音",
    "Alarm": "报警",
    "Start": "打印开始",
    "Zakończenie": "打印完成",
    "Pauza": "暂停",
    "Błąd": "错误",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "音频服务不可用或命令被拒绝。",
    "Stop": "停止",
    "Odsłuch": "预览",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "未检测到 USB 音频类扬声器。将扬声器连接到 U1。",
    "Błąd odtwarzania": "播放错误",
    "Radio gra": "广播播放",
    "Łączenie ze stacją…": "正在连接车站…",
    "Głośnik USB gotowy": "USB 扬声器就绪",
    "Usuń z ulubionych": "从收藏夹中删除",
    "Graj": "玩",
    "Pobieranie katalogu…": "正在加载目录...",
    "Brak stacji na tej stronie.": "此页面上没有电台。",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "无法加载目录。再试一次。",
    "Touchpad": "触摸板",
    "Język": "语言",
    "Paruj Bluetooth": "配对蓝牙",
    "Głośnik Bluetooth": "蓝牙音箱",
    "Połącz i użyj": "连接并使用",
    "Użyj USB": "使用USB",
    "Zamknij": "关闭",
    "Szukanie głośników Bluetooth…": "正在搜索蓝牙扬声器...",
    "Łączenie…": "正在连接…",
    "Brak adaptera Bluetooth USB.": "未检测到 USB 蓝牙适配器。",
    "Wybierz głośnik.": "选择扬声器。",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "未找到扬声器。启用配对模式。",
    "Wybrano Bluetooth.": "已选择蓝牙输出。",
    "Wybrano USB.": "已选择 USB 输出。",
    "Operacja Bluetooth nie powiodła się.": "蓝牙操作失败。",
    "Włącz tryb parowania głośnika i wyszukaj go.": "将扬声器置于配对模式并搜索它。",
    "Wejście audio": "音频输入",
    "Test mikrofonu": "测试麦克风",
    "Automatycznie": "自动",
    "Odłączono": "已断开",
    "Inna aplikacja używa mikrofonu.": "其他应用正在使用麦克风。"
  },
  "zh-TW": {
    "Urządzenia audio": "音訊裝置",
    "Wygląd": "外觀",
    "Wyjście audio": "音訊輸出",
    "AutoConnect": "自動連線",
    "Szukanie plików WAV i MP3…": "正在尋找 WAV 和 MP3 檔案...",
    "Anulowanie…": "取消…",
    "Nie wykryto pendrive’a.": "未偵測到 USB 隨身碟。",
    "Odczyt pendrive’a nie powiódł się.": "無法讀取 USB 隨身碟。",
    "Anulowano.": "取消。",
    "Brak plików WAV i MP3 w katalogu głównym.": "根資料夾中沒有 WAV 或 MP3 檔案。",
    "Można wyjąć pendrive.": "您可以移除 USB 隨身碟。",
    "Nie można uruchomić importu USB.": "無法啟動 USB 導入。",
    "Dodano": "已新增",
    "duplikaty": "重複項",
    "błędy": "錯誤",
    "Błąd importu": "導入失敗",
    "Moje dźwięki": "我的聲音",
    "Pliki WAV i MP3": "WAV 和 MP3 文件",
    "Dodaj dźwięki": "添加聲音",
    "Importuj z USB": "從 USB 匯入",
    "Import z USB": "USB導入",
    "Anuluj": "取消",
    "Klawiatura": "鍵盤",
    "Kontroler": "控制器",
    "Wskaźnik": "指針",
    "Dźwięki drukarki": "印表機聲音",
    "Głośność": "體積",
    "Radio internetowe": "網路廣播",
    "Stacja": "車站",
    "Głośność radia": "收音機音量",
    "Odtwórz": "玩",
    "Zatrzymaj radio": "停止廣播",
    "Dodaj do ulubionych": "加入收藏夾",
    "Nazwa stacji": "站名",
    "Szukaj": "搜尋",
    "Kraje": "國家",
    "Ulubione": "收藏夾",
    "Wstecz": "上一頁",
    "Dalej": "下一步",
    "Wyłączony": "關閉",
    "Wznosząca": "升序",
    "Fanfara": "號角",
    "Podwójny ton": "雙音",
    "Alarm": "報警",
    "Start": "列印開始",
    "Zakończenie": "列印完成",
    "Pauza": "暫停",
    "Błąd": "錯誤",
    "Usługa audio nie odpowiada lub odrzuciła polecenie.": "音訊服務不可用或命令被拒絕。",
    "Stop": "停止",
    "Odsłuch": "預覽",
    "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": "未偵測到 USB 音訊類別揚聲器。將揚聲器連接到 U1。",
    "Błąd odtwarzania": "播放錯誤",
    "Radio gra": "廣播播放",
    "Łączenie ze stacją…": "正在連接車站…",
    "Głośnik USB gotowy": "USB 揚聲器就緒",
    "Usuń z ulubionych": "從收藏夾中刪除",
    "Graj": "玩",
    "Pobieranie katalogu…": "正在載入目錄...",
    "Brak stacji na tej stronie.": "此頁面上沒有電台。",
    "Nie udało się pobrać katalogu. Spróbuj ponownie.": "無法載入目錄。再試一次。",
    "Touchpad": "觸控板",
    "Język": "語言",
    "Paruj Bluetooth": "配對藍牙",
    "Głośnik Bluetooth": "藍牙音箱",
    "Połącz i użyj": "連接並使用",
    "Użyj USB": "使用USB",
    "Zamknij": "關閉",
    "Szukanie głośników Bluetooth…": "正在搜尋藍牙揚聲器...",
    "Łączenie…": "正在連線…",
    "Brak adaptera Bluetooth USB.": "未偵測到 USB 藍牙轉接器。",
    "Wybierz głośnik.": "選擇揚聲器。",
    "Nie znaleziono głośnika. Włącz tryb parowania.": "未找到揚聲器。啟用配對模式。",
    "Wybrano Bluetooth.": "已選擇藍牙輸出。",
    "Wybrano USB.": "已選擇 USB 輸出。",
    "Operacja Bluetooth nie powiodła się.": "藍牙操作失敗。",
    "Włącz tryb parowania głośnika i wyszukaj go.": "將揚聲器置於配對模式並蒐索它。",
    "Wejście audio": "音訊輸入",
    "Test mikrofonu": "測試麥克風",
    "Automatycznie": "自動",
    "Odłączono": "已中斷連線",
    "Inna aplikacja używa mikrofonu.": "其他應用程式正在使用麥克風。"
  }
};
Object.assign(translations['en-GB'],{
  'Brak odtwarzacza na U1.':'Player not installed on U1.',
  'W Spotify wybierz urządzenie U1 Audio, a następnie wklej link do utworu.':'Select U1 Audio in Spotify, then paste a track link.',
  'Wklej link do utworu.':'Paste a track link.'
});
Object.assign(translations['pl-PL'],Object.fromEntries(['Brak odtwarzacza na U1.','W Spotify wybierz urządzenie U1 Audio, a następnie wklej link do utworu.','Wklej link do utworu.'].map(key=>[key,key])));
const supported=Object.keys(languageNames);
function resolveLocale(preference){
  const value=preference.toLowerCase().replace('_','-');
  const exact=supported.find(code=>code.toLowerCase()===value);
  if(exact)return exact;
  if(/^zh-(hant|hk|mo)(-|$)/.test(value))return 'zh-TW';
  if(/^zh(-|$)/.test(value))return 'zh-CN';
  if(/^pt(-|$)/.test(value))return 'pt-PT';
  if(value==='no'||value.startsWith('no-'))return 'nb-NO';
  return supported.find(code=>code.split('-')[0]===value.split('-')[0]);
}
let language=(navigator.languages??[navigator.language]).map(resolveLocale).find(Boolean)??'en-GB';
try{const saved=localStorage.getItem('u1-audio-language');if(saved)language=resolveLocale(saved)??language;}catch{}
const t=key=>translations[language]?.[key]??translations['en-GB'][key]??key;
let uploadStatus=null;
function renderUpload(){
  if(!uploadStatus)return;
  const {file,added,duplicates,errors}=uploadStatus;
  if(file){
    el('soundStatus').textContent=t('Dodaj dźwięki')+' · '+file;
    return;
  }
  const summary=t('Dodano')+': '+added+' · '+t('duplikaty')+': '+duplicates+' · '+t('błędy')+': '+errors.length;
  el('soundStatus').textContent=[summary,...errors.map(name=>t('Błąd importu')+' · '+name)].join('\\n');
}
const messageKeys={};
function message(id,key){messageKeys[id]=key;el(id).textContent=t(key);}
function applyLanguage(){
  renderUpload();
  if(catalogue?.mode==='countries'&&rows.length)results(rows.map(r=>r.country),'countries');
  document.documentElement.lang=language;
  document.documentElement.dir=language==='he-IL'?'rtl':'ltr';
  el('language').value=language;
  el('skin').setAttribute('aria-label',t('Wygląd'));
  el('language').setAttribute('aria-label',t('Język'));
  for(const node of document.querySelectorAll('[data-i18n]'))node.textContent=t(node.dataset.i18n);
  for(const node of document.querySelectorAll('[data-i18n-placeholder]')){
    node.placeholder=t(node.dataset.i18nPlaceholder);node.setAttribute('aria-label',node.placeholder);
  }
  for(const [key,name] of Object.entries(cues)){
    const select=el(key);select.previousElementSibling.textContent=cueText(name);
    select.setAttribute('aria-label',cueText(name));
    for(const option of select.options)if(options[option.value])option.textContent=cueText(options[option.value]);
    previews[key].textContent=t(state?.preview_event===key?'Stop':'Odsłuch');
  }
  window.consoleUI?.translate();
  if(state){render(state);}
  else{el('radio').textContent=t('Odtwórz');el('savePreset').textContent=t('Dodaj do ulubionych');}
  for(const [id,key] of Object.entries(messageKeys))message(id,key);
}

const options={off:'Wyłączony',rise:'Wznosząca',finish:'Fanfara',double:'Podwójny ton',alarm:'Alarm',call:17,drops:18};
const events={start:'Start',complete:'Zakończenie',pause:'Pauza',error:'Błąd'};
const cues={...events,reminder:0,cooled:1};
const cueText=name=>typeof name==='number'
  ?(panelLabels[language]||panelLabels[language.split('-')[0]]||panelLabels.en).workshop.split('|')[name]:t(name);
let state, requests=Promise.resolve(), catalogue, generation=0, rows=[];
const previews={};
let controller, pointer;
const cursor=document.createElement('div');
cursor.id='usbCursor';cursor.hidden=true;cursor.setAttribute('aria-hidden','true');
document.body.append(cursor);
let cursorX, cursorY;
function pointerAction(event){
  if(document.hidden||!document.hasFocus())return;
  const dialog=document.querySelector('dialog[open]')??el('usbDialog');
  const cursorLayer=dialog.open?dialog:document.body;
  if(cursor.parentNode!==cursorLayer)cursorLayer.append(cursor);
  cursorX=Math.max(0,Math.min(innerWidth-1,(cursorX??innerWidth/2)+(event.x??0)));
  cursorY=Math.max(0,Math.min(innerHeight-1,(cursorY??innerHeight/2)+(event.y??0)));
  cursor.style.left=cursorX+'px';cursor.style.top=cursorY+'px';cursor.hidden=false;
  const target=document.elementFromPoint(cursorX,cursorY);
  if(dialog.open&&!dialog.contains(target))return;
  if(event.click){
    const control=target?.closest('button,select,input,label');
    if(control&&!control.disabled){
      control.focus();
      if(control.matches('input[type=range]')){
        const box=control.getBoundingClientRect();
        const min=Number(control.min),max=Number(control.max);
        control.value=min+(max-min)*(cursorX-box.left)/box.width;
        control.dispatchEvent(new Event('change',{bubbles:true}));
      }else if(control.matches('select')&&control.showPicker){
        try{control.showPicker()}catch{}
      }else control.click();
    }
  }
  if(event.wheel){
    const select=target?.closest('select');
    if(select&&!select.disabled){
      select.selectedIndex=Math.max(0,Math.min(select.options.length-1,
        select.selectedIndex-Math.sign(event.wheel)));
      select.dispatchEvent(new Event('change',{bubbles:true}));
    }else (dialog.open?dialog:window).scrollBy(0,-48*event.wheel);
  }
}
function syncPointer(inputs){
  if(document.hidden||!document.hasFocus()||!inputs.some(input=>input.kind==='pointer')){
    pointer?.close();pointer=null;cursor.hidden=true;
  }else if(!pointer){
    pointer=new EventSource('/pointer-events');
    pointer.onmessage=event=>pointerAction(JSON.parse(event.data));
  }
}
function controllerAction(action){
  if(!action||document.hidden||!document.hasFocus())return;
  const dialog=document.querySelector('dialog[open]')??el('usbDialog');
  const scope=dialog.open?dialog:document;
  const controls=Array.from(scope.querySelectorAll('button,select,input')).filter(
    control=>!control.disabled&&control.getClientRects().length);
  if(!controls.length)return;
  const focused=document.activeElement;
  const index=controls.indexOf(focused);
  if(action==='back'){
    if(dialog.open){
      if(dialog.id==='usbDialog'){
        const action=el('usbOk').hidden?el('usbCancel'):el('usbOk');
        if(!action.disabled)action.click();
      }else dialog.close();
    }
    else if(layerWorld && layerActive>=0)enterLayer(-1);
    else controls[Math.max(0,index-1)].focus();
  }else if(action==='activate'){
    if(index<0)controls[0].focus();
    else if(focused.matches('button,input[type=checkbox]'))focused.click();
    else if(focused.matches('select')&&focused.showPicker){try{focused.showPicker()}catch{}}
    else if(focused.matches('input[type=search]'))focused.form?.requestSubmit();
  }else if(index>=0&&['left','right'].includes(action)&&focused.matches('select,input[type=range]')){
    const step=action==='right'?1:-1;
    if(focused.matches('select'))focused.selectedIndex=Math.max(0,Math.min(
      focused.options.length-1,focused.selectedIndex+step));
    else if(step>0)focused.stepUp();
    else focused.stepDown();
    focused.dispatchEvent(new Event('change',{bubbles:true}));
  }else{
    const step=['right','down'].includes(action)?1:-1;
    controls[index<0?0:(index+step+controls.length)%controls.length].focus();
  }
}
function syncController(inputs){
  if(document.hidden||!document.hasFocus()||!inputs.some(input=>input.kind==='joystick')){
    controller?.close();
    controller=null;
  }else if(!controller){
    controller=new EventSource('/controller-events');
    controller.onmessage=event=>controllerAction(event.data);
    controller.addEventListener('button',event=>controllerAction(JSON.parse(event.data).action));
  }
}
for(const event of ['focus','blur','visibilitychange'])
  (event==='visibilitychange'?document:window).addEventListener(event,()=>{
    syncController(state?.usb_inputs??[]);
    syncPointer(state?.usb_inputs??[]);
  });
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function request(path,body){
  const response=await fetch(path,body?{method:'POST',
    headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  if(!response.ok)throw Error();
  return response.json();
}
function queue(work){
  const task=requests.then(work);
  requests=task.catch(()=>{message('status','Usługa audio nie odpowiada lub odrzuciła polecenie.')});
  return requests;
}
function render(next,changed){
  if(!state){
    el('station').replaceChildren(...next.stations.map(s=>new Option(s.name,s.id)));
    el('station').value=next.station;
  }

  state=next;
  renderUsb(next.usb_import);
  for(const key of ['volume','radio_volume']){
    const slider=el(key);
    if(!slider.dataset.setting)slider.max=next.quiet_mode?next.quiet_limit:100;
  }
  for(const key of [...Object.keys(cues),'volume','radio_volume'])
    if((key!=='volume'||!el(key).dataset.setting)&&(document.activeElement!==el(key)||changed===key))el(key).value=next[key];
  for(const key of ["volume","radio_volume"])el(key).oninput();
  for(const [key,button] of Object.entries(previews))
    {
      button.dataset.icon=next.preview_event===key?'stop':'speaker';
      button.textContent=next.preview_event===key?t('Stop'):t('Odsłuch');
      button.disabled=next[key]==='off'&&next.preview_event!==key;
    }
  if(!el('station').value)el('station').value=next.station;
  updatePreset();
  const inputs=next.usb_inputs??[];
  syncController(inputs);
  syncPointer(inputs);
  const inputKinds={keyboard:'Klawiatura',touchpad:'Touchpad',joystick:'Kontroler',pointer:'Wskaźnik'};
  el('usbInputs').hidden=!inputs.length;
  el('usbInputs').textContent=inputs.map(input=>t(inputKinds[input.kind])+': '+input.name).join(' · ');
  message('status',next.notice==='no_speaker'&&!next.speaker?'Brak głośnika USB Audio Class. Podłącz głośnik do U1.':
    next.notice==='playback_error'&&!next.radio?'Błąd odtwarzania':'');
  updateRows();
}
function updatePreset(){
  skinSnapshot=null;
  if(!state)return;
  const id=el('station').value;
  const station=el('station').selectedOptions[0]?.textContent??'';
  for(const [key,devices,current] of [['audio_in',state.audio_inputs,state.resolved_input],['audio_out',state.audio_outputs,state.resolved_usb_output]]){
    const select=el(key), selected=state[key]||'';
    const name=d=>d.name+' · '+(d.port?d.port+' / ':'')+'PCM '+d.device;
    const items=[['',t('Automatycznie')+(!selected&&current?' · '+name(current):'')]];
    for(const device of devices||[])if(device.id)items.push([selected && device.port_id===selected?selected:device.id,name(device)]);
    if(selected&&!current)items.push([selected,t('Odłączono')]);
    const signature=JSON.stringify(items);
    if(select.dataset.items!==signature){
      select.replaceChildren(...items.map(([id,text])=>new Option(text,id)));
      select.dataset.items=signature;
    }
    select.value=selected;
  }
  musicDecks.forEach(deck=>deck.update());
  el('checkInput').disabled=!state.resolved_input;
  el('outputName').textContent=state.bluetooth_output?'Bluetooth · '+(state.bluetooth_name||state.bluetooth_output):
    state.speaker?(state.resolved_usb_output?.name||'USB Audio'):t('Brak głośnika USB Audio Class. Podłącz głośnik do U1.');
  el('autoState').textContent=t('AutoConnect')+' · '+(state.reconnect_address?'✓':t('Wyłączony'));
  el('nowPlaying').textContent=state.radio?state.active_name||station:station;
  el('playState').textContent=state.radio?t(state.notice==='playback_error'?'Błąd odtwarzania':
    state.playing==='radio'?'Radio gra':'Łączenie ze stacją…'):'';
  el('playerToggle').dataset.icon=state.radio?'stop':'play';
  el('playerToggle').setAttribute('aria-label',t(state.radio?'Zatrzymaj radio':'Odtwórz'));
  el('radio').hidden=!state.radio||state.active_station===id;
  el('radio').textContent=state.radio&&state.active_station===id?t('Stop'):t('Odtwórz');
  const saved=state.favorites.includes(id);
  el('savePreset').setAttribute('aria-pressed',saved);
  el('savePreset').textContent=saved?t('Usuń z ulubionych'):t('Dodaj do ulubionych');
  refreshLayerLabels();
  window.consoleUI?.sync();
}
function send(body){
  return queue(async()=>render(await request('/command',body),body.key));
}
const set=(key,value)=>send({action:'set',key,value});
function playback(id){
  if(state)send({action:'radio',station:id,enabled:!(state.radio&&state.active_station===id)});
}
function favorite(id){
  if(!state)return;
  send({action:'favorite',station:id,enabled:!state.favorites.includes(id)}).then(()=>{
    if(catalogue?.mode==='favorites')load('favorites','',catalogue.offset);
  });
}
function updateRows(){
  for(const row of rows){
    if(!state||!row.play)continue;
    row.play.dataset.icon=state.radio&&state.active_station===row.id?'stop':'play';
    row.save.dataset.icon='heart';
    row.play.textContent=state.radio&&state.active_station===row.id?t('Stop'):t('Graj');
    const saved=state.favorites.includes(row.id);
    row.save.textContent=saved?t('Usuń z ulubionych'):t('Dodaj do ulubionych');
    row.save.setAttribute('aria-pressed',saved);
  }
}
function countryName(item){
  if(!/^[A-Za-z]{2}$/.test(item.id)||!Intl.DisplayNames)return item.name;
  return new Intl.DisplayNames([language],{type:'region',fallback:'none'}).of(item.id.toUpperCase())||item.name;
}
const presetArt={
  '357':'https://radio357.pl/wp-content/themes/customTpl/img/apple-touch-icon.png',
  rns:'https://nowyswiat.online/assets/favicons/apple-icon-180x180.png',
  fip:'https://www.radiofrance.fr/external/favicons/fip/favicon.png',
  swiss:'https://www.radioswissjazz.ch/favicon.ico',
  kexp:'https://www.kexp.org/static/assets/img/KEXP_ios_safari_152px.png'
};
function radioLogo(parent,item){
  const paths=new Set();
  for(const src of [presetArt[item.id],item.favicon,item.homepage]){
    if(!src)continue;
    try{
      const url=new URL(src);
      if(url.protocol!=='https:'||url.port||url.username||url.password||
         !url.hostname.includes('.')||/^[0-9.]+$|[.]local$|[.]localhost$/.test(url.hostname))continue;
      if(src!==item.homepage)paths.add(url.href);
      if(src===item.homepage)paths.add(url.origin+'/apple-touch-icon.png');
      paths.add(url.origin+'/favicon.ico');
    }catch{}
  }
  if(!paths.size)return;
  const img=new Image();
  img.className='radioLogo';img.alt='';img.loading='eager';img.decoding='async';img.referrerPolicy='no-referrer';
  const candidates=paths.values();
  function next(){
    const src=candidates.next().value;
    if(src)img.src=src;else img.remove();
  }
  img.onerror=next;
  img.onload=()=>{if(img.naturalWidth<12||img.naturalHeight<12)next();else img.classList.add('ready')};
  parent.prepend(img);
  next();
}
let ipCountry='';
function results(items,mode){
  el('results').classList.toggle('countryGrid',mode==='countries');
  if(mode==='countries'&&items.length){
    const preferred=new Intl.Locale(language).maximize().region;
    const rank=id=>id===ipCountry?0:id===preferred?1:2;
    const collator=new Intl.Collator(language);
    items=[...new Map(items.map(item=>[item.id,item])).values()]
      .map(item=>({...item,label:countryName(item)}))
      .sort((a,b)=>rank(a.id)-rank(b.id)||collator.compare(a.label,b.label));
  }
  rows=items.map(item=>{
    const line=document.createElement('div'), name=document.createElement('span');
    line.className='result';name.textContent=item.name;
    if(mode==='countries'){
      const select=document.createElement('button');
      const flag=new Image();
      flag.loading='lazy';
      flag.decoding='async';
      flag.alt='';
      flag.referrerPolicy='no-referrer';
      flag.onerror=()=>flag.remove();
      flag.src='https://flagcdn.com/w40/'+item.id.toLowerCase()+'.png';
      select.dataset.country=item.id;
      const code=item.id==='US'?'USA':item.id;
      select.title=item.label;
      select.ariaLabel=code+' · '+item.label;
      select.append(flag,document.createTextNode(code));
      select.onclick=()=>load('country',item.id);
      line.append(select);
      return {line,country:item,button:select};
    }
    const play=document.createElement('button'), save=document.createElement('button');
    const caption=document.createElement('bdi');
    caption.title=caption.textContent=item.name;
    name.replaceChildren(caption);
    radioLogo(name,item);
    play.onclick=()=>playback(item.id);save.onclick=()=>favorite(item.id);
    line.append(name,play,save);
    return {line,id:item.id,play,save,item};
  });
  el('results').replaceChildren(...rows.map(row=>row.line));
  window.consoleUI?.refreshDial?.();
  updateRows();
}
async function load(mode,query='',offset=0){
  const current=++generation;
  window.consoleUI?.showCatalog?.(mode);
  catalogue={mode,query,offset};
  el('previous').hidden=el('next').hidden=true;
  message('catalogStatus','Pobieranie katalogu…');
  results([],mode);
  try{
    let result;
    for(let attempt=0;attempt<24;attempt++){
      if(current!==generation)return;
      result=await request('/command',{action:'catalog',mode,query,offset});
      if(result.status!=='busy')break;
      await sleep(400);
    }
    const ticket=result.ticket;
    for(let attempt=0;result.status==='loading'&&attempt<24;attempt++){
      await sleep(400);
      if(current!==generation)return;
      result=await request('/catalog');
      if(result.ticket!==ticket)throw Error();
    }
    if(current!==generation)return;
    if(result.status!=='ok')throw Error();
    if(mode==='countries'&&window.consoleUI?.regionByIP){
      ipCountry=await window.consoleUI.regionByIP();
      if(current!==generation)return;
    }
    if(mode==='favorites'&&offset>0&&!result.items.length)return load(mode,query,offset-16);
    results(result.items,mode);
    message('catalogStatus',result.items.length?'':'Brak stacji na tej stronie.');
    el('previous').hidden=offset===0;
    el('next').hidden=!result.more;
  }catch{
    if(current===generation)message('catalogStatus','Nie udało się pobrać katalogu. Spróbuj ponownie.');
  }
}
for(const [key,name] of Object.entries(cues)){
  const row=document.createElement('div'), title=document.createElement('label'),
    select=document.createElement('select'), preview=document.createElement('button');
  row.className="eventRow";row.dataset.event=key;title.htmlFor=key;
  title.textContent=cueText(name);select.id=key;select.setAttribute('aria-label',cueText(name));
  for(const [value,text] of Object.entries(options))select.add(new Option(cueText(text),value));
  select.onchange=()=>set(key,select.value);
  preview.dataset.icon='speaker';
  previews[key]=preview;preview.textContent=t('Odsłuch');preview.onclick=()=>send({action:'preview',event:key});
  row.append(title,select,preview);el('events').append(row);
}
for(const key of ['volume','radio_volume']){
  const slider=el(key);
  slider.oninput=()=>{
    const percent=slider.value+'%';
    slider.nextElementSibling.value=percent;
    const ratio=slider.value/slider.max;
    slider.style.setProperty('--amount',ratio*100+'%');
    if(key==='volume')slider.style.setProperty('--dial-angle',(ratio*270-135)+'deg');
  };
  slider.onchange=()=>send({action:'set',key,value:+slider.value,quiet_mode:state?.quiet_mode});
  slider.oninput();
}
el('station').onchange=updatePreset;
el('playerToggle').onclick=()=>{
  if(state?.radio)send({action:'radio',enabled:false});
  else playback(el('station').value);
};
el('radio').onclick=()=>playback(el('station').value);
el('savePreset').onclick=()=>favorite(el('station').value);
el('search').onsubmit=e=>{e.preventDefault();const q=el('query').value.trim();if(q)load('search',q);};
el('countries').onclick=()=>load('countries');
el('favorites').onclick=()=>load('favorites');
el('previous').onclick=()=>load(catalogue.mode,catalogue.query,Math.max(0,catalogue.offset-16));
el('next').onclick=()=>load(catalogue.mode,catalogue.query,catalogue.offset+16);
function renderUsb(job){
  if(!job||!el('usbDialog').open)return;
  const active=['scanning','copying','cancelling'].includes(job.status);
  el('usbProgress').hidden=!active;
  if(job.status==='copying')el('usbProgress').value=job.percent;
  else el('usbProgress').removeAttribute('value');
  el('usbCancel').hidden=!active;
  el('usbCancel').disabled=job.status==='cancelling';
  el('usbOk').hidden=active;
  const summary=t("Dodano")+': '+job.imported+', '+t("duplikaty")+': '+job.duplicates+', '+t("błędy")+': '+job.failed+'.';
  el('usbStatus').textContent=job.status==='scanning'?t("Szukanie plików WAV i MP3…"):
    job.status==='copying'?job.index+'/'+job.total+' · '+job.file+' · '+job.percent+'%':
    job.status==='cancelling'?t("Anulowanie…"):
    job.status==='no_usb'?t("Nie wykryto pendrive’a."):
    job.status==='error'?t("Odczyt pendrive’a nie powiódł się.")+' '+summary:
    job.status==='cancelled'?t("Anulowano.")+' '+summary:
    (job.total?summary:t("Brak plików WAV i MP3 w katalogu głównym."))+' '+t('Można wyjąć pendrive.');
}
el('importUsb').onclick=async()=>{
  try{
    const next=await request('/command',{action:'usb_import_start'});
    el('usbDialog').showModal();renderUsb(next.usb_import);
  }catch{uploadStatus=null;message('soundStatus','Nie można uruchomić importu USB.');}
};
el('usbDialog').oncancel=event=>event.preventDefault();
el('usbCancel').onclick=()=>send({action:'usb_import_cancel'});
el('usbOk').onclick=()=>{el('usbDialog').close();refreshSounds().catch(()=>{});};
let libraryVersion='';
async function refreshSounds(){
  const sounds=await request('/sounds');
  const version=JSON.stringify(sounds);
  if(version===libraryVersion)return;
  libraryVersion=version;
  const list=el('libraryList');
  list.replaceChildren(...sounds.map(sound=>{
    const item=document.createElement('li');
    item.textContent=sound.name;
    return item;
  }));
  list.hidden=!sounds.length;
  el('libraryCount').hidden=!sounds.length;
  el('libraryCount').textContent=String(sounds.length);
  for(const key of Object.keys(cues)){
    const select=el(key);
    const current=state?.[key]??select.value;
    select.replaceChildren(...Object.entries(options).map(([value,name])=>new Option(cueText(name),value)),
                           ...sounds.map(sound=>new Option(sound.name,sound.id)));
    select.value=current;
  }
}
el('importSounds').onclick=()=>el('soundFiles').click();
el('soundFiles').onchange=async()=>{
  const files=Array.from(el('soundFiles').files);
  if(!files.length)return;
  el('importSounds').disabled=true;
  delete messageKeys.soundStatus;
  uploadStatus={file:'',added:0,duplicates:0,errors:[]};
  try{
    for(const file of files){
      uploadStatus.file=file.name;
      renderUpload();
      try{
        const response=await fetch('/sounds',{method:'POST',headers:{
          'Content-Type':'application/octet-stream','X-U1-Audio-Filename':encodeURIComponent(file.name)
        },body:file});
        const result=await response.json();
        if(!response.ok)throw Error(result.error||t("Błąd importu"));
        if(result.duplicate)uploadStatus.duplicates++;else uploadStatus.added++;
      }catch{uploadStatus.errors.push(file.name);}
    }
    el('soundFiles').value='';
    await refreshSounds();
  }catch{message('status','Usługa audio nie odpowiada lub odrzuciła polecenie.');}
  finally{
    uploadStatus.file='';
    renderUpload();
    el('importSounds').disabled=false;
  }
};
const refresh=()=>queue(async()=>render(await request('/state')));
let bluetoothBusy=false;
async function bluetoothCommand(action,address){
  if(bluetoothBusy)return;
  bluetoothBusy=true;
  const list=el('bluetoothDevices');
  for(const id of ['scanBluetooth','pairBluetooth','usbOutput','autoBluetooth'])el(id).disabled=true;
  message('bluetoothStatus',action==='scan'?'Szukanie głośników Bluetooth…':'Łączenie…');
  try{
    const result=await request('/bluetooth',{action,address,enabled:el('autoBluetooth').checked});
    if(action==='scan'){
      list.replaceChildren(...result.devices.map(device=>new Option(device.name+' · '+device.address,device.address)));
      message('bluetoothStatus',!result.available?'Brak adaptera Bluetooth USB.':
        result.devices.length?'Wybierz głośnik.':'Nie znaleziono głośnika. Włącz tryb parowania.');
    }else{
      message('bluetoothStatus',result.output?'Wybrano Bluetooth.':action==='usb'?'Wybrano USB.':'Brak adaptera Bluetooth USB.');
      if(action==='usb')el('autoBluetooth').checked=false;
      await refresh();
    }
  }catch{
    el('autoBluetooth').checked=!!state?.reconnect_address;
    message('bluetoothStatus','Operacja Bluetooth nie powiodła się.');
  }finally{
    bluetoothBusy=false;
    el('autoBluetooth').disabled=el('scanBluetooth').disabled=el('usbOutput').disabled=false;
    el('pairBluetooth').disabled=!list.value;
  }
}
el('openBluetooth').onclick=()=>{
  el('autoBluetooth').checked=!!state?.reconnect_address;
  el('bluetoothDialog').showModal();
  message('bluetoothStatus',state?.bluetooth_output?'Wybrano Bluetooth.':'Włącz tryb parowania głośnika i wyszukaj go.');
};
el('autoBluetooth').onchange=()=>{
  if(state?.bluetooth_output||state?.reconnect_address)bluetoothCommand('auto');
};
el('scanBluetooth').onclick=()=>bluetoothCommand('scan');
el('pairBluetooth').onclick=()=>bluetoothCommand('pair',el('bluetoothDevices').value);
el('usbOutput').onclick=()=>bluetoothCommand('usb');
el('closeBluetooth').onclick=()=>el('bluetoothDialog').close();
el('language').onchange=()=>{
  language=el('language').value;
  try{localStorage.setItem('u1-audio-language',language);}catch{}
  applyLanguage();
};
for(const key of ['audio_in','audio_out'])el(key).onchange=()=>{
  if(key==='audio_in')el('inputResult').textContent='';
  set(key,el(key).value);
};
el('checkInput').onclick=()=>queue(async()=>{
  el('inputResult').textContent='…';
  try{
    const result=await request('/command',{action:'check_input'});
    el('inputResult').textContent=result.busy?t('Inna aplikacja używa mikrofonu.'):'✓ '+result.frames+' @ '+result.sample_rate+' Hz';
  }catch{el('inputResult').textContent='✕ '+t('Test mikrofonu');}
});
const musicDecks=[];
function buildMusicDeck(provider){
  const spotify=provider==='spotify', root=el(provider+'Deck'), name=spotify?'Spotify':'YouTube Music';
  const word=(pl,en)=>language==='pl-PL'?pl:en;
  const make=(tag,cls,parent)=>{const n=document.createElement(tag);n.className=cls;parent.append(n);return n};
  const heading=make('div','deckHeading',root), playback=make('div','deckPlayback',root), browse=make('div','deckBrowse',root);
  const head=make('div','deckHead',heading), title=make('h2','',head);title.textContent=name;
  const error=spotify?make('p','deckError',head):null;
  if(error)error.setAttribute('role','alert');
  let actionError='';
  function report(text){
    if(spotify){actionError=text;error.textContent=text}
    else status.textContent=text;
  }
  function deckSend(body){
    if(!spotify)return send(body);
    report('');
    return queue(async()=>{
      try{render(await request('/command',body),body.key)}
      catch{report(t('Usługa audio nie odpowiada lub odrzuciła polecenie.'));update()}
    });
  }
  const button=(parent,text,label,fn)=>{
    const b=make('button','',parent);b.type='button';b.textContent=text;b.title=label;b.setAttribute('aria-label',label);
    b.onclick=()=>Promise.resolve().then(fn).catch(()=>report(word('Nie udało się wykonać polecenia.','Command failed.')));return b;
  };
  const connect=spotify?button(head,'Connect','Spotify Connect',async()=>{
    connect.disabled=true;
    connection.textContent=word('Uruchamianie odbiornika…','Starting receiver…');
    await deckSend(available?{action:'music',provider}:{action:'spotify_install'});
    update();
  }):null;
  const logout=spotify?button(head,'','Sign out',()=>deckSend({action:'spotify_logout'})):null;
  const connection=spotify?make('p','deckConnection',heading):null;
  if(connection)connection.setAttribute('role','status');
  const media=make('div','deckMedia',playback),art=make('div','deckArt',media),info=make('div','trackInfo',media);
  function expandTrack(){
    const open=info.classList.toggle('expanded');
    info.setAttribute('aria-expanded',String(open));
  }
  info.onclick=()=>{if(info.hasAttribute('role'))expandTrack()};
  info.onkeydown=e=>{
    if(e.key==='Enter'||e.key===' '){e.preventDefault();info.click()}
  };
  art.setAttribute('aria-hidden','true');const track=make('strong','',info),artist=make('p','deckArtist',info);
  const timeline=make('div','deckTimeline',playback);
  const bar=make(spotify?'input':'progress','',timeline);if(spotify){bar.type='range';bar.min=0;bar.step=1;}
  bar.setAttribute('aria-label',name+' · '+word('Postęp odtwarzania','Playback progress'));
  const stamp=make('span','deckTime',playback), tools=make('div','deckTools',playback);
  const ctrl=(op,extra={})=>deckSend({action:'music_control',provider,op,...extra});
  const prev=button(tools,'','Previous',()=>ctrl('prev')),pause=button(tools,'','Play',()=>ctrl('playpause')),
        next=button(tools,'','Next',()=>ctrl('next')),stop=button(tools,'','Stop',()=>ctrl('stop'));
  prev.dataset.op='prev';pause.dataset.op='play';next.dataset.op='next';stop.dataset.op='stop';
  const search=make('form','deckSearch',browse),input=make('input','',search);input.type='search';input.maxLength=100;
  const find=make('button','',search);find.type='submit';
  const library=make('div','deckLibrary',browse), status=make('p','deckStatus',browse);status.setAttribute('role','status');
  const results=make('div','deckResults',browse);
  let entries=[],view='',saved=[],version=0,sp={},waiting=false,lastStatus=0,available=false,canPlay=false,oldArt='';
  try{saved=JSON.parse(localStorage.getItem('u1.music.'+provider)||'[]');if(!Array.isArray(saved))saved=[];}catch{}
  function favorite(song){
    saved=saved.some(x=>x.link===song.link)?saved.filter(x=>x.link!==song.link):[song,...saved].slice(0,100);
    try{localStorage.setItem('u1.music.'+provider,JSON.stringify(saved));}catch{}
    show(view==='saved'?saved:entries);
  }
  function show(rows){
    entries=rows;results.replaceChildren();
    for(const [chip,mode] of [[favorites,'saved'],[playlists,'playlists'],[albums,'albums'],[ytQueue,'queue']]){
      if(chip)chip.setAttribute('aria-pressed',String(mode===view));
    }
    for(const [index,song] of rows.entries()){
      const row=make('div','deckRow',results), label=[song.title,song.artist].filter(Boolean).join(' · ');
      const play=button(row,'',label,()=>view==='queue'?ctrl('play_queued',{index,link:song.link}):ctrl('play',{item:song}));play.disabled=!canPlay;
      play.title=label;
      make('span','',play).textContent=song.title||song.artist||song.link;
      if(song.title&&song.artist)make('span','deckRowArtist',play).textContent=song.artist;
      if(view==='queue'){
        button(row,'×',word('Usuń z kolejki','Remove from queue'),()=>ctrl('dequeue',{index,link:song.link}));
        continue;
      }
      const add=button(row,'+',word('Dodaj do kolejki','Add to queue'),()=>ctrl('enqueue',{item:song}));
      add.disabled=!canPlay||(spotify&&!song.link?.includes('/track/'));
      button(row,saved.some(x=>x.link===song.link)?'★':'☆',word('Ulubione na tym urządzeniu','Device favorites'),()=>favorite(song));
    }
  }
  async function load(mode){
    if(spotify)report('');
    const id=++version;view=mode;show([]);
    if(mode==='saved'){status.textContent='';show(saved);return;}
    status.textContent='…';
    try{
      const data=await request('/command',{action:'music_query',provider,mode,query:input.value.trim()});
      if(id!==version)return;show(data);status.textContent=data.length?'':word('Brak wyników.','No results.');
    }catch{if(id===version){status.textContent='';report(spotify?word('Sprawdź połączenie z kontem Spotify i dostęp do katalogu.','Check your Spotify session and catalog access.'):word('Wyszukiwanie chwilowo niedostępne.','Search is temporarily unavailable.'));}}
  }
  search.onsubmit=e=>{e.preventDefault();if(input.value.trim())load('search');};
  const favorites=button(library,'★','Favorites',()=>load('saved'));
  let playlists,albums;
  const ytQueue=!spotify?button(library,'Queue','Queue',()=>{++version;view='queue';status.textContent='';show(state?.music_player?.queue||[]);}):null;
  if(spotify){
    playlists=button(library,'Playlists','Playlists',()=>load('playlists'));albums=button(library,'Albums','Albums',()=>load('albums'));
    bar.onchange=()=>ctrl('seek',{position:Math.round(Number(bar.value)*1000)});
    bar.setAttribute('aria-label','Spotify · Seek');
  }
  const clock=s=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
  function update(){
    if(!state)return;
    const active=state.playing===provider, yt=state.music_player||{};
    if(!spotify){
      ytQueue.textContent=word('Kolejka','Queue')+' ('+(yt.queue?.length||0)+')';
      if(view==='queue'&&JSON.stringify(entries)!==JSON.stringify(yt.queue||[]))show(yt.queue||[]);
    }
    if(spotify&&active&&!document.hidden&&!waiting&&Date.now()-lastStatus>1800){
      waiting=true;lastStatus=Date.now();request('/command',{action:'music_query',provider,mode:'status'}).then(data=>{
        sp=data||{};waiting=false;update();window.consoleUI?.sync();
      }).catch(()=>{waiting=false;sp={};});
    }
    if(!active)sp={};
    const song=active?(spotify?sp.track:yt.track):null, live=spotify?!!sp.device_id:active;
    const allow=!!state.speaker&&!!state.music_backends?.[provider]&&(!spotify||live);
    if(allow!==canPlay){canPlay=allow;show(entries);}
    available=!!state.music_backends?.[provider];
    if(connect){
      logout.hidden=!live;
      logout.textContent=word('Wyloguj','Sign out');
      connect.hidden=live;
      connect.disabled=active||(!available?(!state.spotify_installable||state.spotify_install==='installing'):!state.speaker);
      connect.textContent=live?word('Połączono','Connected'):active?word('Logowanie…','Signing in…'):word('Zaloguj się','Sign in');
      if(!available&&state.spotify_installable)connect.textContent=state.spotify_install==='installing'?word('Instalowanie…','Installing…'):word('Zainstaluj Spotify','Install Spotify');
      const code=sp.login_code||'';
      const problem=actionError||(!active&&!available?(state.spotify_install==='error'?word('Pobieranie odtwarzacza nie powiodło się. Spróbuj ponownie.','Player download failed. Try again.'):word('Na U1 brakuje odtwarzacza Spotify.','Spotify player is missing on the U1.')):'');
      if(error.textContent!==problem)error.textContent=problem;
      const text=live?word('Konto Spotify połączone.','Spotify account connected.'):
        active&&code?word('Otwórz spotify.com/pair i wpisz kod: ','Sign in at spotify.com/pair and enter code: ')+code:
        active?word('Pobieranie kodu Spotify…','Getting Spotify login code…'):
        '';
      if(connection.textContent!==text||connection.dataset.url!==(sp.login_url||'')){
        connection.dataset.url=sp.login_url||'';
        connection.replaceChildren();
        if(active&&code&&!live){
          const address='spotify.com/pair', parts=text.split(address);
          connection.append(parts[0]);
          const link=make('a','',connection);link.href=sp.login_url||'https://spotify.com/pair';link.target='_blank';link.rel='noopener noreferrer';link.textContent=address;
          connection.append(parts[1]);
        }else connection.textContent=text;
      }
      playlists.disabled=albums.disabled=!live;
    }
    find.disabled=spotify&&!live;
    input.placeholder=word('Szukaj utworu lub wykonawcy','Search songs or artists');input.setAttribute('aria-label',name+' · '+input.placeholder);
    find.textContent=t('Szukaj');favorites.textContent='★ '+word('Ulubione','Favorites');
    if(spotify){playlists.textContent=word('Moje playlisty','My playlists');albums.textContent=word('Moje albumy','My albums');}
    track.textContent=song?.name||song?.title||(active&&spotify&&!live?word('Logowanie do Spotify','Spotify sign-in'):word('Wybierz utwór','Choose a song'));
    artist.textContent=song?.artist_names?.join(', ')||song?.artist||(!available?t('Brak odtwarzacza na U1.'):!state.speaker?t('Brak głośnika USB Audio Class. Podłącz głośnik do U1.'):'');
    info.dataset.song=[song?.name||song?.title,song?.artist_names?.join(', ')||song?.artist].filter(Boolean).join(' \u00b7 ');
    const cover=song?.album_cover_url||song?.cover||'';
    if(cover!==oldArt){
      oldArt=cover;art.replaceChildren();
      if(cover.startsWith('https://')){const img=make('img','',art);img.alt='';img.referrerPolicy='no-referrer';img.onerror=()=>img.remove();img.src=cover;}
    }
    const duration=Math.max(0,Number(song?.duration||0)/(spotify?1000:1));
    const pos=Math.max(0,spotify?Number(song?.position||0)/1000:active?yt.position||0:0);
    bar.max=duration||1;
    if(!spotify&&!duration&&active&&!yt.paused)bar.removeAttribute('value');
    else if(document.activeElement!==bar)bar.value=duration?Math.min(pos,duration):0;
    if(!spotify&&active&&!pos&&!yt.paused)artist.textContent=[song?.artist,word('Wczytywanie…','Loading…')].filter(Boolean).join(' · ');
    const metadata=[track.textContent,artist.textContent].filter(Boolean).join(' · ');
    if(info.title!==metadata){
      info.title=metadata;
      info.classList.remove('expanded');
      if(song){
        info.tabIndex=0;
        info.setAttribute('role','button');
        info.setAttribute('aria-expanded','false');
      }else{
        for(const attr of ['role','tabindex','aria-expanded'])info.removeAttribute(attr);
      }
    }
    stamp.textContent=clock(pos)+(duration?' / '+clock(duration):'')+(active&&!spotify&&yt.queue?.length?' · '+word('W kolejce','Queued')+' '+yt.queue.length:'');
    const playing=!!song&&active&&!(spotify?sp.paused:yt.paused);
    pause.dataset.op=playing?'pause':'play';pause.disabled=!song||!active;
    for(const [control,label] of [[prev,word('Poprzedni utwór','Previous track')],[next,word('Następny utwór','Next track')],[stop,word('Zatrzymaj','Stop')],[pause,playing?word('Wstrzymaj','Pause'):word('Odtwórz','Play')]]){
      control.title=label;control.setAttribute('aria-label',label);
    }
    for(const control of [connect,logout,favorites,playlists,albums,ytQueue]){
      if(control){control.removeAttribute('aria-label');control.removeAttribute('title');}
    }
    prev.disabled=!active||(!spotify&&!yt.previous);next.disabled=!active||(!spotify&&!yt.queue?.length);stop.disabled=!active;
    if(spotify)bar.disabled=!song||!duration;
  }
  return {update};
}
for(const provider of ['spotify','youtube'])musicDecks.push(buildMusicDeck(provider));
el('language').replaceChildren(...supported.map(code=>new Option(languageNames[code],code)));
applyLanguage();
initSkins();
revealAudioPanel();
let playerVisible=true;
if('IntersectionObserver' in window)new IntersectionObserver(([entry])=>{playerVisible=entry.isIntersecting}).observe(el('playerToggle').parentElement);
const drawNativeSpectrum=(()=>{
  const canvas=el('nativeSpectrum'),ctx=canvas.getContext('2d');
  if(!ctx)return ()=>{};
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  let painted=false,lastDraw=0,fill;
  return frame=>{
    const width=canvas.clientWidth,height=canvas.clientHeight;
    if(!width||!height)return;
    const dpr=Math.min(devicePixelRatio||1,2),w=Math.round(width*dpr),h=Math.round(height*dpr);
    const resized=canvas.width!==w||canvas.height!==h;
    if(resized||!fill){
      canvas.width=w;canvas.height=h;
      ctx.setTransform(w/width,0,0,h/height,0,0);
      fill=ctx.createLinearGradient(0,0,0,height);
      fill.addColorStop(0,'rgba(172,221,177,.55)');
      fill.addColorStop(1,'rgba(106,180,146,.07)');
      painted=false;
    }
    if(!frame.level){
      if(painted)ctx.clearRect(0,0,width,height);
      painted=false;return;
    }
    const now=performance.now();
    if(reduced.matches&&painted&&!resized&&now-lastDraw<250)return;
    lastDraw=now;painted=true;
    ctx.clearRect(0,0,width,height);
    if(document.documentElement.dataset.design==='native'){
      const count=Math.max(16,Math.min(96,Math.floor(width/6)));
      ctx.fillStyle='#ffb342';
      for(let i=0;i<count;i++){
        const level=AudioMeter.bandPeak(frame.bands,i,count);
        for(let y=height-4;y>=height-level*(height-4);y-=5)
          ctx.fillRect(i*width/count,y,width/count-2,3);
      }
      return;
    }
    const bands=frame.bands,dx=width/(bands.length-1),base=height-1;
    const y=value=>base-value*(height-6);
    ctx.beginPath();ctx.moveTo(0,y(bands[0]));
    let peak=0;
    for(let i=1;i<bands.length;i++){
      ctx.lineTo(i*dx,y(bands[i]));
      if(bands[i]>bands[peak])peak=i;
    }
    if(!bands[peak])return;
    ctx.strokeStyle='#b9e8c1';ctx.lineWidth=1.5;ctx.lineJoin='round';ctx.stroke();
    ctx.lineTo(width,height);ctx.lineTo(0,height);ctx.closePath();ctx.fillStyle=fill;ctx.fill();
    ctx.beginPath();ctx.arc(peak*dx,y(bands[peak]),2.4,0,2*Math.PI);
    ctx.fillStyle='#ddf9d8';ctx.fill();
  };
})();
AudioMeter.start(()=>!document.hidden&&(window.consoleUI?.visible() || (skinPanel.skin==='native'?playerVisible:skinVisible)),frame=>{
  window.consoleUI?.paint(frame);
  if(layerWorld && layerActive<0)layerPlanes.forEach(plane=>plane.bands.forEach((bar,i)=>
    bar.style.setProperty('--v',Math.max(.04,AudioMeter.bandPeak(frame.bands,i,plane.bands.length)))));
  if(skinPanel.skin==='native'&&!document.hidden){
    drawNativeSpectrum(frame);
    document.querySelectorAll('.nativeMeter i').forEach((bar,i)=>{
      bar.style.setProperty('--level',Math.min(1,Math.sqrt(frame.rms[i])));
    });
  }
});
let lastLibraryRefresh = -Infinity;
async function pollPanel(){
  try{
    if(!document.hidden){
      await refresh();
      if(performance.now()-lastLibraryRefresh>=15000){
        lastLibraryRefresh=performance.now();
        await refreshSounds();
      }
    }
  }catch{
    // Commands and status polling report their own errors. Retry the library on the next cycle.
    lastLibraryRefresh=-Infinity;
  }finally{setTimeout(pollPanel,2000);}
}
pollPanel();
</script></html>""".replace("@CHIME_NOTES@", json.dumps(MELODIES))


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, default=Path('/userdata/u1-audio'))
    parser.add_argument('--sounds-dir', type=Path, default=SOUNDS_DIR)
    parser.add_argument('--recover-ub500', action='store_true')
    parser.add_argument('--lan', action='store_true')
    parser.add_argument('--fluidd-root', type=Path)
    parser.add_argument('--remove-fluidd-shortcut', action='store_true')
    microphone = parser.add_mutually_exclusive_group()
    microphone.add_argument('--list-microphones', action='store_true')
    microphone.add_argument('--check-microphone', nargs='?', const='', metavar='PCM')
    args = parser.parse_args()
    if args.remove_fluidd_shortcut:
        if args.fluidd_root is None:
            parser.error('--remove-fluidd-shortcut requires --fluidd-root')
        sync_fluidd_shortcut(args.fluidd_root, remove=True)
        return
    if args.list_microphones or args.check_microphone is not None:
        devices = usb_microphones()
        if args.list_microphones:
            print(json.dumps(devices))
            return
        device = args.check_microphone
        if not device:
            try:
                selected = json.loads((args.data / 'settings.json').read_text()).get('audio_in', '')
            except FileNotFoundError:
                selected = ''
            source = resolve_endpoint(usb_endpoints('c'), selected)
            device = source['pcm'] if source else None
        if device not in devices:
            parser.exit(1, 'USB Audio capture device not found\n')
        try:
            print(json.dumps(check_microphone(device)))
        except OSError as exc:
            parser.exit(1, f'Microphone test failed: {exc}\n')
        return
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    server = ThreadingHTTPServer(('0.0.0.0' if args.lan else '127.0.0.1', 8766), Handler)
    server.audio = audio = Audio(args.data, args.sounds_dir)
    if args.recover_ub500:
        threading.Thread(target=watch_ub500, args=(stop,), daemon=True).start()
    threading.Thread(target=audio.reconnect_loop, args=(stop,), daemon=True).start()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    events = PrinterEvents()
    next_shortcut_check = 0
    try:
        while not stop.is_set():
            now = time.monotonic()
            if args.fluidd_root is not None and now >= next_shortcut_check:
                next_shortcut_check = now + 15
                try:
                    sync_fluidd_shortcut(args.fluidd_root)
                except OSError:
                    logging.exception('Could not refresh Fluidd shortcut')
            details = {}
            current = moonraker_state(events.previous, audio.pods, details)
            with audio.lock:
                try:
                    now = time.monotonic()
                    event = events.update(current, now)
                    extra = audio.cues.observe(current, details, now, audio.settings,
                                               busy=bool(event) or audio.kind == 'chime')
                    if event:
                        audio.printer_event(event)
                    elif extra:
                        audio.printer_event(extra)
                    audio.tick()
                except (OSError, ValueError, http.client.HTTPException):
                    audio.notice = 'playback_error'
                    logging.exception('Audio event processing failed')
            stop.wait(0.75)
    finally:
        server.shutdown()
        server.server_close()
        with audio.lock:
            audio.stop_child()
        daemon = audio.bluetooth.daemon
        if daemon is not None and daemon.poll() is None:
            daemon.terminate()
            try:
                daemon.wait(timeout=2)
            except subprocess.TimeoutExpired:
                daemon.kill()
                daemon.wait()


if __name__ == '__main__':
    run()
