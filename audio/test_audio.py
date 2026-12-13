import hashlib
import io
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import AsyncMock, patch
import wave

spec = importlib.util.spec_from_file_location('u1_audio', Path(__file__).with_name('u1-audio.py'))
audio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio)


class BlueALSACompatibilityTest(unittest.IsolatedAsyncioTestCase):
    async def test_object_manager_selects_pcm_interfaces(self):
        pcm = {'Mode': object()}
        call = AsyncMock(return_value=[{
            '/pcm': {'org.bluealsa.PCM1': pcm},
            '/other': {'org.bluealsa.Other': {}},
        }])
        self.assertEqual(await audio.BluetoothOutput().bluealsa_streams(call), {'/pcm': pcm})
        call.assert_awaited_once_with('/org/bluealsa', 'org.freedesktop.DBus.ObjectManager',
                                      'GetManagedObjects', destination='org.bluealsa')

    async def test_falls_back_when_object_manager_is_missing(self):
        streams = {'/pcm': {}}
        for error in ('UnknownMethod', 'UnknownInterface'):
            with self.subTest(error=error):
                call = AsyncMock(side_effect=[ValueError(f'org.freedesktop.DBus.Error.{error}'), [streams]])
                self.assertEqual(await audio.BluetoothOutput().bluealsa_streams(call), streams)
                self.assertEqual(call.await_count, 2)
                self.assertEqual(call.await_args.args, ('/org/bluealsa', 'org.bluealsa.Manager1', 'GetPCMs'))

    async def test_access_denied_is_reported_without_fallback(self):
        call = AsyncMock(side_effect=ValueError('org.freedesktop.DBus.Error.AccessDenied'))
        with self.assertRaisesRegex(ValueError, 'AccessDenied'):
            await audio.BluetoothOutput().bluealsa_streams(call)
        call.assert_awaited_once()


class AudioTest(unittest.TestCase):
    def test_fluidd_shortcut_survives_replacement_and_removes_duplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            index = root / 'index.html'
            fresh = b'<title>Fluidd</title><body><script src="./u1-pushraker-shortcut.js"></script></body>'
            index.write_bytes(fresh)
            self.assertTrue(audio.sync_fluidd_shortcut(root))
            self.assertEqual(index.read_bytes().count(audio.FLUIDD_SHORTCUT_TAG), 1)

            index.write_bytes(fresh.replace(b'</body>',
                b"""<script src='/u1-audio-icon.js?v=1'></script>"""
                + audio.FLUIDD_SHORTCUT_TAG * 2 + b'</body>'))
            self.assertTrue(audio.sync_fluidd_shortcut(root))
            patched = index.read_bytes()
            self.assertEqual(patched.count(audio.FLUIDD_SHORTCUT_TAG), 1)
            self.assertNotIn(b'u1-audio-icon.js', patched)
            self.assertIn(b'u1-pushraker-shortcut.js', patched)
            with patch.object(audio.os, 'replace') as replace:
                self.assertTrue(audio.sync_fluidd_shortcut(root))
                replace.assert_not_called()
            self.assertTrue(audio.sync_fluidd_shortcut(root, remove=True))
            self.assertEqual(index.read_bytes(), fresh)

    def test_catalog_favorite_roundtrip_and_selected_stream(self):
        station = {'id': '1c3e8be2-5b14-4933-bad3-87cbc227cba4',
                   'name': 'Example FM', 'url': 'https://radio.example/stream.mp3', 'codec': 'mp3'}
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(audio, 'catalog_page', return_value=([station], True)) as lookup:
            root = Path(directory)
            service = audio.Audio(root)
            request = {'mode': 'search', 'query': 'Example', 'offset': 16}
            with service.lock:
                ticket = service.catalog_command(request)
                self.assertEqual(ticket['status'], 'loading')
            for _ in range(100):
                with service.lock:
                    result = service.catalog_public()
                if result['status'] == 'ok':
                    break
                time.sleep(0.01)
            self.assertEqual(result['ticket'], ticket['ticket'])
            self.assertEqual(result['items'], [{'id': station['id'], 'name': station['name']}])
            self.assertTrue(result['more'])
            lookup.assert_called_once_with('search', 'Example', 16)
            service.command({'action': 'favorite', 'station': station['id'], 'enabled': True})
            service.command({'action': 'favorite', 'station': 'fip', 'enabled': True})
            restored = audio.Audio(root)
            favorites = restored.catalog_command({'mode': 'favorites', 'query': '', 'offset': 0})
            self.assertEqual({row['id'] for row in favorites['items']}, {station['id'], 'fip'})
            with patch.object(restored, 'play', return_value=True) as player, \
                 patch.object(audio, 'usb_pcm', return_value='plughw:3,0'):
                restored.command({'action': 'radio', 'station': station['id'], 'enabled': True})
                player.assert_called_once_with('radio', station['url'], 35)
                self.assertEqual(restored.snapshot()['active_station'], station['id'])
                restored.command({'action': 'radio', 'station': station['id'], 'enabled': False})
                self.assertFalse(restored.snapshot()['radio'])
            with self.assertRaises(ValueError):
                restored.command({'action': 'radio', 'station': 'http://127.0.0.1', 'enabled': True})

    def test_stream_relay_rechecks_redirect_and_blocks_private_address(self):
        from unittest.mock import MagicMock

        first, second = MagicMock(), MagicMock()
        response = first.getresponse.return_value.__enter__.return_value
        response.status = 302
        response.getheader.return_value = 'http://127.0.0.1/stream'
        second.request.side_effect = lambda *_args, **_kwargs: second._create_connection(('127.0.0.1', 80), 0.5)
        with patch.object(audio.http.client, 'HTTPSConnection', return_value=first), \
             patch.object(audio.http.client, 'HTTPConnection', return_value=second), \
             patch.object(audio.socket, 'socket') as connect:
            pipe = io.BytesIO()
            audio.relay_stream('https://example.com/stream', pipe, threading.Event())
            connect.assert_not_called()
            self.assertTrue(pipe.closed)
            second.close.assert_called_once()

    def test_preview_without_usb_reports_no_speaker(self):
        with tempfile.TemporaryDirectory() as directory:
            service = audio.Audio(Path(directory))
            with patch.object(audio, 'usb_endpoints', return_value=[]), \
                 patch.object(audio.subprocess, 'Popen') as spawn:
                service.command({'action': 'preview', 'event': 'start'})
                state = service.snapshot()
                self.assertFalse(state['speaker'])
                self.assertEqual(state['notice'], 'no_speaker')
                self.assertEqual(state['preview_event'], '')
                service.command({'action': 'radio', 'station': '357', 'enabled': True})
                self.assertFalse(service.snapshot()['radio'])
                spawn.assert_not_called()

    def test_print_event_transitions(self):
        state = lambda name: (name, 'ready')
        self.assertIsNone(audio.print_event(None, state('printing')))
        self.assertEqual(audio.print_event(state('standby'), state('printing')), 'start')
        self.assertEqual(audio.print_event(state('printing'), state('paused')), 'pause')
        self.assertIsNone(audio.print_event(state('paused'), state('printing')))
        self.assertEqual(audio.print_event(state('printing'), state('complete')), 'complete')
        self.assertEqual(audio.print_event(state('printing'), state('error')), 'error')
        self.assertIsNone(audio.print_event(state('printing'), state('cancelled')))
        self.assertEqual(audio.print_event(state('printing'), ('printing', 'shutdown')), 'error')
        self.assertIsNone(audio.print_event(('printing', 'shutdown'), ('error', 'shutdown')))

    def test_music_guest_and_pairing(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = audio.Audio(Path(tmp))
            song = dict(link='https://music.youtube.com/watch?v=dQw4w9WgXcQ')
            with patch.object(audio, 'youtube_songs', return_value=[song]) as search:
                self.assertEqual(service.music_query(dict(provider='youtube', query='Song')), [song])
                search.assert_called_once_with('Song')
            service.kind = 'youtube'
            service.music_queue = [song]
            with self.assertRaises(ValueError):
                service.music_control(dict(provider='youtube',op='dequeue',index=0,link='stale'))
            service.music_control(dict(provider='youtube',op='dequeue',index=0,link=song['link']))
            self.assertEqual(service.music_queue, [])
            with patch.object(service, 'spotify_api', side_effect=[
                    {}, dict(code='123',url='https://spotify.com/pair/123')]):
                result=service.music_query(dict(provider='spotify',mode='status'))
                self.assertEqual(result['login_url'], 'https://spotify.com/pair/123')

    def test_music_links(self):
        track = '1' * 22
        for kind in ('track', 'album', 'playlist'):
            self.assertEqual(audio.music_target('spotify', f'https://open.spotify.com/{kind}/{track}'),
                             f'spotify:{kind}:{track}')
        video = 'dQw4w9WgXcQ'
        self.assertEqual(audio.music_target('youtube', f'https://music.youtube.com/watch?v={video}'),
                         f'https://music.youtube.com/watch?v={video}')
        for link in ('https://music.youtube.com.example/watch?v=' + video,
                     'file:///etc/hosts', 'https://other@music.youtube.com/watch?v=' + video):
            with self.assertRaises(ValueError):
                audio.music_target('youtube', link)

    def test_remember_independent_usb_routes(self):
        # ALSA card indices change on re-enumeration; service settings must not.
        mic, speaker = 'a' * 64, 'b' * 64
        def row(key, number):
            return dict(id=key, pcm=f'plughw:{number},0', name=key[:1])
        devices = {'c': [row(mic, 0)], 'p': [row(mic, 0), row(speaker, 1)]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                audio, 'usb_endpoints', side_effect=lambda direction: devices[direction]):
            panel = audio.Audio(Path(tmp))
            for key, value in [('audio_in', mic), ('audio_out', speaker)]:
                panel.command(dict(action='set', key=key, value=value))
            panel = audio.Audio(Path(tmp))
            self.assertEqual(panel.output_pcm(), 'plughw:1,0')
            devices.update(c=[row(mic, 1)], p=[row(speaker, 0), row(mic, 1)])
            state = panel.snapshot()
            self.assertEqual(state['resolved_input']['pcm'], 'plughw:1,0')
            self.assertEqual(state['output_pcm'], 'plughw:0,0')
            devices['p'].pop(0)
            self.assertIsNone(panel.output_pcm())
            self.assertFalse(panel.chime('start'))
            self.assertEqual(panel.snapshot()['audio_out'], speaker)
            devices['p'].append(row(speaker, 3))
            panel.select_output('00:11:22:33:44:55', 'Test')
            self.assertTrue(panel.output_pcm().startswith('bluealsa:'))
            panel.select_output(None)
            self.assertEqual(panel.output_pcm(), 'plughw:3,0')
            devices['c'].clear()
            self.assertIsNone(panel.snapshot()['resolved_input'])
            devices['c'].append(row(mic, 2))
            self.assertEqual(panel.snapshot()['resolved_input']['pcm'], 'plughw:2,0')

    def test_usb_output_and_wav(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('card0/pcm0p', 'card3/pcm0c', 'card9/pcm2p'):
                (root / name).mkdir(parents=True)
            (root / 'card3/usbid').touch()
            self.assertIsNone(audio.usb_pcm(root))
            (root / 'card9/usbid').touch()
            self.assertEqual(audio.usb_pcm(root), 'plughw:9,2')
            (root / 'card0/pcm0c').mkdir()
            (root / 'card9/pcm2c').mkdir()
            self.assertEqual(audio.usb_microphones(root), ['plughw:3,0', 'plughw:9,2'])
            audio.write_melodies(root)
            for name, notes in audio.MELODIES.items():
                with wave.open(str(root / f'{name}.wav')) as wav:
                    self.assertEqual(wav.getframerate(), 48000)
                    self.assertEqual(wav.getnframes(), len(notes) * 8160)

    def test_status_chime_resume(self):
        from unittest.mock import Mock
        def player(*args, **kwargs):
            result=Mock(stdout=io.BytesIO(),returncode=None)
            result.poll.side_effect=lambda: result.returncode
            return result
        for source in ('radio','podcast','youtube','spotify'):
            for event in audio.EVENTS:
                with self.subTest(source=source,event=event), tempfile.TemporaryDirectory() as tmp:
                    service=audio.Audio(Path(tmp))
                    service.settings.update(volume=5,radio_volume=5)
                    service.output_pcm=lambda:'test'
                    service.kind=source
                    old=service.process=player()
                    service.radio=source=='radio'
                    service.monitor.frames=48000*7
                    if source=='podcast':
                        service.pods.current={'id':'item','url':'https://example.org/a.mp3'}
                        service.pods.db['finish']=False
                        service.pods.start=12
                    if source=='youtube':
                        service.decoder=player()
                        service.music_queue=[{'title':'next'}]
                    if source=='spotify':
                        service.music_temp=tempfile.TemporaryDirectory()
                        (Path(service.music_temp.name)/'audio').touch()
                        service.spotify_api=Mock(side_effect=[
                            dict(track={'uri':'song'},paused=False),{},
                            dict(track={'uri':'song'},paused=True),{}])
                    with patch.object(audio.subprocess,'Popen',side_effect=player), patch.object(audio.threading.Thread,'start'):
                        try:
                            self.assertTrue(service.printer_event(event))
                            old.terminate.assert_called_once()
                            self.assertEqual(service.kind,'chime')
                            if event=='start':
                                service.printer_event('pause')
                            service.process.returncode=0
                            service.tick()
                            service.tick()
                            self.assertEqual(service.kind,source)
                            if source=='podcast':
                                self.assertEqual(service.pods.start,19)
                            if source=='youtube':
                                self.assertEqual(service.music_frames,7*48000)
                                self.assertEqual(service.music_queue,[{'title':'next'}])
                            if source=='spotify':
                                self.assertEqual([c.args[0] for c in service.spotify_api.call_args_list],
                                    ['/status','/player/pause','/status','/player/resume'])
                        finally:
                            service.stop_child()

    def test_preview_toggles_current_chime_and_clears_on_exit(self):
        class Player:
            def __init__(self):
                self.stdout = io.BytesIO()
                self.returncode = None

            def poll(self):
                return self.returncode

            def terminate(self):
                self.returncode = 0

            def wait(self, timeout=None):
                return self.returncode

        with tempfile.TemporaryDirectory() as directory:
            service = audio.Audio(Path(directory))
            request = {'action': 'preview', 'event': 'start'}
            with patch.object(audio, 'usb_pcm', return_value='plughw:3,0'), \
                 patch.object(audio.subprocess, 'Popen', side_effect=lambda *args, **kwargs: Player()) as spawn:
                service.command(request)
                self.assertEqual(service.snapshot()['preview_event'], 'start')
                service.command(request)
                self.assertEqual(service.snapshot()['preview_event'], '')
                self.assertEqual(spawn.call_count, 1)
                service.command(request)
                service.process.returncode = 0
                self.assertEqual(service.snapshot()['preview_event'], '')
                service.tick()
                self.assertIsNone(service.process)

    def test_monitor_timing_and_expiry(self):
        monitor = audio.MonitorPCM()
        # A partial final block is padded for the FFT but counts only actual samples.
        raw = bytes([1, 0, 0, 0]) * (48000 + 12)
        with patch.object(audio.time, 'monotonic', return_value=10):
            monitor.drain(io.BytesIO(raw))
            self.assertEqual(monitor.frames, 48012)
            self.assertEqual(len(monitor.frame()), monitor.window_bytes)
        with patch.object(audio.time, 'monotonic', return_value=10.3):
            self.assertEqual(monitor.frame(), b'')

    def test_rejected_radio_switch_preserves_music(self):
        with tempfile.TemporaryDirectory() as d:
            service = audio.Audio(Path(d))
            for player in ('spotify', 'youtube'):
                service.kind = player
                with self.assertRaises(ValueError):
                    service.command(dict(action='radio', station='missing', enabled=True))
                self.assertEqual(service.kind, player)
                with patch.object(service, 'output_pcm', return_value=None):
                    service.command(dict(action='radio', station='357', enabled=True))
                self.assertEqual(service.kind, player)

    def test_same_radio_volume_preserves_stream(self):
        with tempfile.TemporaryDirectory() as d:
            service = audio.Audio(Path(d))
            service.radio, service.kind = True, 'radio'
            with patch.object(service, 'tick'), patch.object(service, 'stop_child') as stop:
                service.command(dict(action='set', key='radio_volume', value=35))
                stop.assert_not_called()
                with self.assertRaises(ValueError):
                    service.command(dict(action='set', key='radio_volume', value=35.0))

    def test_equalizer_settings_and_output(self):
        with tempfile.TemporaryDirectory() as d:
            service = audio.Audio(Path(d))
            flat = audio.audio_outputs(service.settings['equalizer'], .05, 'hw:1')
            self.assertNotIn('-filter_complex', flat)
            for effect in audio.EFFECTS:
                config = dict(effect=effect, bands=[-9, 0, 0, 3, 0, 0, 9])
                service.command(dict(action='set', key='equalizer', value=config))
                self.assertEqual(audio.Audio(Path(d)).settings['equalizer'], config)
                args = audio.audio_outputs(config, .05, 'hw:1')
                graph = args[args.index('-filter_complex') + 1]
                self.assertIn('equalizer=f=1000:t=q:w=1:g=3', graph)
                self.assertIn('volume=0.05,asplit=2', graph)
                self.assertNotIn('-ar', args[:args.index('hw:1')])
            for bad in [None, {}, dict(effect='unknown', bands=[0]*7),
                        dict(effect='normal', bands=[0]*8),
                        dict(effect='normal', bands=[True]*7),
                        dict(effect='normal', bands=[10]*7)]:
                with self.assertRaises(ValueError):
                    service.command(dict(action='set', key='equalizer', value=bad))

    def test_radio_leaves_sample_rate_and_channels_to_stream_and_alsa(self):
        with tempfile.TemporaryDirectory() as directory:
            service = audio.Audio(Path(directory))
            with patch.object(audio, 'usb_pcm', return_value='plughw:3,0'), \
                 patch.object(audio.subprocess, 'Popen') as spawn, \
                 patch.object(audio.threading, 'Thread'):
                service.command({'action': 'radio', 'station': '357', 'enabled': True})
                args = spawn.call_args.args[0]
                self.assertIn('pipe:0', args)
                self.assertNotIn(audio.STATIONS['357'][1], args)
                self.assertEqual(args[args.index('-format_whitelist') + 1], 'mp3,aac')
                args = args[:args.index('plughw:3,0') + 1]
                self.assertNotIn('-ac', args)
                self.assertNotIn('-ar', args)
                self.assertEqual(args[-3:], ['-f', 'alsa', 'plughw:3,0'])

    def test_icy_response_preserves_headers_and_audio(self):
        from unittest.mock import Mock

        connection = Mock()
        connection.makefile.return_value = io.BytesIO(
            b'ICY 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: 5\r\n\r\naudio')
        response = audio.RadioResponse(connection)
        response.begin()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader('Content-Type'), 'audio/mpeg')
        self.assertEqual(response.read(), b'audio')

    def test_removed_stream_can_reappear_with_new_endpoint(self):
        key, url = next(iter(audio.UNAVAILABLE_STREAMS))
        station = {'id': key, 'name': 'Station', 'url': url, 'codec': 'mp3'}
        self.assertIsNone(audio.catalog_station(station))
        replacement = station | {'url': 'https://example.com/replacement.mp3'}
        self.assertEqual(audio.catalog_station(replacement), replacement)

    def test_http_settings_preview_and_radio(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            service = audio.Audio(directory)
            server = audio.ThreadingHTTPServer(('127.0.0.1', 0), audio.Handler)
            server.audio = service
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            url = f'http://127.0.0.1:{server.server_port}'

            def command(body, headers=None):
                request = urllib.request.Request(
                    url + '/command', json.dumps(body).encode(),
                    {'Content-Type': 'application/json'} | (headers or {}))
                with urllib.request.urlopen(request, timeout=4) as response:
                    return json.load(response)

            try:
                with urllib.request.urlopen(url + '/state') as response:
                    self.assertEqual(len(json.load(response)['stations']), len(audio.STATIONS))
                self.assertEqual(command({'action': 'set', 'key': 'start', 'value': 'alarm'})['start'], 'alarm')
                self.assertEqual(audio.Audio(directory).settings['start'], 'alarm')
                with patch.object(service, 'play', return_value=True) as play, \
                     patch.object(audio, 'usb_pcm', return_value='plughw:3,0'):
                    command({'action': 'preview', 'event': 'start'})
                    play.assert_called_with('chime', directory / 'alarm.wav', 55)
                    active = command({'action': 'radio', 'station': 'kexp', 'enabled': True})
                    self.assertTrue(active['radio'])
                    self.assertEqual(active['station'], 'kexp')
                    self.assertTrue(command({'action': 'radio', 'station': 'fip', 'enabled': False})['radio'])
                    play.assert_called_with('radio', audio.STATIONS['kexp'][1], 35)
                    self.assertFalse(command({'action': 'radio', 'enabled': False})['radio'])
                with self.assertRaises(urllib.error.HTTPError) as error:
                    command({'action': 'set', 'key': 'station', 'value': 'http://localhost'})
                self.assertEqual(error.exception.code, 400)
                error.exception.close()
                with self.assertRaises(urllib.error.HTTPError) as error:
                    command({'action': 'radio', 'enabled': True}, {'Origin': 'http://another-host'})
                self.assertEqual(error.exception.code, 403)
                error.exception.close()
            finally:
                server.shutdown()
                thread.join()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
