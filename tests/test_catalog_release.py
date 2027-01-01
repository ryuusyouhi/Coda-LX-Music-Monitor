import sys,sqlite3,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from local_catalog import catalog_path,copy,restore,migrate,MIGRATIONS,check
from movie_http import Client


class Release(unittest.TestCase):
    def test_isolation(self):
        c=Client()
        c.public_only=True
        for host in ['api.cloudflare.com','example.r2.cloudflarestorage.com','example.workers.dev']:
            with self.assertRaises(ValueError):
                c.one('https://'+host+'/', 'text', {})
        self.assertEqual(c.used,0)

    def test_restore(self):
        with tempfile.TemporaryDirectory() as root:
            folder=Path(root)/'local'
            folder.mkdir()
            p=folder/'hub.sqlite'
            db=sqlite3.connect(p)
            migrate(db,MIGRATIONS[:2])
            migrate(db)
            migrate(db)
            check(db)
            db.close()
            sqlite3.connect(folder/'other.sqlite').close()
            self.assertEqual(catalog_path(Path(root)),p)
            copy(p,folder/'test.copy')
            restore(folder/'test.copy',folder/'test.restore')
            with self.assertRaises(FileExistsError):
                restore(p,p)


if __name__=='__main__':
    unittest.main()
