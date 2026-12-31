"""Exercise the release layout and the monitor-to-bot contract offline."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import bot
import connect
import cook
import cook_clock
import monitor
from chart import chart


class Integration(unittest.TestCase):
    def test_prompt_constructs_window_without_workspace_helpers(self):
        with patch.object(connect.tk, 'Tk', side_effect=RuntimeError('form reached')) as create:
            with self.assertRaisesRegex(RuntimeError, 'form reached'):
                connect.ask()
            create.assert_called_once_with()

    def test_paths(self):
        root = Path(monitor.__file__).resolve().parent
        self.assertEqual(cook.DATA, root / 'data')
        self.assertEqual(bot.LOCAL, root / '.local')
        self.assertEqual(cook_clock.LOCAL, bot.LOCAL)

    def test_masked_entry_validation_and_error_filter(self):
        self.assertEqual(connect.validate('demo-app', 'demo-value'), '')
        self.assertTrue(connect.validate('demo-app', '******'))
        self.assertTrue(connect.validate('demo-app', 'demo-app'))
        self.assertEqual(connect.classify(io.BytesIO(b'{"error":"invalid_client"}')), 'invalid_client')
        self.assertEqual(connect.classify(io.BytesIO(b'{"error":"private detail"}')), 'unspecified')

    def test_one_poll(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            captured = io.StringIO()
            now = monitor.dt.datetime.now().astimezone()
            services = [
                dict(serviceType=monitor.PREFIX+'service.temperature',
                     domainType=monitor.PREFIX+'domain.measurement',
                     serviceDeviceType=monitor.PREFIX+'device.'+part,
                     state={'fahrenheit': value}, lastStateTime=now.isoformat())
                for part, value in [('probe', 166), ('smoker', 245)]
            ]
            devices = {'devices':[{'deviceType': monitor.DEVICE,'deviceId':'example'}]}
            detail = dict(presence='ONLINE', services=services)

            def after_poll(seconds):
                self.assertEqual(seconds, 60)
                f = cook.read_feed(out)
                self.assertEqual((f['probe'],f['cavity']), (166,245))
                self.assertNotIn('eta', f)
                self.assertEqual(chart(f['cook'],out).read(8), b'\x89PNG\r\n\x1a\n')
                self.assertTrue((out/'dashboard.html').is_file())
                raise KeyboardInterrupt

            with (
                patch.object(monitor.sys, 'argv', ['monitor.py','--output',tmp]),
                patch.object(monitor, 'SmartHQ') as api,
                patch.object(monitor.webbrowser, 'open'),
                patch.object(monitor.time, 'sleep', side_effect=after_poll),
                patch.object(connect, 'ask', return_value=['sample-id','sample-value']),
                redirect_stdout(captured)
            ):
                api.return_value.get.side_effect = [devices,detail]
                connect.run()
                self.assertEqual([c.args[0] for c in api.return_value.get.call_args_list],
                                 ['/device','/device/example'])
            self.assertIn('166°F', captured.getvalue())
            self.assertFalse(cook.read_feed(out)['online'])
            for path in out.iterdir():
                self.assertNotIn(b'sample-value',path.read_bytes())
            self.assertNotIn('sample-value',captured.getvalue())
