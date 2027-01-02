import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import discovery_budget as b
from movie_http import Client


class Budget(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'daily.db'
        self.day = b.today()
        env = patch.dict('os.environ', {'GITHUB_ACTIONS': ''})
        env.start()
        self.addCleanup(env.stop)

    def test_cold_restart_interrupt_and_shared_limits(self):
        with self.assertRaises(b.Stop):
            b.Meter(self.day, path=self.path).debit('ai', 0)
        b.open_day(dict(ai=59, vpn=78), self.path)
        client = Client()
        client.meter = b.Meter(self.day, path=self.path)
        b.bind(client, 'ai', self.day, 0)
        with patch('movie_http.resolve', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            client.one('https://example.org/robots.txt','robots',{})
        cold = b.Meter(self.day, path=self.path)
        with self.assertRaises(b.Stop):
            cold.debit('ai', 0)
        cold.debit('vpn', 79)
        with self.assertRaises(b.Stop):
            cold.debit('vpn', 0)
        with self.assertRaises(sqlite3.IntegrityError):
            b.open_day(dict(ai=0, vpn=0), self.path)

    def test_seal_is_final_even_if_runner_dies(self):
        b.open_day(dict(ai=48, vpn=50), self.path)
        for ai,vpn in [(13,30),(12,31),(0,0),(True,1)]:
            with self.assertRaises(b.Stop):
                b.transaction(self.path,self.day,reserve=dict(ai=ai,vpn=vpn))
        grant = b.transaction(self.path,self.day,reserve=dict(ai=1,vpn=30))
        meter = b.Meter(self.day,grant)
        meter.debit('ai',0)
        with self.assertRaises(b.Stop):
            meter.debit('ai',0)
        with self.assertRaises(b.Stop):
            b.transaction(self.path,self.day,reserve=dict(ai=1,vpn=1))
        with self.assertRaises(b.Stop):
            b.transaction(self.path,self.day,kind='vpn')
        with patch.object(b,'today',return_value='2099-12-31'), self.assertRaises(b.Stop):
            meter.debit('vpn',0)

    def test_joint_meter_and_zero_network(self):
        import discovery_acceptance as audit
        grant = dict(id='joint-'+self.day,day=self.day,spent=dict(ai=57,vpn=77),reserve=dict(ai=3,vpn=3))
        meter = b.Meter(self.day,grant)
        with patch.object(audit,'OUT',self.path.parent), patch.object(audit,'resolve',return_value=[]) as dns, \
                patch('movie_http.resolve',side_effect=ValueError('non-public DNS')), \
                patch('socket.socket.connect',side_effect=AssertionError('offline only')):
            self.assertEqual(audit.audit('ai',0,meter)['requests'],0)
            dns.assert_not_called()
            for kind in ('ai','vpn'):
                report = audit.audit(kind,3,meter)
                self.assertTrue(report['integrity'])
                self.assertEqual(report['requests'],3)
                self.assertEqual(meter.counts[kind],3)
                self.assertEqual(report['benefits'],0)
                with self.assertRaises(b.Stop):
                    meter.debit(kind,0)

    def test_push_only_no_replay(self):
        file = f'{b.REQUESTS}/{self.day}.json'
        env = dict(GITHUB_ACTIONS='true', GITHUB_EVENT_NAME='push', GITHUB_RUN_ATTEMPT='1',
                   GITHUB_REF='refs/heads/'+b.BRANCH, GITHUB_REPOSITORY='ryuusyouhi/Coda-LX-Music-Monitor',
                   GITHUB_SHA='head', PREVIOUS_SHA='base', PUSH_FORCED='false', PUSH_CREATED='false')
        grant = dict(id='joint-'+self.day,day=self.day,spent=dict(ai=0,vpn=0),reserve=b.TRIAL)
        replies = ['false','head','base','A\t'+file,'','100644 blob object',json.dumps(grant,sort_keys=True)]
        with patch.object(b,'git',side_effect=replies):
            self.assertEqual(b.authorize(env),grant)
        for index, bad in [(0,'true'),(2,'other'),(3,'M\t'+file),(4,'old')]:
            changed = replies.copy()
            changed[index] = bad
            with patch.object(b,'git',side_effect=changed), self.assertRaises(b.Stop):
                b.authorize(env)
        for key, bad in [('GITHUB_RUN_ATTEMPT','2'),('GITHUB_REF','refs/heads/main')]:
            with self.assertRaises(b.Stop):
                b.authorize({**env,key:bad})


if __name__ == '__main__':
    unittest.main()
