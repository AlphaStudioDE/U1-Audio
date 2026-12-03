import os
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('audio', Path(__file__).with_name('u1-audio.py'))
audio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio)


class AutoConnectTest(unittest.TestCase):
    def test_restart_usb_and_late_reply(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mac = 'AB:CD:EF:01:02:03'
            service = audio.Audio(root)
            service.bluetooth.address = mac
            handler = SimpleNamespace(server=SimpleNamespace(audio=service))
            audio.Handler.bluetooth_command(handler, dict(action='auto', enabled=True))
            service = audio.Audio(root)
            handler.server.audio = service
            with patch.object(service.bluetooth, 'operate', return_value={'address': mac}):
                service.reconnect_once()
            self.assertEqual(service.bluetooth.address, mac)

            async def late_reply(*args):
                audio.Handler.bluetooth_command(handler, dict(action='usb'))
                return {'address': mac}

            with patch.object(service.bluetooth, 'operate', side_effect=late_reply):
                service.reconnect_once()
            self.assertIsNone(service.bluetooth.address)
            self.assertFalse(audio.Audio(root).settings['reconnect_address'])

    @unittest.skipIf(os.name == 'nt', 'Linux sysfs interface names contain a colon')
    def test_targeted_recovery(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(audio.time, 'sleep'):
            root = Path(directory)
            device = root / 'devices/3-1'
            driver = root / 'drivers/btusb'
            controller = driver / '3-1:1.0/bluetooth/hci1'
            device.mkdir(parents=True)
            controller.mkdir(parents=True)
            (device / 'idVendor').write_text('2357')
            (device / 'idProduct').write_text('0604')
            for name in ('rtl8761bu_fw.bin', 'rtl8761bu_config.bin'):
                (root / name).write_bytes(b'test')
            (controller / 'address').write_text('AB:CD:EF:01:02:03')
            audio.recover_ub500(root, root)
            self.assertFalse((driver / 'unbind').exists())
            (controller / 'address').unlink()
            audio.recover_ub500(root, root)
            for operation in ('bind', 'unbind'):
                self.assertEqual((driver / operation).read_text(), '3-1:1.0')
