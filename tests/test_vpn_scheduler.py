from pathlib import Path
import sys
import sqlite3
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import update_vpn as vpn

class Scheduler(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row
        for f in sorted(vpn.ROOT.glob('migrations/001*_vpn*.sql')):
            self.db.executescript(f.read_text(encoding='utf8'))
        vpn.jobs.prepare(self.db)

    def test_classes(self):
        for path,kind in {'':'airport','free':'free_plan','news':'announcement','offers':'offer',
                          'pricing':'paid_plan','about':'subpage','guide':'tutorial','download':'software',
                          'links':'navigation','private/x':'blocked'}.items():
            self.assertEqual(vpn.jobs.classify('https://example.org/'+path,{'example.org':'airport'}),kind)
        self.assertEqual(vpn.jobs.classify('https://github.com/example/project',{}),'repository')
        self.assertEqual(vpn.jobs.classify('https://127.0.0.1/',{}),'blocked')

    def test_priority_and_queue_fairness(self):
        vpn.seed(self.db)
        homes=[r[0] for r in self.db.execute("select official_url from vpn_services order by service_type")]
        known=homes[0].rstrip('/')+'/'
        linked='https://example.net/'
        other='https://example.org/about'
        vpn.pipeline.observe(self.db,linked,vpn.pipeline.DIRECTORY,'directory',vpn.now())
        sources={other:(None,'candidate'), 'https://example.com/':(None,'candidate')}
        for path in ['news','pricing','offers','free','plans','promotions']:
            sources[known+path]=(None,'candidate')
        sources[linked]=(None,'candidate')
        client=SimpleNamespace(used=0,budget=6)
        report={}
        checked=[]
        for url in vpn.jobs.schedule(self.db,sources,vpn.now(),client,report):
            checked.append(url)
            client.used+=1
        self.assertEqual(checked,[linked,known+'pricing',known+'offers',known+'free',known+'plans',other])
        self.assertEqual(report['priority_checked']['corroboration_lead'],1)
        for service in ('vpn','airport'):
            self.assertEqual(vpn.jobs.priority(known, {vpn.urlsplit(known).hostname:service},set())[0],0)

    def test_new_issuer_preempts_backlog(self):
        sources={f'https://example.org/topic/{i}':(None,'candidate') for i in range(60)}
        sources[vpn.pipeline.DIRECTORY]=(None,'directory')
        home='https://issuer.example.org/'
        client=SimpleNamespace(used=0,budget=5)
        report={}
        seen=[]
        for u in vpn.jobs.schedule(self.db,sources,vpn.now(),client,report):
            client.used+=1
            seen.append(u)
            if u==vpn.pipeline.DIRECTORY:
                vpn.pipeline.observe(self.db,home,u,'directory',vpn.now())
                self.db.execute("insert into vpn_leads(url,origin,kind,first_seen,last_seen) values(?,?,'directory','a','a')",(home,u))
                report['new_targets']=True
        self.assertEqual(seen[2],home)
        self.assertEqual(seen.count(home),1)

    def test_balanced(self):
        sources={f'https://h{i}.example.org/{kind}':(sid,kind) for i in range(90)
                 for sid,kind in [(None,'candidate'),(None,'rss'),('x','official'),(None,'fx')]}
        client=SimpleNamespace(used=0,budget=80)
        report={}
        for _ in vpn.jobs.schedule(self.db,sources,vpn.now(),client,report):
            client.used+=1
        self.assertEqual(report['allocation'],dict(verify=32,discover=24,update=16,retry=8))

    def test_transfer_and_timeout(self):
        sources={f'https://example.org/{i}':(None,'candidate') for i in range(10)}
        sources.update({f'https://other.example.org/{i}':(None,'candidate') for i in range(10)})
        client=SimpleNamespace(used=0,budget=8)
        report={}
        seen=[]
        for url in vpn.jobs.schedule(self.db,sources,vpn.now(),client,report):
            client.used+=1
            seen.append(url)
            if len(seen)==1:
                self.db.execute("insert into vpn_sources(url,error) values(?,'TimeoutError')",(url,))
        self.assertEqual(report['allocation']['verify'],8)
        self.assertEqual(sum('other.' in u for u in seen),7)

    def test_backoff(self):
        url='https://example.org/'
        for day,due in [('01','02'),('02','04')]:
            vpn.jobs.record(self.db,url,'2027-01-'+day+'T00:00:00Z','TimeoutError',{},False)
            self.assertEqual(self.db.execute('select due from vpn_jobs').fetchone()[0][8:10],due)
        vpn.jobs.record(self.db,url,vpn.now(),'insufficient first-party evidence',{},False)
        self.assertEqual(self.db.execute('select status from vpn_jobs').fetchone()[0],'insufficient')

if __name__=='__main__':
    unittest.main()
