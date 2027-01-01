import sys, sqlite3, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from movie_http import Reply
from update_ai_benefits import refresh


class Fake:
    used=0
    budget=60

    def get(self,url):
        self.used+=1
        return Reply(url,'Kiro Free Plan <a href="/credits">More</a>',{'http':200})


class TestUpdate(unittest.TestCase):
    def test_repeat_and_expiry(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'ai.sqlite'
            client=Fake()
            result=refresh(path,client)
            self.assertEqual(result['verified'],1)
            count=client.used
            db=sqlite3.connect(path)
            db.execute("update ai_benefits set expires_at='2001-01-01' where id='kiro'")
            db.commit()
            refresh(path,client)
            self.assertEqual(client.used,count)
            self.assertEqual(db.execute("select status from ai_benefits where id='kiro'").fetchone()[0],'expired')
            self.assertEqual(db.execute('select count(*) from ai_history').fetchone()[0],1)
            db.close()


if __name__=='__main__':
    unittest.main()
