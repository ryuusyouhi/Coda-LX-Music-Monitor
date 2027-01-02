from contextlib import closing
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
