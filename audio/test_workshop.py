"""U1 Audio workshop features. No physical printer, speaker or microphone required."""
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from test_audio import audio


class CueTest(unittest.TestCase):
    def setUp(self):
        self.cues = audio.WorkshopCues()
        self.settings = dict(audio.DEFAULTS, reminder='call', cooled='drops')

    def observe(self, state, now, temp=55, target=0, busy=False, **stats):
        return self.cues.observe((state, 'ready') if state else None, dict(
            print_stats=stats, heater_bed=dict(temperature=temp, target=target)),
            now, self.settings, busy)

    def test_reminder_once_per_pause_and_delay_during_chime(self):
        self.observe('printing', 0)
        for t in range(1, 121):
            self.assertIsNone(self.observe('paused', t))
        with patch.object(audio.time, 'monotonic', return_value=120):
            self.assertEqual(self.cues.snapshot()['reminder_seconds'], 1)
        self.assertIsNone(self.observe('paused', 121, busy=True))
        self.assertEqual(self.observe('paused', 122), 'reminder')
        self.assertIsNone(self.cues.snapshot()['reminder_seconds'])
        for t in range(123, 268):
            self.assertIsNone(self.observe('paused', t))
        self.observe('printing', 269)
        for t in range(270, 390):
            self.assertIsNone(self.observe('paused', t))
        self.assertEqual(self.observe('paused', 390), 'reminder')

    def test_known_manual_pause_boot_and_cancellation(self):
        for t in range(130):
            self.assertIsNone(self.observe('paused', t))
        self.observe('printing', 131)
        for t in range(132, 260):
            self.assertIsNone(self.observe('paused', t, pause_reason='manual'))
        for state in ('printing', 'complete', 'standby', 'cancelled', 'error'):
            self.observe('printing', 261)
            self.observe('paused', 262)
            self.assertIsNotNone(self.cues.remind_at)
            self.observe(state, 263)
            self.assertIsNone(self.cues.remind_at)
        self.observe('printing', 264)
        self.observe('paused', 265)
        self.observe(None, 266)
        self.assertEqual(self.cues.remind_at, 385)
        self.observe('paused', 276)
        self.assertIsNone(self.cues.remind_at)

    def test_cooled_requires_a_hot_print_then_two_valid_readings(self):
        self.observe('complete', 0, temp=32)
        self.assertIsNone(self.observe('complete', 1, temp=32))
        self.observe('printing', 2, temp=65, target=65)
        self.observe('paused', 3, temp=63)
        self.observe('complete', 4, temp=51, target=40)
        self.assertTrue(self.cues.snapshot()['cooling'])
        for t, temp in enumerate((34, None, 35, 36, 34, 0, 34, math.nan, 34, 35.01, 35), 5):
            self.assertIsNone(self.observe('standby', t, temp=temp))
        self.assertIsNone(self.observe('standby', 16, temp=34, busy=True))
        self.assertEqual(self.observe('standby', 17, temp=34), 'cooled')
        self.assertFalse(self.cues.snapshot()['cooling'])
        self.assertIsNone(self.observe('standby', 18, temp=33))

    def test_cooling_cancels_on_restart_reheat_error_or_missing_job(self):
        for state, target, name, gap in (('printing',0,'a',1), ('error',0,'a',1),
                                         ('cancelled',0,'a',1), ('standby',50,'a',1),
                                         ('standby',0,'b',1), ('complete',0,'a',12)):
            self.setUp()
            self.observe('printing', 0, filename='a')
            self.observe('complete', 1, filename='a')
            self.observe(state, 1+gap, target=target, filename=name)
            for i in range(2, 6):
                self.assertIsNone(self.observe('standby', i+gap, temp=27))
            self.assertFalse(self.cues.cooling)
        self.observe('printing', 20, temp=22)
        for t in range(21, 28):
            self.assertIsNone(self.observe('complete', t, temp=22))

    def test_read_only_query_keeps_status_for_cues(self):
        status = dict(print_stats=dict(state='paused', filename='a', pause_reason='runout'),
                      webhooks=dict(state='ready'), heater_bed=dict(temperature=41, target=0))
        data = {}
        with patch.object(audio.urllib.request, 'urlopen', return_value=reply(status=status)) as call:
            self.assertEqual(audio.moonraker_state(None, details=data), ('paused','ready'))
        self.assertEqual(data, status)
        self.assertIn('heater_bed=temperature,target', call.call_args.args[0])

    def test_threshold_edit_and_heater_changes(self):
        self.observe('printing', 0)
        self.observe('complete', 1, temp=50, target=40)
        self.cues.setting_changed('bed_threshold', 42)
        self.settings['bed_threshold'] = 42
        self.assertIsNone(self.observe('standby', 2, temp=41, target=40))
        self.assertIsNone(self.observe('standby', 3, temp=41))
        self.assertEqual(self.observe('standby', 4, temp=41), 'cooled')
        self.observe('printing', 5)
        self.observe('complete', 6, temp=50, target=35)
        self.observe('complete', 7, temp=48, target=50)
        self.assertFalse(self.cues.cooling)
        self.observe('printing', 8)
        self.observe('complete', 9, temp=48)
        self.cues.setting_changed('bed_threshold', 55)
        self.assertFalse(self.cues.cooling)

    def test_disabled_defaults_and_shutdown_never_replay(self):
        self.settings = audio.DEFAULTS.copy()
        self.observe('printing', 0)
        for t in range(1, 125):
            self.assertIsNone(self.observe('paused', t))
        self.observe('complete', 125)
        self.assertFalse(self.cues.cooling)
        self.settings.update(reminder='call', cooled='drops')
        self.observe('printing', 126)
        self.observe('paused', 127)
        self.cues.observe(('paused','shutdown'), {}, 128, self.settings)
        self.assertIsNone(self.cues.remind_at)
        self.observe('complete', 129)
        self.assertFalse(self.cues.cooling)


def reply(**kwargs):
    return io.BytesIO(json.dumps(dict(result=kwargs)).encode())


def signal(amplitude=4096, freq=375):
    return [int(amplitude * math.sin(math.tau * freq * i / 16000)) for i in range(512)]


def measure(samples):
    reducer = audio.FanSpectrum()
    for _ in range(reducer.windows):
        reducer.feed(samples[:190])
        reducer.feed(samples[190:])
    return reducer.result()


class SpectrumTest(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, 'memfd_create'), 'requires an in-memory ALSA source on Linux')
    def test_virtual_alsa_input(self):
        import ctypes.util
        if not ctypes.util.find_library('asound'):
            self.skipTest('libasound not installed')
        # A separate process keeps the ALSA configuration isolated. Both the
        # synthetic input and the device definition live only in anonymous RAM.
        script = """
import os, struct, math, json, runpy
service = runpy.run_path('u1-audio.py')
source = os.memfd_create('test-tone')
config = os.memfd_create('alsa-test')
os.environ['ALSA_CONFIG_PATH'] = f'/proc/self/fd/{config}'
os.write(config, ('pcm.simulated { type file slave.pcm { type null } format "raw" '
                  'file "/dev/null" infile "/proc/self/fd/%s" }' % source).encode())
os.lseek(config, 0, 0)
tone = [int(4096 * math.sin(math.tau * 375 * i / 16000)) for i in range(512)]
os.write(source, struct.pack('<512h', *tone) * 48)
os.lseek(source, 0, 0)
print(json.dumps(service['check_microphone']('simulated', service['FanSpectrum']())))
"""
        output = subprocess.check_output([sys.executable, '-B', '-c', script],
                                         cwd=Path(__file__).parent, timeout=6)
        measurement = json.loads(output)
        self.assertAlmostEqual(measurement['level'], -21.1, delta=.15)
        self.assertEqual(measurement['bands'].index(max(measurement['bands'])), 2)

    def test_band_level_and_gain(self):
        for band, frequency in enumerate([94, 187.5, 375, 750, 1500, 4500]):
            result = measure(signal(freq=frequency))
            self.assertEqual(result['bands'].index(max(result['bands'])), band)
            self.assertAlmostEqual(result['level'], -21.1, delta=.3)
        self.assertAlmostEqual(measure(signal(8192))['level']-measure(signal())['level'],6,delta=.1)

    def test_silence_dc_and_clipping_are_not_references(self):
        for samples in ([0]*512, [9000]*512, [-32768,32767]*256):
            with self.assertRaisesRegex(ValueError,'signal'):
                measure(samples)

    def test_fan_objects_and_speed_only_fallback(self):
        status = {'webhooks': dict(state='ready'), 'print_stats': dict(state='complete'),
                  'fan': dict(speed=0), 'fan_generic cavity_fan': dict(speed=.3),
                  'heater_fan hotend': dict(speed=.6, rpm=3000)}
        def read():
            with patch.object(audio.urllib.request, 'urlopen', side_effect=[
                    reply(objects=list(status)+['extruder']), reply(status=status)]) as call:
                result = audio.fan_conditions()
                url = urlsplit(call.call_args.args[0])
                self.assertEqual(url.path, '/printer/objects/query')
                self.assertEqual(parse_qs(url.query)['fan_generic cavity_fan'], ['speed,rpm'])
                self.assertNotIn('extruder', url.query)
                return result
        self.assertEqual(read(), {'fan_generic cavity_fan':[.3,None],'heater_fan hotend':[.6,3000]})
        status['print_stats']['state'] = 'paused'
        with self.assertRaisesRegex(ValueError, 'idle'):
            read()
        status['print_stats']['state'] = 'standby'
        status['heater_fan hotend']['rpm'] = 0
        with self.assertRaisesRegex(ValueError, 'unstable'):
            read()
        status['heater_fan hotend']['speed'] = status['fan_generic cavity_fan']['speed'] = 0
        with self.assertRaisesRegex(ValueError, 'telemetry'):
            read()


class WorkshopTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.audio = audio.Audio(self.data)
        self.check = self.audio.fan_check
        self.source = dict(id='a'*64, port_id='b'*64, pcm='plughw:0,0')
        self.speed = {'fan':[.5, 1800]}
        for key, result in [('usb_endpoints',[self.source]), ('fan_conditions',self.speed),
                            ('check_microphone',dict(level=-30, bands=[-48]*6))]:
            mocker = patch.object(audio,key,return_value=result)
            setattr(self, key, mocker.start())
            self.addCleanup(mocker.stop)

    def test_settings_preview_quiet_and_disabled_by_default(self):
        a = self.audio
        self.assertEqual([a.settings[k] for k in audio.OPTIONAL_CUES], ['off']*2)
        for temp in (True, 20, 81, -2, 35.0, '30'):
            with self.assertRaises(ValueError):
                a.save('bed_threshold', temp)
        a.save('bed_threshold',42)
        a.save('quiet_mode',True)
        a.play = Mock(return_value=True)
        for key, sound in [('reminder','call'), ('cooled','drops')]:
            self.assertFalse(a.printer_event(key))
            a.command(dict(action='set', key=key, value=sound))
            a.command(dict(action='preview', event=key))
            a.play.assert_called_with('chime', self.data/(sound+'.wav'), 5)
            self.assertTrue(a.printer_event(key))
        a.cues.cooling=True
        a.cues.remind_at=140
        a.save('reminder','off')
        a.save('cooled','off')
        self.assertFalse(a.cues.cooling)
        self.assertIsNone(a.cues.remind_at)
        self.assertEqual(audio.Audio(self.data).settings['bed_threshold'],42)
        self.check_microphone.assert_not_called()

    def test_reference_is_aggregate_only_persists_and_can_be_forgotten(self):
        self.assertEqual(self.check.run(self.audio,'compare'),{'problem':'changed'})
        self.check_microphone.assert_not_called()
        old = set(self.data.iterdir())
        ref = self.check.run(self.audio,'reference')['reference']
        self.assertEqual(set(self.data.iterdir())-old, {self.check.path})
        self.assertEqual(set(ref), {'input','version','bands','level','fans'})
        self.assertEqual(self.check.run(self.audio,'reference'),{'problem':'changed'})
        restarted = audio.Audio(self.data)
        self.source['pcm']='plughw:2,0'
        self.check_microphone.return_value=dict(level=-24,bands=[-42]*6)
        result = restarted.fan_check.run(restarted, 'compare')
        self.assertEqual(result['current']['level'] - result['reference']['level'], 6)
        self.assertEqual(json.loads(self.check.path.read_text()), ref)
        self.assertIsNone(restarted.fan_check.run(restarted,'forget')['reference'])
        self.assertFalse(self.check.path.exists())
        self.assertEqual(self.check_microphone.call_count, 2)

    def test_refuses_changed_fan_mic_and_playback(self):
        self.check.run(self.audio,'reference')
        self.check_microphone.reset_mock()
        for other in ({'fan':[.5,2000]},{'fan':[.5,None]},{'fan':[.6,1800]},{'other':[.5,1800]}):
            self.fan_conditions.return_value=other
            self.assertEqual(self.check.run(self.audio,'compare')['problem'],'unstable')
        self.fan_conditions.return_value=self.speed
        self.source['id']='f'*64
        self.assertEqual(self.check.run(self.audio,'compare')['problem'],'input')
        self.source['id']='a'*64
        self.audio.kind='podcast'
        self.assertEqual(self.check.run(self.audio,'compare')['problem'],'idle')
        self.check_microphone.assert_not_called()

    def test_changes_during_measurement_discard_result_and_release_lock(self):
        with self.check.lock:
            self.assertEqual(self.check.run(self.audio,'reference')['problem'],'busy')
        self.fan_conditions.side_effect=[self.speed,{'fan':[.2,1750]}]
        self.assertEqual(self.check.run(self.audio,'reference')['problem'],'unstable')
        self.fan_conditions.side_effect=None
        def interrupted(*args):
            self.audio.monitor=audio.MonitorPCM()
            return dict(level=-24,bands=[-42]*6)
        self.check_microphone.side_effect=interrupted
        self.assertEqual(self.check.run(self.audio,'reference')['problem'],'changed')
        self.assertFalse(self.check.path.exists())
        self.assertFalse(self.check.lock.locked())

    def test_invalid_reference_is_ignored(self):
        for raw in ('{', 'null', '{"version":1,"input":"abc","fans":{"fan":[0.4,0]},"bands":[]}'):
            self.check.path.write_text(raw)
            self.assertIsNone(audio.FanCheck(self.data).reference)

    def test_no_capture_for_unknown_ops_or_absent_input_and_no_write_on_failure(self):
        with self.assertRaises(ValueError):
            self.check.run(self.audio, 'start')
        self.usb_endpoints.return_value = []
        self.assertEqual(self.check.run(self.audio, 'reference')['problem'], 'input')
        self.check_microphone.assert_not_called()
        self.usb_endpoints.return_value = [self.source]
        self.check_microphone.side_effect = OSError(audio.errno.EBUSY, 'busy')
        self.assertEqual(self.check.run(self.audio, 'reference')['problem'], 'busy')
        self.assertFalse(self.check.path.exists())
        self.assertFalse(self.check.lock.locked())


if __name__ == '__main__':
    unittest.main()
