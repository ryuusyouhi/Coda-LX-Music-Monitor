from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import subprocess
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import vpn_stage as stage
import update_vpn as vpn


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return db


class Stage(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=stage.Local(self.root/'store')
        self.source=self.root/'source'
        with closing(connect(self.source)) as db:
            for f in sorted(vpn.ROOT.glob('migrations/001*_vpn*.sql')):
                db.executescript(f.read_text(encoding='utf8'))
            vpn.seed(db)
            self.initial=db.execute("select count(*) from vpn_leads").fetchone()[0]
            for _ in range(2):
                db.executemany("""insert or ignore into vpn_leads(url,origin,kind,first_seen,last_seen)
                    values(?,'https://directory.example.org/','directory','2026','2026')""",
                    [(f'https://host{i}.example.org/',) for i in range(778)])
            vpn.jobs.prepare(db)
        self.key=stage.save(self.store,self.source,'')

    def test_fail_closed(self):
        empty=stage.Local(self.root/'empty')
        with self.assertRaises(ValueError):
            stage.restore(empty,self.root/'new')
        with patch.dict('os.environ',{'VPN_TEST_BUCKET':'production','VPN_TEST_ENDPOINT':'https://example.org'}):
            with self.assertRaises(ValueError):
                stage.TestBucket()

    def test_scan_interrupted(self):
        def interrupt(client,*args,**kwargs):
            client.used+=1
            raise KeyboardInterrupt
        with closing(connect(self.source)) as db, patch.object(vpn.Client,'one',interrupt):
            with self.assertRaises(KeyboardInterrupt):
                vpn.scan(db)
        stage.save(self.store,self.source,self.key)
        dest=self.root/'resume'
        stage.restore(self.store,dest)
        with closing(connect(dest)) as db:
            self.assertEqual(db.execute("select json_extract(report,'$.requests') from vpn_runs order by id desc limit 1").fetchone()[0],1)
            self.assertEqual(db.execute("select count(*) from vpn_leads").fetchone()[0],self.initial+778)

    def test_two_independent_processes_and_requeue(self):
        urls=[f'https://host{i}.example.org/' for i in range(4)]
        with closing(connect(self.source)) as db, db:
            db.execute("update vpn_leads set status='confirmed' where url=?",(urls[0],))
            vpn.jobs.record(db,urls[0],'2027-01-01T00:00:00Z',None,{},True)
            vpn.jobs.record(db,urls[1],'2027-01-01T00:00:00Z','insufficient first-party evidence',{},False)
            vpn.jobs.record(db,urls[2],'2027-01-01T00:00:00Z','TimeoutError',{},False)
            vpn.pipeline.observe(db,urls[1],urls[0],'directory',vpn.now())
            db.execute("insert into vpn_leads(url,origin,kind,first_seen,last_seen) values('https://github.com/topics/vpn','directory','github','a','a')")
            vpn.jobs.prepare(db)
        base=stage.save(self.store,self.source,self.key)
        command="""
from pathlib import Path
import sqlite3, sys
from contextlib import closing
import vpn_jobs, vpn_stage
store=vpn_stage.Local(Path(sys.argv[1]))
path=Path(sys.argv[2])
base=vpn_stage.restore(store,path)
with closing(sqlite3.connect(path)) as db:
    db.row_factory=sqlite3.Row
    for _ in range(2):
        db.execute("insert or ignore into vpn_leads(url,origin,kind,first_seen,last_seen) values('https://new.example.org/','test','candidate','a','a')")
        vpn_jobs.prepare(db)
vpn_stage.save(store,path,base)
"""
        for i in range(2):
            subprocess.run([sys.executable,'-B','-c',command,str(self.store.folder),str(self.root/f'worker{i}')],
                           cwd=vpn.ROOT/'scripts',check=True)
        self.assertNotEqual(base,stage.latest(self.store))
        dest=self.root/'audit'
        stage.restore(self.store,dest)
        with closing(connect(dest)) as db:
            self.assertEqual(db.execute("select count(*) from vpn_candidate_ids").fetchone()[0],self.initial+780)
            self.assertEqual(db.execute("select candidate_id from vpn_candidate_ids where url=?",(urls[0],)).fetchone()[0],
                             stage.hashlib.sha256(urls[0].encode()).hexdigest())
            self.assertEqual(db.execute("select count(*) from vpn_observations where url=?",(urls[1],)).fetchone()[0],1)
            states=dict(db.execute("select url,status from vpn_jobs"))
            self.assertEqual([states[u] for u in urls],['confirmed','insufficient','retry','waiting'])
            self.assertEqual(states['https://github.com/topics/vpn'],'excluded')
            for day in ('01','02'):
                stream=vpn.jobs.schedule(db,{},'2027-01-'+day+'T00:00:00Z',vpn.Client(budget=80),{})
                due=set(stream)
                self.assertNotIn(urls[0],due)
                self.assertEqual(urls[2] in due,day=='02')

    def test_simultaneous_writers(self):
        barrier=Barrier(2)
        original=self.store.put
        def overlap(key,path):
            if stage.GENERATION.fullmatch(key):
                barrier.wait(timeout=15)
            original(key,path)
        def save(i):
            path=self.root/str(i)
            stage.restore(self.store,path)
            with closing(connect(path)) as db, db:
                db.execute("insert into vpn_progress values('winner',?)",(str(i),))
            try:
                stage.save(self.store,path,self.key)
                return str(i)
            except ValueError as error:
                self.assertIn('concurrent',str(error))
        with patch.object(self.store,'put',overlap),ThreadPoolExecutor(2) as pool:
            result=list(pool.map(save,[0,1]))
        self.assertEqual(result.count(None),1)
        dest=self.root/'winner'
        stage.restore(self.store,dest)
        with closing(connect(dest)) as db:
            self.assertIn(db.execute("select value from vpn_progress where key='winner'").fetchone()[0],result)

    def test_v4_migration_and_future_rejection(self):
        store=stage.Local(self.root/'old')
        sha=stage.digest(self.source)
        store.put('v4-'+'0'*20+'-'+sha+'.sqlite',self.source)
        dest=self.root/'migrated'
        stage.restore(store,dest)
        with closing(connect(dest)) as db:
            db.execute('attach database ? as old',(str(self.source),))
            for table in ['vpn_jobs','vpn_leads','vpn_history','vpn_observations','vpn_evidence']:
                for left,right in [('old','main'),('main','old')]:
                    self.assertFalse(db.execute(f'select * from {left}.{table} except select * from {right}.{table}').fetchone())
            db.execute('update vpn_stage_version set version=999')
            db.commit()
        with self.assertRaisesRegex(ValueError,'unsupported'):
            stage.save(self.store,dest,self.key)
        self.assertEqual(stage.digest(self.source),sha)
        self.assertEqual(stage.latest(self.store),self.key)

    def test_readback_damage_never_publishes(self):
        original=self.store.put
        def damage(key,path):
            original(key,path)
            if stage.OBJECT.fullmatch(key):
                (self.store.folder/key).write_bytes(b'bad')
        with patch.object(self.store,'put',damage), self.assertRaisesRegex(ValueError,'readback'):
            stage.save(self.store,self.source,self.key)
        self.assertEqual(stage.latest(self.store),self.key)
        stage.restore(self.store,self.root/'valid')

    def test_equal_count_history_loss(self):
        with closing(connect(self.source)) as db, db:
            db.execute("update vpn_history set snapshot='{}' where seq=(select min(seq) from vpn_history)")
        with self.assertRaisesRegex(ValueError,'lost staging'):
            stage.save(self.store,self.source,self.key)

    def test_round_trip(self):
        for i in range(2):
            dest=self.root/str(i)
            self.assertEqual(stage.restore(self.store,dest),self.key)
            self.assertEqual(stage.inspect(dest)['vpn_leads'],self.initial+778)
            with closing(connect(dest)) as db:
                self.assertEqual(db.execute('select count(*) from vpn_jobs').fetchone()[0],self.initial+778)
            self.key=stage.save(self.store,dest,self.key)

    def test_corrupt_and_no_overwrite(self):
        orig=stage.digest(self.source)
        (self.store.folder/self.key).write_bytes(b'broken')
        with self.assertRaises(FileExistsError):
            stage.restore(self.store,self.source)
        with self.assertRaises(ValueError):
            stage.restore(self.store,self.root/'copy')
        self.assertFalse((self.root/'copy').exists())
        self.assertEqual(orig,stage.digest(self.source))
        with self.assertRaises(ValueError):
            stage.save(self.store,self.source,self.key)

    def test_interrupted_transaction_and_stale_writer(self):
        with closing(connect(self.source)) as db:
            db.execute("delete from vpn_jobs")
        self.assertEqual(stage.inspect(self.source)['vpn_jobs'],self.initial+778)
        stage.save(self.store,self.source,self.key)
        with self.assertRaises(ValueError):
            stage.save(self.store,self.source,self.key)


if __name__=='__main__':
    unittest.main()
