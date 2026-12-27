"""Regression tests for the 2.0 service, local installers and audio monitor."""
import array
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import socket
import subprocess
import tarfile
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen
from zipfile import ZipFile

import build_local_packages
import build_paxx_user
from build_service import service_bytes
from test_audio import audio

SOURCE = Path(__file__).resolve().parent


def episode(uid):
    return dict(id=uid, title='Episode '+uid, feed='https://example.org/rss',
                url='https://example.org/'+uid+'.mp3', duration=80)


class PlaybackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = audio.Audio(self.root)
        self.a.output_pcm = Mock(return_value='plughw:2,0')
        self.pods = self.a.pods

    def change(self, key, value, **kw):
        self.a.command(dict(action='set', key=key, value=value, **kw))

    def test_quiet_profile_is_persistent_separate_and_opt_in(self):
        self.assertFalse(self.a.settings['quiet_mode'])
        self.change('music_volume', 2)
        self.change('quiet_mode', True)
        self.assertEqual([self.a.level(k) for k in audio.VOLUMES], [5, 5, 2])
        self.change('radio_volume', 95)
        self.change('volume', 0)
        self.assertFalse(self.a.chime('complete'))
        self.a = audio.Audio(self.root)
        view = self.a.snapshot()
        self.assertEqual([view[k] for k in audio.VOLUMES], [0, 5, 2])
        self.assertNotIn('quiet_volume', view)
        self.assertEqual(view['version'], build_paxx_user.VERSION)
        self.change('quiet_mode', False)
        with self.assertRaises(ValueError):
            self.change('volume', 2, quiet_mode=True)
        self.assertEqual([self.a.level(k) for k in audio.VOLUMES], [55, 35, 2])
        with self.assertRaises(ValueError):
            self.change('quiet_mode', 1)

    def test_quiet_switch_reopens_live_output_and_keeps_mute(self):
        self.a.radio = True
        self.a.kind = 'radio'
        self.a.process = Mock()
        with patch.object(self.a, 'play', return_value=True) as play:
            self.change('quiet_mode', True)
            self.assertEqual(play.call_args.args[-1], 5)
            self.a.chime('start')
            self.assertEqual(play.call_args.args[-1], 5)
            self.change('radio_volume', 0)
        self.assertEqual(self.a.level('radio_volume'), 0)

    @patch.object(audio.threading, 'Thread')
    @patch.object(audio.subprocess, 'Popen')
    def test_quiet_gains_all_sources(self, popen, thread):
        self.change('music_volume', 80)
        self.change('quiet_mode', True)
        self.a.decoder = Mock()
        self.a.music_temp = Mock()
        self.a.music_temp.name = str(self.root)
        for provider in ('youtube', 'spotify'):
            self.a.music_sink(provider, 'pcm')
            self.assertIn('volume=0.05', popen.call_args.args[0])
        self.pods.start_episode(self.a, episode('a'))
        self.assertIn('volume=0.05', popen.call_args.args[0])

    def test_startup_keeps_good_settings_and_melodies(self):
        path = next(self.root.glob('*.wav'))
        original = path.read_bytes()
        stamp = path.stat().st_mtime_ns
        (self.root / 'settings.json').write_text('{"quiet_mode":true,"quiet_volume":80,"start":"off"}')
        service = audio.Audio(self.root)
        self.assertEqual(service.level('volume'), 5)
        self.assertEqual(service.settings['start'], 'off')
        self.assertEqual(path.stat().st_mtime_ns, stamp)
        path.write_bytes(b'broken')
        audio.write_melodies(self.root)
        self.assertEqual(path.read_bytes(), original)

    def test_device_change_during_chime_keeps_pending_and_paused_podcast(self):
        for resume in (True, False):
            item = episode('pending')
            self.pods.current, self.pods.start, self.pods.resume = item, 28, resume
            self.a.kind, self.a.process = 'chime', Mock()
            self.a.restart_output()
            self.assertEqual(self.a.kind, 'chime')
            self.a.finish_chime()
            with patch.object(self.pods, 'start_episode') as start:
                self.pods.tick(self.a)
                self.assertEqual(start.called, resume)
                if resume:
                    start.assert_called_once_with(self.a, item, 28)
                else:
                    self.assertEqual(self.pods.current, item)

    def test_radio_eof_has_bounded_retry(self):
        self.a.radio, self.a.kind = True, 'radio'
        self.a.process = Mock(returncode=0)
        self.a.process.poll.return_value = 0
        with patch.object(self.a, 'play') as play:
            self.a.tick()
            self.a.tick()
            self.assertFalse(play.called)
            self.assertGreater(self.a.retry_at, time.monotonic()+8)
            self.a.retry_at = 0
            self.a.tick()
            self.assertEqual(play.call_count, 1)

    def test_queue_survives_output_loss_and_stale_clients(self):
        self.a.kind = 'podcast'
        self.a.output_pcm.return_value = None
        entry = episode('A')
        self.pods.db['queue'] = [entry]
        self.pods.control(self.a, dict(op='queued', item=entry))
        self.assertEqual(self.a.notice, 'no_speaker')
        with self.assertRaises(ValueError):
            self.pods.control(self.a, dict(op='remove', item=episode('B')))
        self.assertEqual(self.pods.db['queue'], [entry])
        self.pods.control(self.a, dict(op='remove', item=entry))
        self.assertEqual(self.pods.db['queue'], [])

    @patch.object(audio.threading, 'Thread')
    @patch.object(audio.subprocess, 'Popen')
    def test_queue_does_not_repeat_autoplay(self, popen, thread):
        entry = episode('A')
        self.pods.db['queue'] = [entry]
        self.pods.db['upcoming'] = [entry, episode('B')]
        self.pods.control(self.a, dict(op='next'))
        self.assertEqual(self.pods.current, entry)
        self.assertEqual(self.pods.db['upcoming'], [episode('B')])
        self.assertFalse(self.pods.db['queue'])
        self.pods.control(self.a, dict(op='seek', value=999))
        self.assertEqual(self.pods.start, 79)
        self.assertIn('atrim=start=79,asetpts=PTS-STARTPTS', ' '.join(popen.call_args.args[0]))

    def test_partial_library_recovery(self):
        entry = episode('A')
        self.pods.path.write_text(json.dumps(dict(queue=[entry, None, entry], speed='fast',
            history={'A': dict(entry, position='bad')}, auto='no', follows=3, upcoming=[{}])))
        pods = audio.Podcasts(self.root)
        self.assertEqual(pods.db['queue'], [entry])
        self.assertEqual(pods.db['history']['A']['position'], 0)
        self.assertEqual(pods.db['speed'], 1)
        self.assertFalse(pods.db['auto'])
        for cmd in (dict(op='timer', value=-1), dict(op='speed', value=True),
                    dict(op='enqueue', item=dict(entry, duration=-4)), dict(op='finish', value='false')):
            with self.assertRaises(ValueError):
                pods.control(self.a, cmd)

    def test_monitor_distinguishes_gap_silence_and_stop(self):
        # Exercise the actual streaming handler, using loopback only.
        server = audio.ThreadingHTTPServer(('127.0.0.1', 0), audio.Handler)
        server.audio = self.a
        self.a.kind = 'radio'
        monitor = self.a.monitor
        block = bytes(monitor.window_bytes)
        monitor.latest = time.monotonic(), block
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with socket.create_connection(server.server_address, timeout=3) as sock:
                sock.sendall((f'GET /monitor.pcm HTTP/1.0\r\nHost: 127.0.0.1:{server.server_port}\r\n'
                              'X-Audio-Stream: pcm-v1\r\n\r\n').encode())
                with sock.makefile('rb', buffering=0) as response:
                    self.assertIn(b'200', response.readline())
                    while response.readline().strip():
                        pass
                    got = bytearray()
                    while len(got) < len(block)+1:
                        part = response.read(len(block)+1-len(got))
                        self.assertTrue(part)
                        got.extend(part)
                    self.assertEqual(got, b'\1'+block)
                    self.assertFalse(audio.select.select([sock], [], [], .32)[0])
                    self.a.kind = None
                    self.assertEqual(response.read(1), b'\0')
        finally:
            server.shutdown()
            server.server_close()


class LibraryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = audio.SoundLibrary(self.root / 'sounds')

    @patch.object(audio.subprocess, 'run', return_value=Mock(returncode=0))
    def test_duplicates_and_cancelled_copy(self, decoder):
        payload = bytes(1024 * 1024 + 128)
        entry = self.library.import_file('Dźwięk.WAV', io.BytesIO(payload), len(payload))
        copy = self.library.import_file('Duplicate.wav', io.BytesIO(payload), len(payload))
        self.assertTrue(copy['duplicate'])
        self.assertEqual(copy['id'], entry['id'])
        self.assertEqual(decoder.call_count, 1)

        def cancel(copied, size):
            if 0 < copied < size:
                raise audio.ImportCancelled()

        with self.assertRaises(audio.ImportCancelled):
            self.library.import_file('unfinished.mp3', io.BytesIO(payload), len(payload), cancel)
        self.assertEqual(self.library.list(), [dict(id=entry['id'], name='Dźwięk.WAV')])
        self.assertFalse(list(self.library.root.glob('.import-*')))

    def test_reserve_and_incomplete_transfer(self):
        with patch.object(shutil, 'disk_usage', return_value=Mock(free=self.library.reserve)):
            with self.assertRaises(OSError) as exc:
                self.library.import_file('valid.mp3', io.BytesIO(b'x'), 1)
            self.assertEqual(exc.exception.errno, audio.errno.ENOSPC)
        with self.assertRaises(ValueError):
            self.library.import_file('partial.wav', io.BytesIO(b'x'), 5)
        self.assertEqual(list(self.library.root.iterdir()), [])

    @patch.object(audio.subprocess, 'run', return_value=Mock(returncode=0))
    def test_usb_reads_only_root_and_reports_duplicates(self, decoder):
        usb = self.root / 'usb'
        (usb / 'folder').mkdir(parents=True)
        for name in ('one.WAV', 'copy.wav', 'two.MP3', 'folder/three.wav', 'ignored.txt'):
            (usb / name).write_bytes(b'a' if name.endswith(('WAV','wav')) else b'b')
        job = audio.UsbImport(self.library)
        with patch.object(audio, 'usb_roots', return_value=[usb, usb]), \
                patch.object(audio.threading, 'Thread'), \
                patch.object(audio.os, 'O_NOFOLLOW', getattr(audio.os,'O_NOFOLLOW',0), create=True), \
                patch.object(audio.os, 'O_NONBLOCK', getattr(audio.os,'O_NONBLOCK',0), create=True):
            job.start()
            job.run()
        result = job.snapshot()
        self.assertEqual((result['status'], result['imported'], result['duplicates'], result['total']),
                         ('done', 2, 1, 3))
        self.assertEqual(len(self.library.list()), 2)


class EventTest(unittest.TestCase):
    def test_transient_gap_recovery_and_long_disconnect(self):
        events = audio.PrinterEvents()
        self.assertIsNone(events.update(('printing', 'ready'), 100))
        self.assertIsNone(events.update(None, 101))
        self.assertEqual(events.update(('complete', 'ready'), 103), 'complete')
        self.assertIsNone(events.update(('complete', 'ready'), 104))
        self.assertIsNone(events.update(('printing', 'ready'), 117))
        self.assertEqual(events.update(('paused', 'ready'), 118), 'pause')
        self.assertIsNone(events.update(('printing', 'ready'), 119))

    def test_shutdown_and_error_sound_once_in_both_orders(self):
        for pair in [(('printing','shutdown'), ('error','ready')),
                     (('error','ready'), ('error','shutdown'))]:
            events = audio.PrinterEvents()
            events.update(('printing','ready'), 20)
            self.assertEqual([events.update(item, 21+i) for i,item in enumerate(pair)], ['error', None])


class PipelineTest(unittest.TestCase):
    def test_real_ffmpeg_timing_and_meter(self):
        ffmpeg = shutil.which('ffmpeg')
        if not ffmpeg:
            try:
                from imageio_ffmpeg import get_ffmpeg_exe
                ffmpeg = get_ffmpeg_exe()
            except (ImportError, RuntimeError):
                self.skipTest('ffmpeg unavailable')
        signal = array.array('h', (int(7000*math.sin(2*math.pi*523*i/48000))
                                   for i in range(48000) for _ in range(2)))
        data = bytes(48000*4) + signal.tobytes()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'sink.pcm'
            for effect in audio.EFFECTS:
                with self.subTest(effect=effect):
                    opts = audio.audio_outputs(dict(effect=effect, bands=[0]*7), .05, str(out),
                                               speed=1.25, trim=1)
                    opts[opts.index('alsa')] = 's16le'
                    command = [ffmpeg, '-nostdin', '-loglevel', 'error', '-y', '-f', 's16le',
                               '-ar', '48000', '-ac', '2', '-i', 'pipe:0', *opts]
                    meter = subprocess.run(command, input=data, capture_output=True, timeout=10, check=True).stdout
                    self.assertEqual(meter, out.read_bytes())
                    self.assertTrue(.72 < len(meter)/192000 < .95)
                    self.assertTrue(any(meter[:8192]))


class DistributionTest(unittest.TestCase):
    def test_compressed_assets_have_an_uncompressed_fallback(self):
        server = audio.ThreadingHTTPServer(('127.0.0.1', 0), audio.Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for path in ('/', '/skins/labels.js', '/skins/console.js', '/skins/meter.js'):
                url = f'http://127.0.0.1:{server.server_port}'+path
                with urlopen(Request(url, headers={'Accept-Encoding':'br, gzip;q=0'}), timeout=5) as response:
                    self.assertIsNone(response.getheader('Content-Encoding'))
                    plain = response.read()
                with urlopen(Request(url, headers={'Accept-Encoding':'br, gzip'}), timeout=5) as response:
                    self.assertEqual(response.getheader('Content-Encoding'), 'gzip')
                    encoded = response.read()
                    self.assertEqual(gzip.decompress(encoded), plain)
                    self.assertLess(len(encoded), len(plain))
        finally:
            server.shutdown()
            server.server_close()

    def test_rebuild_and_integrity(self):
        code = service_bytes(SOURCE)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            digests = []
            for now in (1700000000, 1800000000):
                with patch('time.time', return_value=now):
                    build_local_packages.build(out)
                    for standalone in (True, False):
                        build_paxx_user.build(SOURCE, out / f'windows-{standalone}.zip', standalone)
                    digests.append({p.name:hashlib.sha256(p.read_bytes()).digest() for p in out.iterdir()})
            self.assertEqual(digests[0], digests[1])
            with ZipFile(next(out.glob('*.b3'))) as archive:
                manifest = json.loads(archive.read('manifest.json'))
                for entry in manifest['files']:
                    self.assertEqual(hashlib.sha256(archive.read(entry['path'])).hexdigest(), entry['sha256'])
                self.assertEqual(archive.read('files/bin/u1-audio'), code)
            with tarfile.open(next(out.glob('FluidU1*.gz'))) as archive:
                self.assertEqual(archive.extractfile('usr/share/fluid/u1-audio.py').read(), code)
            with ZipFile(next(out.glob('Paxx*.zip'))) as archive:
                self.assertEqual(archive.read(build_local_packages.NAME), (out/build_local_packages.NAME).read_bytes())
            for f in out.glob('windows-*.zip'):
                with ZipFile(f) as archive:
                    script = archive.read('setup.sh').decode()
                    self.assertIn("status.get('version') == '"+build_paxx_user.VERSION+"'", script)
                    self.assertNotIn('@PAYLOAD@', script)
                    compile(script.split("<<'U1_AUDIO_INSTALL'\n")[1].split('\nU1_AUDIO_INSTALL')[0], 'setup.sh', 'exec')
