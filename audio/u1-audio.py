#!/usr/bin/python3
"""Local print chimes and internet radio for the Snapmaker U1."""
import argparse
import http.client
import ipaddress
import json
import logging
import math
from pathlib import Path
import re
import signal
import socket
import struct
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urlencode, urljoin, urlsplit
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

EVENTS = ('start', 'complete', 'pause', 'error')
MELODIES = {
    'rise': (523, 659, 784),
    'finish': (523, 659, 784, 1047),
    'double': (740, 740),
    'alarm': (880, 587, 880),
}
STATIONS = {
    '357': ('Radio 357', 'https://stream.radio357.pl', 'mp3'),
    'rns': ('Radio Nowy Świat', 'https://stream.rcs.revma.com/ypqt40u0x1zuv', 'mp3'),
    'fip': ('FIP (FR)', 'https://icecast.radiofrance.fr/fip-midfi.mp3', 'mp3'),
    'swiss': ('Radio Swiss Jazz (CH)', 'https://stream.srg-ssr.ch/m/rsj/mp3_128', 'mp3'),
    'kexp': ('KEXP (US)', 'https://kexp.streamguys1.com/kexp64.aac', 'aac'),
}
DEFAULTS = dict(zip(EVENTS, MELODIES))
QUERY = 'http://127.0.0.1:7125/printer/objects/query?print_stats=state&webhooks=state'
CATALOG_SERVERS = ('de1.api.radio-browser.info', 'nl1.api.radio-browser.info')
PAGE_SIZE = 16
RADIO_AGENT = 'Snapmaker-U1-Fluid-Audio/1.0'
UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def catalog_station(item):
    key, name, url, codec = (item.get(k) for k in ('id', 'name', 'url', 'codec'))
    if not all(isinstance(value, str) for value in (key, name, url, codec)):
        return None
    if not UUID.fullmatch(key) or not name.strip() or len(url) > 2048 or codec not in ('mp3', 'aac'):
        return None
    try:
        stream_address(url)
    except ValueError:
        return None
    name = ''.join(char for char in name if char.isprintable()).strip()[:90]
    return {'id': key, 'name': name, 'url': url, 'codec': codec} if name else None


def catalog_page(mode, query, offset):
    params = {'hidebroken': 'true', 'order': 'clickcount', 'reverse': 'true',
              'limit': PAGE_SIZE + 1, 'offset': offset}
    path = 'stations/search'
    if mode == 'countries':
        path = 'countries'
        params.update(order='stationcount')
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
                raw = json.loads(response.read(128 * 1024 + 1))
            if not isinstance(raw, list) or len(raw) > PAGE_SIZE + 1:
                raise ValueError('Unexpected catalogue response')
            items = []
            for item in raw[:PAGE_SIZE]:
                if not isinstance(item, dict):
                    continue
                if mode == 'countries':
                    key, name = item.get('iso_3166_1'), item.get('name')
                    if isinstance(key, str) and re.fullmatch(r'[A-Z]{2}', key) and isinstance(name, str) and name:
                        items.append({'id': key, 'name': name[:90]})
                elif item.get('hls') == 0:
                    codec = {'MP3': 'mp3', 'AAC': 'aac', 'AAC+': 'aac'}.get(item.get('codec'))
                    row = catalog_station({'id': item.get('stationuuid'), 'name': item.get('name'),
                                           'url': item.get('url_resolved'), 'codec': codec})
                    if row and not any(entry['id'] == row['id'] for entry in items):
                        items.append(row)
            return items, len(raw) > PAGE_SIZE
        except (OSError, ValueError, TypeError):
            continue
    raise OSError('Radio catalogue unavailable')


def stream_address(url):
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


def relay_stream(url, pipe, cancel):
    # Resolve and pin the address at connect time for each redirect. FFmpeg
    # receives audio on stdin and has no network protocol enabled for this input.
    try:
        for _ in range(5):
            if cancel.is_set():
                return
            address = stream_address(url)
            kind = http.client.HTTPSConnection if address.scheme == 'https' else http.client.HTTPConnection
            connection = kind(address.hostname, address.port, timeout=5)
            connection._create_connection = connect_public
            try:
                resource = address.path or '/'
                if address.query:
                    resource += '?' + address.query
                connection.request('GET', resource, headers={'User-Agent': RADIO_AGENT})
                with connection.getresponse() as response:
                    if response.status in (301, 302, 303, 307, 308):
                        location = response.getheader('Location')
                        if not location:
                            return
                        url = urljoin(url, location)
                        continue
                    if response.status != 200:
                        return
                    while not cancel.is_set():
                        chunk = response.read1(8192)
                        if not chunk:
                            return
                        pipe.write(chunk)
                        pipe.flush()
                    return
            finally:
                connection.close()
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        try:
            pipe.close()
        except OSError:
            pass


def moonraker_state(previous):
    try:
        with urllib.request.urlopen(QUERY, timeout=0.65) as response:
            status = json.load(response)['result']['status']
        return status['print_stats']['state'], status['webhooks']['state']
    except (OSError, ValueError, KeyError):
        pass
    try:
        with urllib.request.urlopen('http://127.0.0.1:7125/server/info', timeout=0.65) as response:
            klipper = json.load(response)['result']['klippy_state']
        if klipper == 'shutdown':
            return (previous[0] if previous else 'standby'), klipper
    except (OSError, ValueError, KeyError):
        pass
    return None


def print_event(before, after):
    if not before:
        return None
    old, old_klipper = before
    state, klipper = after
    if klipper == 'shutdown' and old_klipper != klipper:
        return 'error'
    if state == old:
        return None
    if state == 'error' and old_klipper != 'shutdown':
        return 'error'
    if state == 'printing' and old != 'paused':
        return 'start'
    return {'complete': 'complete', 'paused': 'pause'}.get(state)


def usb_pcm_devices(direction, root=Path('/proc/asound')):
    for card in sorted(root.glob('card[0-9]*')):
        if not re.fullmatch(r'card[0-9]+', card.name) or not (card / 'usbid').is_file():
            continue
        for pcm in sorted(card.glob(f'pcm*{direction}')):
            if match := re.fullmatch(rf'pcm([0-9]+){direction}', pcm.name):
                yield f'plughw:{card.name[4:]},{match[1]}'


def usb_pcm(root=Path('/proc/asound')):
    return next(usb_pcm_devices('p', root), None)


def usb_microphones(root=Path('/proc/asound')):
    return list(usb_pcm_devices('c', root))


def check_microphone(device):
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
            return {'device': device, 'frames': checked(frames), 'sample_rate': rate}
        raise TimeoutError('No microphone samples received within two seconds')
    finally:
        alsa.snd_pcm_close(pcm)


def write_melodies(directory):
    for name, notes in MELODIES.items():
        frames = bytearray()
        for note in notes:
            for i in range(8160):
                envelope = min(1, i / 300, max(0, (7200 - i) / 900))
                sample = int(10000 * envelope * math.sin(2 * math.pi * note * i / 48000))
                frames.extend(struct.pack('<h', sample))
        with wave.open(str(directory / (name + '.wav')), 'wb') as wav:
            wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
            wav.writeframes(frames)


class Audio:
    def __init__(self, data):
        self.data = data
        data.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.settings = dict(DEFAULTS, volume=55, radio_volume=35, station='357')
        self.favorites = {}
        try:
            saved = json.loads((data / 'settings.json').read_text())
            if isinstance(saved, dict):
                for key, value in saved.items():
                    if self.valid(key, value):
                        self.settings[key] = value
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
        self.catalog = {'status': 'idle', 'ticket': 0}
        self.catalog_busy = False

    @staticmethod
    def valid(key, value):
        if key in EVENTS:
            return isinstance(value, str) and (value == 'off' or value in MELODIES)
        if key == 'station':
            return isinstance(value, str) and value in STATIONS
        return key in ('volume', 'radio_volume') and type(value) is int and 0 <= value <= 100

    def save(self, key, value):
        if not self.valid(key, value):
            raise ValueError('Invalid audio setting')
        pending = self.settings | {key: value}
        self.store(pending, self.favorites)
        self.settings = pending
        if self.radio and key in ('station', 'radio_volume'):
            if self.kind == 'radio':
                self.stop_child()
            self.retry_at = 0

    def store(self, settings, favorites):
        temp = self.data / 'settings.tmp'
        temp.write_text(json.dumps(settings | {'favorites': list(favorites.values())}), encoding='utf-8')
        temp.replace(self.data / 'settings.json')

    def stop_child(self):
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

    def play(self, kind, source, volume, demuxer=None, *, relay=False):
        pcm = usb_pcm()
        if not pcm:
            self.notice = 'no_speaker'
            return False
        self.stop_child()
        flags = []
        if relay:
            flags = ['-protocol_whitelist', 'pipe', '-f', demuxer]
        elif kind == 'radio':
            flags = ['-rw_timeout', '5000000', '-protocol_whitelist',
                     'https,http,tls,tcp', '-tls_verify', '1', '-f', demuxer]
        output_format = [] if kind == 'radio' else ['-ac', '2', '-ar', '48000']
        try:
            self.process = subprocess.Popen(
                ['/usr/bin/ffmpeg', '-nostdin', '-loglevel', 'error',
                 '-threads', '1', '-filter_threads', '1', *flags,
                 '-i', 'pipe:0' if relay else str(source), '-vn', '-af', f'volume={volume / 100}',
                 *output_format, '-f', 'alsa', pcm],
                stdin=subprocess.PIPE if relay else subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        except OSError:
            self.notice = 'playback_error'
            logging.exception('Cannot launch FFmpeg')
            return False
        self.notice = ''
        self.kind = kind
        if relay:
            self.stream_cancel = threading.Event()
            threading.Thread(target=relay_stream, args=(source, self.process.stdin, self.stream_cancel),
                             daemon=True).start()
        return True

    def chime(self, event):
        name = self.settings[event]
        if name == 'off' or not self.settings['volume']:
            return False
        return self.play('chime', self.data / (name + '.wav'), self.settings['volume'])

    def tick(self):
        if self.process and self.process.poll() is not None:
            if self.process.returncode or (self.kind == 'radio' and self.selected):
                self.notice = 'playback_error'
                if self.kind == 'radio':
                    self.retry_at = time.monotonic() + 10
            self.stop_child()
        if self.radio and not self.process and time.monotonic() >= self.retry_at:
            if self.selected:
                ok = self.play('radio', self.selected['url'], self.settings['radio_volume'],
                               self.selected['codec'], relay=True)
            else:
                _, url, demuxer = STATIONS[self.settings['station']]
                ok = self.play('radio', url, self.settings['radio_volume'], demuxer)
            if not ok:
                self.retry_at = time.monotonic() + 5

    def snapshot(self):
        return self.settings | dict(radio=self.radio, playing=self.kind or '',
                                    active_station=self.selected['id'] if self.selected else self.settings['station'],
                                    favorites=list(self.favorites),
                                    speaker=usb_pcm() is not None, notice=self.notice,
                                    microphones=usb_microphones(),
                                    preview_event=self.preview_event if self.process and self.process.poll() is None else '',
                                    stations=[{'id': key, 'name': station[0]}
                                              for key, station in STATIONS.items()])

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
            rows.extend({'id': key, 'name': row['name'], 'saved': True}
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
                          'items': [{'id': row['id'], 'name': row['name']} for row in rows]}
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
        if action == 'set' and isinstance(command.get('key'), str):
            if command['key'] == 'station' and self.valid('station', command.get('value')):
                self.selected = None
            self.save(command['key'], command.get('value'))
        elif action == 'preview' and command.get('event') in EVENTS:
            event = command['event']
            if self.preview_event == event and self.process and self.process.poll() is None:
                self.stop_child()
            elif self.chime(event):
                self.preview_event = event
        elif action == 'radio' and type(command.get('enabled')) is bool:
            enabled = command['enabled']
            if 'station' in command:
                station = command['station']
                if not isinstance(station, str):
                    raise ValueError('Invalid radio station')
                builtin = station in STATIONS
                row = self.found.get(station) or self.favorites.get(station)
                if not builtin and not row and (not self.selected or self.selected['id'] != station):
                    raise ValueError('Unknown radio station')
            if enabled and usb_pcm() is None:
                self.notice = 'no_speaker'
                return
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
                row = self.found.get(key) or self.favorites.get(key)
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

    def send(self, code, data, mime='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', mime)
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
            self.send(200, WEB.encode(), 'text/html; charset=utf-8')
        elif self.path == '/state':
            with self.server.audio.lock:
                snapshot = self.server.audio.snapshot()
            self.reply(200, snapshot)
        elif self.path == '/catalog':
            with self.server.audio.lock:
                result = self.server.audio.catalog_public()
            self.reply(200, result)
        else:
            self.reply(404, {})

    def do_POST(self):
        origin = self.headers.get('Origin')
        if (not self.local_host() or self.path != '/command'
                or (origin and origin != 'http://' + self.headers['Host'])
                or self.headers.get('Content-Type') != 'application/json'):
            self.reply(403, {})
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 1024:
                raise ValueError('Invalid request size')
            command = json.loads(self.rfile.read(size))
            if not isinstance(command, dict):
                raise ValueError('Invalid command')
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

    def log_message(self, *_args):
        pass


WEB = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>U1 Audio</title><style>
body{font:16px system-ui;background:#151c20;color:#f5f7f8;margin:2rem auto;padding:0 1rem;max-width:36rem}
section{background:#212c32;border-radius:12px;padding:1rem;margin:1rem 0}
label{display:flex;align-items:center;gap:.65rem;margin:.65rem 0} label span{min-width:8rem}
button,select,input{font:inherit}button,select{padding:.4rem;background:#293941;color:inherit;border:1px solid #647482;border-radius:6px}
button{cursor:pointer} h1,h2{margin-top:0}#status{color:#ffbb86}
nav,form,.result{display:flex;gap:.5rem;flex-wrap:wrap;margin:.65rem 0}
.result{align-items:center}.result span{flex:1;min-width:9rem}
input[type=search]{flex:1;min-width:9rem;font:inherit;padding:.35rem}
[aria-pressed=true]{border-color:#ffbb86}
</style><header style="display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap"><h1 style="margin:0">Audio</h1><select id="language" aria-label="Language"><option value="en">English</option><option value="it">Italiano</option><option value="pl">Polski</option></select></header><p id="status" role="status"></p>
<section><h2 data-i18n="Dźwięki drukarki">Dźwięki drukarki</h2><div id="events"></div>
<label><span data-i18n="Głośność">Głośność</span><input id="volume" type="range" min="0" max="100"></label></section>
<section><h2 data-i18n="Radio internetowe">Radio internetowe</h2>
<label><span data-i18n="Stacja">Stacja</span><select id="station"><option value="357">Radio 357</option>
<option value="rns">Radio Nowy Świat</option></select></label>
<label><span data-i18n="Głośność radia">Głośność radia</span><input id="radio_volume" type="range" min="0" max="100"></label>
<button id="radio">Odtwórz</button><button id="stopRadio" hidden data-i18n="Zatrzymaj radio">Zatrzymaj radio</button>
<button id="savePreset" aria-pressed="false">Dodaj do ulubionych</button></section>
<section><h2>Radio Browser</h2>
<form id="search"><input id="query" type="search" maxlength="64" required data-i18n-placeholder="Nazwa stacji" aria-label="Nazwa stacji" placeholder="Nazwa stacji">
<button data-i18n="Szukaj">Szukaj</button></form>
<nav><button id="countries" data-i18n="Kraje">Kraje</button><button id="favorites" data-i18n="Ulubione">Ulubione</button></nav>
<p id="catalogStatus" role="status"></p><div id="results"></div>
<nav><button id="previous" hidden data-i18n="Wstecz">Wstecz</button><button id="next" hidden data-i18n="Dalej">Dalej</button></nav></section>
<script>
const el=id=>document.getElementById(id);
// Keep translations local to the web UI; API identifiers remain unchanged.
const translations={
  "Dźwięki drukarki": [
    "Printer sounds",
    "Suoni della stampante"
  ],
  "Głośność": [
    "Volume",
    "Volume"
  ],
  "Radio internetowe": [
    "Internet radio",
    "Radio Internet"
  ],
  "Stacja": [
    "Station",
    "Stazione"
  ],
  "Głośność radia": [
    "Radio volume",
    "Volume radio"
  ],
  "Odtwórz": [
    "Play",
    "Riproduci"
  ],
  "Zatrzymaj radio": [
    "Stop radio",
    "Ferma radio"
  ],
  "Dodaj do ulubionych": [
    "Add to favorites",
    "Aggiungi ai preferiti"
  ],
  "Nazwa stacji": [
    "Station name",
    "Nome della stazione"
  ],
  "Szukaj": [
    "Search",
    "Cerca"
  ],
  "Kraje": [
    "Countries",
    "Paesi"
  ],
  "Ulubione": [
    "Favorites",
    "Preferiti"
  ],
  "Wstecz": [
    "Previous",
    "Indietro"
  ],
  "Dalej": [
    "Next",
    "Avanti"
  ],
  "Wyłączony": [
    "Off",
    "Disattivato"
  ],
  "Wznosząca": [
    "Ascending",
    "Melodia crescente"
  ],
  "Fanfara": [
    "Fanfare",
    "Fanfara"
  ],
  "Podwójny ton": [
    "Double tone",
    "Doppio tono"
  ],
  "Alarm": [
    "Alarm",
    "Allarme"
  ],
  "Start": [
    "Print start",
    "Inizio stampa"
  ],
  "Zakończenie": [
    "Print complete",
    "Fine stampa"
  ],
  "Pauza": [
    "Pause",
    "Pausa"
  ],
  "Błąd": [
    "Error",
    "Errore"
  ],
  "Usługa audio nie odpowiada lub odrzuciła polecenie.": [
    "Audio service unavailable or command rejected.",
    "Servizio audio non disponibile o comando rifiutato."
  ],
  "Stop": [
    "Stop",
    "Ferma"
  ],
  "Odsłuch": [
    "Preview",
    "Ascolta"
  ],
  "Brak głośnika USB Audio Class. Podłącz głośnik do U1.": [
    "USB Audio Class speaker not detected. Connect a speaker to the U1.",
    "Altoparlante USB Audio Class non rilevato. Collega un altoparlante alla U1."
  ],
  "Błąd odtwarzania": [
    "Playback error",
    "Errore di riproduzione"
  ],
  "Radio gra": [
    "Radio playing",
    "Radio in riproduzione"
  ],
  "Łączenie ze stacją…": [
    "Connecting to station…",
    "Connessione alla stazione…"
  ],
  "Głośnik USB gotowy": [
    "USB speaker ready",
    "Altoparlante USB pronto"
  ],
  "Usuń z ulubionych": [
    "Remove from favorites",
    "Rimuovi dai preferiti"
  ],
  "Graj": [
    "Play",
    "Riproduci"
  ],
  "Pobieranie katalogu…": [
    "Loading catalogue…",
    "Caricamento del catalogo…"
  ],
  "Brak stacji na tej stronie.": [
    "No stations on this page.",
    "Nessuna stazione in questa pagina."
  ],
  "Nie udało się pobrać katalogu. Spróbuj ponownie.": [
    "Could not load catalogue. Try again.",
    "Impossibile caricare il catalogo. Riprova."
  ]
};
const supported=['en','it','pl'];
const browserLanguage=(navigator.language||'en').split('-')[0].toLowerCase();
let language=supported.includes(browserLanguage)?browserLanguage:'en';
try{const saved=localStorage.getItem('u1-audio-language');if(supported.includes(saved))language=saved;}catch{}
const t=key=>language==='pl'?key:(translations[key]?.[language==='en'?0:1]??key);
const messageKeys={};
function message(id,key){messageKeys[id]=key;el(id).textContent=t(key);}
function applyLanguage(){
  document.documentElement.lang=language;
  el('language').value=language;
  el('language').setAttribute('aria-label',language==='it'?'Lingua':language==='pl'?'Język':'Language');
  for(const node of document.querySelectorAll('[data-i18n]'))node.textContent=t(node.dataset.i18n);
  for(const node of document.querySelectorAll('[data-i18n-placeholder]')){
    node.placeholder=t(node.dataset.i18nPlaceholder);node.setAttribute('aria-label',node.placeholder);
  }
  for(const [key,name] of Object.entries(events)){
    const select=el(key);select.previousElementSibling.textContent=t(name);
    select.setAttribute('aria-label',t(name));
    for(const option of select.options)option.textContent=t(options[option.value]);
    previews[key].textContent=t(state?.preview_event===key?'Stop':'Odsłuch');
  }
  if(state){updatePreset();updateRows();}
  else{el('radio').textContent=t('Odtwórz');el('savePreset').textContent=t('Dodaj do ulubionych');}
  for(const [id,key] of Object.entries(messageKeys))message(id,key);
}

const options={off:'Wyłączony',rise:'Wznosząca',finish:'Fanfara',double:'Podwójny ton',alarm:'Alarm'};
const events={start:'Start',complete:'Zakończenie',pause:'Pauza',error:'Błąd'};
let state, requests=Promise.resolve(), catalogue, generation=0, rows=[];
const previews={};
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
  el('stopRadio').hidden=!next.radio;
  state=next;
  for(const key of [...Object.keys(events),'volume','radio_volume'])
    if(document.activeElement!==el(key)||changed===key)el(key).value=next[key];
  for(const [key,button] of Object.entries(previews))
    button.textContent=next.preview_event===key?t('Stop'):t('Odsłuch');
  if(!el('station').value)el('station').value=next.station;
  updatePreset();
  message('status',!next.speaker?'Brak głośnika USB Audio Class. Podłącz głośnik do U1.':
    next.notice==='playback_error'?'Błąd odtwarzania':
    next.playing==='radio'?'Radio gra':next.radio?'Łączenie ze stacją…':'Głośnik USB gotowy');
  updateRows();
}
function updatePreset(){
  if(!state)return;
  const id=el('station').value;
  el('radio').textContent=state.radio&&state.active_station===id?t('Stop'):t('Odtwórz');
  const saved=state.favorites.includes(id);
  el('savePreset').setAttribute('aria-pressed',saved);
  el('savePreset').textContent=saved?t('Usuń z ulubionych'):t('Dodaj do ulubionych');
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
    row.play.textContent=state.radio&&state.active_station===row.id?t('Stop'):t('Graj');
    const saved=state.favorites.includes(row.id);
    row.save.textContent=saved?t('Usuń z ulubionych'):t('Dodaj do ulubionych');
    row.save.setAttribute('aria-pressed',saved);
  }
}
function results(items,mode){
  rows=items.map(item=>{
    const line=document.createElement('div'), name=document.createElement('span');
    line.className='result';name.textContent=item.name;
    if(mode==='countries'){
      const select=document.createElement('button');
      select.textContent=item.name;select.onclick=()=>load('country',item.id);
      line.append(select);
      return {line};
    }
    const play=document.createElement('button'), save=document.createElement('button');
    play.onclick=()=>playback(item.id);save.onclick=()=>favorite(item.id);
    line.append(name,play,save);
    return {line,id:item.id,play,save};
  });
  el('results').replaceChildren(...rows.map(row=>row.line));
  updateRows();
}
async function load(mode,query='',offset=0){
  const current=++generation;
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
    results(result.items,mode);
    message('catalogStatus',result.items.length?'':'Brak stacji na tej stronie.');
    el('previous').hidden=offset===0;
    el('next').hidden=!result.more;
  }catch{
    if(current===generation)message('catalogStatus','Nie udało się pobrać katalogu. Spróbuj ponownie.');
  }
}
for(const [key,name] of Object.entries(events)){
  const row=document.createElement('label'), title=document.createElement('span'),
    select=document.createElement('select'), preview=document.createElement('button');
  title.textContent=t(name);select.id=key;select.setAttribute('aria-label',t(name));
  for(const [value,text] of Object.entries(options))select.add(new Option(t(text),value));
  select.onchange=()=>set(key,select.value);
  previews[key]=preview;preview.textContent=t('Odsłuch');preview.onclick=()=>send({action:'preview',event:key});
  row.append(title,select,preview);el('events').append(row);
}
for(const key of ['volume','radio_volume'])el(key).onchange=()=>set(key,Number(el(key).value));
el('station').onchange=updatePreset;
el('radio').onclick=()=>playback(el('station').value);
el('stopRadio').onclick=()=>send({action:'radio',enabled:false});
el('savePreset').onclick=()=>favorite(el('station').value);
el('search').onsubmit=e=>{e.preventDefault();const q=el('query').value.trim();if(q)load('search',q);};
el('countries').onclick=()=>load('countries');
el('favorites').onclick=()=>load('favorites');
el('previous').onclick=()=>load(catalogue.mode,catalogue.query,Math.max(0,catalogue.offset-16));
el('next').onclick=()=>load(catalogue.mode,catalogue.query,catalogue.offset+16);
const refresh=()=>queue(async()=>render(await request('/state')));
el('language').onchange=()=>{
  language=el('language').value;
  try{localStorage.setItem('u1-audio-language',language);}catch{}
  applyLanguage();
};
applyLanguage();
refresh();setInterval(()=>{if(!document.hidden)refresh();},2000);
</script></html>"""


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, default=Path('/userdata/u1-audio'))
    parser.add_argument('--lan', action='store_true')
    microphone = parser.add_mutually_exclusive_group()
    microphone.add_argument('--list-microphones', action='store_true')
    microphone.add_argument('--check-microphone', nargs='?', const='', metavar='PCM')
    args = parser.parse_args()
    if args.list_microphones or args.check_microphone is not None:
        devices = usb_microphones()
        if args.list_microphones:
            print(json.dumps(devices))
            return
        device = args.check_microphone or next(iter(devices), None)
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
    server.audio = audio = Audio(args.data)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    previous = None
    try:
        while not stop.is_set():
            current = moonraker_state(previous)
            with audio.lock:
                if current:
                    if event := print_event(previous, current):
                        audio.chime(event)
                    previous = current
                else:
                    previous = None
                audio.tick()
            stop.wait(0.75)
    finally:
        server.shutdown()
        server.server_close()
        with audio.lock:
            audio.stop_child()


if __name__ == '__main__':
    run()
