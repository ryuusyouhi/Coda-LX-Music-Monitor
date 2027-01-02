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


    def test_unknown_issuer_and_atom(self):
        from public_discovery import links
        from contextlib import closing
        repo='https://github.com/demo/project'
        home='https://example.org/'
        feed='<feed><entry><title>Free AI</title><link href="/pricing"/></entry></feed>'
        self.assertEqual(list(links(home,feed)),[(home+'pricing','Free AI')])
        class Source(Fake):
            def get(self,url):
                self.used+=1
                body=''
                if url.startswith('https://api.github.com/'):
                    body='{"items":[{"homepage":"https://example.org/","html_url":"https://github.com/demo/project","description":"AI API"}]}'
                elif url==home:
                    body=('<title>Example AI</title><a href="'+repo+'">project</a> AI API Free plan: 350 tokens per day. No credit card required.'
                          '<script type="application/ld+json">{"@type":"Organization","url":"https://example.org/","name":"Example AI"}</script>')
                return Reply(url,body,{'http':200 if body else 404})
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.sqlite'
            result=refresh(path,Source())
            self.assertEqual(result['discovery']['published'],1)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("select quota_value from ai_benefits where official_url=?",(home,)).fetchone(),('350',))


if __name__=='__main__':
    unittest.main()
