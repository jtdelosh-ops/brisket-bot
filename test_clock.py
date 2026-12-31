import json
import tempfile
from pathlib import Path
import unittest
import cook_clock as c


class TimerTests(unittest.TestCase):
    def setUp(self):
        self.s = dict(cook='cook-20250210-080000.csv',start=c.epoch('2025-02-10T05:00:00-05:00'),finished=None)
        self.now = c.epoch('2025-02-10T08:43:21-05:00')

    def test_confirmed_start(self):
        self.assertTrue(c.valid(self.s,self.now))
        self.assertEqual(c.project(self.s,{},self.now)['elapsed'],'03:43:21')
        self.assertEqual(c.display(90061),'25:01:01')
        self.assertFalse(c.valid(dict(self.s,start=self.now+2),self.now))

    def test_ages(self):
        f=dict(cook=self.s['cook'],online=True,probe=176,cavity=None,probe_at=self.now-75,cavity_at=0)
        d=c.project(self.s,f,self.now)
        self.assertEqual(d['probe'],'176°F')
        self.assertEqual(d['cavity'],'—')
        for change in [dict(online=False),dict(cook='other')]:
            self.assertEqual(c.project(self.s,dict(f,**change),self.now)['probe'],'—')

    def test_local_restart(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'clock.json'
            c.save(dict(self.s,guesses={'10':123}),p)
            self.assertEqual(c.load(p),self.s)
            self.assertEqual(c.project(c.load(p),{},self.now+600)['elapsed'],'03:53:21')

    def test_discord_finish_and_scope(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'100-200.json'
            p.write_text(json.dumps(dict(self.s,channel=22,finished=self.now-120,guesses={'10':123})))
            shared = c.bot_clock(self.s['cook'],self.now,p.parent)
            self.assertNotIn('guesses',shared)
            self.assertIsNone(c.bot_clock('another',self.now,p.parent))
            d=c.project(shared,{},self.now)
            self.assertEqual(d['elapsed'],'03:41:21')
            self.assertIn('00:02:00',d['note'])
            p.write_text(json.dumps(dict(self.s,channel=None)))
            self.assertIsNone(c.bot_clock(self.s['cook'],self.now,p.parent))


if __name__=='__main__':
    unittest.main()
