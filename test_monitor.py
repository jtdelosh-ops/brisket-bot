import datetime as dt
import unittest
from monitor import read_sample, trend, temperature, dashboard, DEVICE, PREFIX


def sample(i, temp, *, stale=False, presence='ONLINE'):
    now = dt.datetime(2025, 1, 15, 13, 0, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=i)
    stamp = (now - dt.timedelta(minutes=20 if stale else 0)).isoformat()
    def svc(kind, f):
        return {'serviceType': PREFIX+'service.temperature', 'domainType': PREFIX+'domain.measurement',
                'serviceDeviceType': PREFIX+'device.'+kind, 'state': {'fahrenheit': f}, 'lastStateTime': stamp}
    return read_sample({'deviceType': DEVICE, 'presence': presence, 'services': [svc('probe',temp),svc('smoker',250)]},now)


class Tests(unittest.TestCase):
    def test_parser(self):
        s=sample(0,163)
        self.assertEqual(s['probe_f'],163)
        self.assertEqual(s['cavity_f'],250)
        self.assertEqual(s['status'],'live')
        self.assertEqual(temperature({'state': {'celsius': 75}}),167)
        self.assertIsNone(temperature({'state':{'disabled':True,'fahrenheit':200}}))

    def test_insufficient_data(self):
        self.assertIsNone(trend([sample(0,163)],203)[1])

    def test_stall_and_rise(self):
        stalled=[sample(i,166+i/60) for i in range(41)]
        self.assertTrue(trend(stalled,203)[0].startswith('Possible stall'))
        rising=[sample(i,155+i/2) for i in range(41)]
        status,rate,eta=trend(rising,203)
        self.assertEqual(status,'Temperature rising')
        self.assertEqual(rate,30)
        self.assertAlmostEqual(eta,.93,places=2)

    def test_stale_or_offline(self):
        self.assertEqual(sample(0,163,stale=True)['status'],'stale reading')
        self.assertEqual(sample(0,163,presence='OFFLINE')['status'],'offline')
        self.assertIsNone(trend([sample(0,163,stale=True)],203)[1])
        self.assertEqual(sample(0,163,presence='UNKNOWN')['status'],'unverified presence')

    def test_gaps_do_not_trigger_stall(self):
        gapped=[sample(i,165) for i in [0,10,20,30,40]]
        self.assertIsNone(trend(gapped,203)[1])
        self.assertFalse(trend(gapped,203)[0].startswith('Possible stall'))

    def test_dashboard(self):
        page=dashboard([sample(0,163)],'<smoker>',203,'Collecting',None,None)
        self.assertIn('163°F',page)
        self.assertIn('&lt;smoker&gt;',page)
        self.assertIn('polyline',page)


if __name__=='__main__':
    unittest.main()
