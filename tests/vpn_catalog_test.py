import sqlite3, sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import update_vpn as vpn
from movie_http import Reply

class TestVPN(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        for path in sorted(vpn.ROOT.glob('migrations/001*_vpn*.sql')):
            self.db.executescript(path.read_text(encoding='utf8'))
        vpn.seed(self.db)
        self.db.commit()

    def count(self,t):
        return self.db.execute('select count(*) from vpn_'+t).fetchone()[0]

    def test_duplicate_and_expiry(self):
        numbers=[self.count(t) for t in ['history','services','plans','benefits']]
        vpn.seed(self.db)
        self.assertEqual(numbers,[self.count(t) for t in ['history','services','plans','benefits']])
        self.db.execute("update vpn_benefits set expires_at='2020-01-01' where service_id='proton-vpn'")
        vpn.expire(self.db,vpn.now())
        vpn.expire(self.db,vpn.now())
        self.assertEqual(self.count('history'),numbers[0]+1)
        self.assertEqual(self.count('benefits'),numbers[-1])
        self.assertEqual(self.db.execute("select count(*) from vpn_benefits where status='expired'").fetchone()[0],1)

    def test_pair(self):
        source=vpn.CAT['services'][0]['plans'][0]['source']
        body='Just My Socks LA 500 $7.25/mo Order Now 600GB/mo'
        self.assertEqual(vpn.extract(self.db,'just-my-socks',source,body,vpn.now()),1)
        self.assertEqual(vpn.extract(self.db,'just-my-socks',source,body,vpn.now()),0)
        self.assertEqual(tuple(self.db.execute("select amount,traffic_gb from vpn_plans where name='Just My Socks LA 500'").fetchone()),(7.25,600))

    def test_daily(self):
        attempts=[]
        def fetch(client,url):
            attempts.append(url)
            if 'github.com' in url: return Reply(url,'',{'http':503})
            return Reply(url,'<a href="/free-vpn">Free</a><a href="/private/vpn?token=test">ignore</a>',{'http':200})
        with patch.object(vpn.Client,'get',fetch):
            result=vpn.scan(self.db)
            self.assertTrue(result['errors'] and result['ok'] and result['leads'])
            self.assertLess(vpn.scan(self.db)['checked'],result['checked'])
            vpn.scan(self.db)
            self.assertEqual(len(set(attempts)),len(attempts))
            self.db.execute("update vpn_sources set last_attempt='2000-01-01'")
            self.db.execute("update vpn_jobs set due='2000-01-01'")
            self.db.commit()
            self.assertGreaterEqual(vpn.scan(self.db)['unchanged'],result['ok'])
            self.assertFalse(self.db.execute("select 1 from vpn_leads where url like '%token%'").fetchone())

    def test_structured(self):
        text='<script type="application/ld+json">{"@type":"Offer","name":"Free trial","price":60,"priceCurrency":"USD","priceSpecification":{"billingDuration":"P1Y"}}</script>'
        [(link,lead)]=vpn.structured(text,'https://example.org/offers')
        self.assertEqual((lead['cycle'],lead['amount']),('year',60))
        self.assertIn('免费试用',lead['signals'])
        self.assertIsNone(vpn.public_link(link,'/private/key'))

    def test_discovery_without_preset_name(self):
        home='https://example.org/'
        page='<title>Example VPN</title>Billed monthly<script type="application/ld+json">{"@type":"Offer","name":"Example VPN","price":"6","priceCurrency":"USD","priceSpecification":{"billingDuration":"P1M"}}</script>'
        self.assertIsNone(vpn.pipeline.candidate(self.db,home,page))
        vpn.pipeline.observe(self.db,home,vpn.pipeline.DIRECTORY,'directory',vpn.now())
        before=self.count('services')
        self.assertEqual(vpn.scan(self.db,{home:page})['delta']['services'],1)
        self.assertEqual(self.count('services'),before+1)
        url=home+'offers'
        offer='<title>Example VPN</title>No credit card required. 7 day free trial<script type="application/ld+json">{"@type":"Offer","name":"7 day free trial","price":0,"priceCurrency":"USD","validThrough":"2099-01-01"}</script>'
        vpn.pipeline.observe(self.db,url,home,'related',vpn.now())
        self.assertIsNone(vpn.pipeline.official_offer(self.db,url,offer+' after purchase'))
        self.assertEqual(vpn.scan(self.db,{url:offer})['delta']['benefits'],1)
        self.assertEqual(vpn.scan(self.db,{url:offer})['delta']['history'],0)

    def test_review_and_budget(self):
        vpn.restore_review(self.db)
        self.assertGreaterEqual(self.count('services'),11)
        n=self.count('history')
        vpn.restore_review(self.db)
        self.assertEqual(n,self.count('history'))
        self.db.execute("insert into vpn_runs(started,report) values(?,?)",(vpn.now(),'{"requests":80}'))
        with patch.object(vpn.Client,'get') as fetch:
            self.assertTrue(vpn.scan(self.db)['budget_exhausted'])
            fetch.assert_not_called()

    def test_reciprocal_airport(self):
        home='https://example.org/'
        repo='https://github.com/example/example'
        page='<title>样例机场</title>官方网站 按月付费 订阅格式<script type="application/ld+json">{"@type":"Offer","name":"样例机场","price":"6","priceCurrency":"CNY","priceSpecification":{"billingDuration":"P1M"}}</script>'
        vpn.pipeline.observe(self.db,home,repo,'github_home',vpn.now())
        self.assertIsNone(vpn.pipeline.candidate(self.db,home,page))
        self.assertEqual(vpn.scan(self.db,{home:page+'<a href="'+repo+'">项目</a>'})['delta']['services'],1)
        self.assertEqual(self.db.execute("select service_type from vpn_services where official_url=?",(home,)).fetchone()[0],'airport')

    def test_sync_recovery(self):
        from vpn_sync import batches
        dest=sqlite3.connect(':memory:')
        self.addCleanup(dest.close)
        dest.execute('pragma foreign_keys=on')
        for path in sorted(vpn.ROOT.glob('migrations/001*_vpn*.sql')):
            dest.executescript(path.read_text(encoding='utf8'))
        with self.assertRaises(ValueError):
            list(batches(dest))
        vpn.restore_review(self.db)
        for _ in range(2):
            before=dest.total_changes
            for batch in batches(self.db):
                with dest:
                    for op in batch:
                        dest.execute(op['sql'],op['params'])
        self.assertEqual(dest.total_changes,before)
        self.assertEqual(dest.execute('select count(*) from vpn_history').fetchone()[0],self.count('history'))

    def test_no_price(self):
        home='https://example.org/'
        page='<title>Example VPN</title>VPN provider<script type="application/ld+json">{"@type":"Organization","name":"Example VPN","url":"https://example.org/"}</script>'
        vpn.pipeline.observe(self.db,home,vpn.pipeline.DIRECTORY,'directory',vpn.now())
        result=vpn.scan(self.db,{home:page})
        self.assertEqual((result['delta']['services'],result['delta']['plans']),(1,0))

    def test_automatic_two_runs(self):
        home='https://example.org/'
        def fetch(client,url):
            client.used+=1
            if url==vpn.pipeline.DIRECTORY:
                return Reply(url,'<a href="https://example.org/">Example VPN</a>',{'http':200})
            if url==home:
                return Reply(url,'<title>Example VPN</title>VPN provider<script type="application/ld+json">{"@type":"Organization","name":"Example VPN","url":"https://example.org/"}</script>',{'http':200})
            return Reply(url,'',{'http':404})
        with patch.object(vpn.Client,'get',fetch):
            first=vpn.scan(self.db)
            self.assertEqual(first['automatic_services'],1)
            self.assertEqual(first['verified'],1)
            self.assertEqual(vpn.scan(self.db)['automatic_services'],0)
            self.assertEqual(self.count('auto'),1)

    def test_queue(self):
        url='https://github.com/example/service'
        self.db.execute("insert into vpn_leads(url,origin,kind,first_seen,last_seen) values(?, 'github','github','a','a')",(url,))
        vpn.jobs.prepare(self.db)
        vpn.jobs.record(self.db,url,vpn.now(),'TimeoutError',{},False)
        vpn.jobs.prepare(self.db)
        self.assertEqual(self.db.execute('select status from vpn_jobs where url=?',(url,)).fetchone()[0],'retry')

    def test_directory_followup(self):
        home='https://example.org/'
        body='<title>Example VPN</title>Billed monthly<script type="application/ld+json">{"@type":"Offer","name":"Example VPN","price":"6","priceCurrency":"USD","priceSpecification":{"billingDuration":"P1M"}}</script>'
        vpn.pipeline.observe(self.db,home,vpn.pipeline.DIRECTORY,'directory',vpn.now())
        self.assertIsNone(vpn.pipeline.candidate(self.db,home+'plans',body))
        vpn.pipeline.observe(self.db,home+'plans',home,'candidate',vpn.now())
        self.assertEqual(vpn.pipeline.candidate(self.db,home+'plans',body)['plans'][0]['amount'],6)
        self.assertEqual(list(vpn.links('<a href="/about">Team</a><a href="/plans">Plans</a>',home,'candidate')),[home+'plans'])

        other='https://example.net/'
        repo='https://github.com/example/project'
        vpn.pipeline.observe(self.db,other,repo,'github_home',vpn.now())
        page=body+' Official website <a href="'+repo+'">Project</a>'
        self.assertIsNone(vpn.pipeline.candidate(self.db,other+'plans',page))
        vpn.pipeline.observe(self.db,other+'plans',other,'candidate',vpn.now())
        self.assertIsNone(vpn.pipeline.candidate(self.db,other+'plans',body+' Official website'))
        self.assertEqual(vpn.pipeline.candidate(self.db,other+'plans',page)['home'],other)

    def test_fx_fallback(self):
        body='<Cube><Cube time="2025-01-01"><Cube currency="CNY" rate="7"/><Cube currency="USD" rate="1.1"/></Cube></Cube>'
        vpn.pipeline.fx(self.db,vpn.pipeline.ECB,body,vpn.now())
        with self.assertRaises(ValueError):
            vpn.pipeline.fx(self.db,vpn.pipeline.ECB,body.replace('1.1','nan'),vpn.now())
        self.assertEqual(vpn.pipeline.rate(self.db,'USD')['day'],'2025-01-01')

if __name__=='__main__':
    unittest.main()
