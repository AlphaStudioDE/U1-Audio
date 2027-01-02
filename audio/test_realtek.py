import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from build_service import service_bytes

SOURCE = Path(__file__).parent


class RealtekTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        code = service_bytes(SOURCE)
        cls.app = {'__name__': 'packaged_audio', '__file__': str(SOURCE / 'u1-audio.py')}
        exec(compile(code, 'packaged_audio', 'exec'), cls.app)
        for line in (SOURCE / 'realtek/LICENCE.rtlwifi-firmware.txt').read_bytes().splitlines():
            if line:
                assert b'# ' + line in code

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fw = self.root / 'rtl_bt'
        self.install = self.app['install_ub500_files']

    def test_offline_and_existing(self):
        self.install(self.fw)
        for name in self.app['UB500_FILES']:
            self.assertEqual((self.fw / name).read_bytes(), (SOURCE / 'realtek' / name).read_bytes())
        (self.fw / 'rtl8761bu_fw.bin').write_bytes(b'local firmware')
        self.install(self.fw)
        self.assertEqual((self.fw / 'rtl8761bu_fw.bin').read_bytes(), b'local firmware')

    def test_corrupt_blob(self):
        with patch.dict(self.app['UB500_FILES'], {'rtl8761bu_config.bin': ('bad', b'00000')}):
            with self.assertRaises(OSError):
                self.install(self.fw)
        self.assertFalse(self.fw.exists())

    def test_read_only(self):
        with patch('os.link', side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                self.install(self.fw)
        self.assertFalse(list(self.fw.iterdir()))

    def test_targeted_hotplug(self):
        # Map sysfs colon to underscore for Windows tests.
        device = self.root / 'devices/1-2'
        device.mkdir(parents=True)
        for name, value in [('idVendor', '2357'), ('idProduct', 'ffff'), ('devnum', '7')]:
            (device / name).write_text(value)
        driver = self.root / 'drivers/btusb'
        ctrl = driver / '1-2_1.0/bluetooth/hci0'
        ctrl.mkdir(parents=True)
        seen = set()
        def poll():
            self.app['recover_ub500'](self.root, self.fw, seen)
        join = Path.__truediv__
        def remap(path, key):
            return join(path, '1-2_1.0' if key == '1-2:1.0' else key)
        with patch.object(Path, '__truediv__', remap), patch('time.sleep') as delay:
            poll()
            self.assertFalse(self.fw.exists())
            (device / 'idProduct').write_text('0604')
            poll()
            poll()
            self.assertTrue((self.fw / 'rtl8761bu_fw.bin').is_file())
            self.assertEqual((driver / 'bind').read_text(), '1-2:1.0')
            self.assertEqual(delay.call_count, 1)
            (device / 'devnum').write_text('8')
            (ctrl / 'address').write_text('AB:CD:EF:01:02:03')
            poll()
            self.assertEqual(delay.call_count, 1)
            (device / 'devnum').write_text('9')
            (ctrl / 'address').write_text('00:00:00:00:00:00')
            poll()
            self.assertEqual(delay.call_count, 2)
