import json
from pathlib import Path
import re
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import update_vpn as vpn

HOME='https://example.org/'


def page(title, **fields):
    data=json.dumps({'@type':'Offer','priceCurrency':'USD',**fields})
    return f'<title>{title}</title> Billed monthly. <script type="application/ld+json">{data}</script>'


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row
        for f in sorted(vpn.ROOT.glob('migrations/001*_vpn*.sql')):
            self.db.executescript(f.read_text(encoding='utf8'))
        vpn.seed(self.db)

    def reason(self,url,body):
        text=re.sub('<[^>]*>',' ',body)
        return vpn.pipeline.diagnose(self.db,url,body,text)

    def test_identity_and_price(self):
        self.assertEqual(self.reason(HOME,'  '),'insufficient_content')
        self.assertEqual(self.reason(HOME,'Enable JavaScript'),'javascript_required')
        self.assertEqual(self.reason(HOME+'about','About this service'),'unsupported_page_type')
        self.assertEqual(self.reason(HOME,'Example VPN'),'missing_independent_evidence')
        vpn.pipeline.observe(self.db,HOME,vpn.pipeline.DIRECTORY,'directory',vpn.now())
        self.assertEqual(self.reason(HOME,'Unknown business'),'missing_official_identity')
        vpn.pipeline.observe(self.db,HOME+'pricing',vpn.pipeline.DIRECTORY,'directory',vpn.now())
        self.assertEqual(self.reason(HOME+'pricing','Pricing page'),'missing_pricing')
        body=page('Different',name='Example VPN',price=6)
        self.assertEqual(self.reason(HOME,body),'identity_mismatch')
        body=page('Example VPN',name='Example VPN',price=6)
        self.assertEqual(self.reason(HOME,body),'missing_billing_cycle')
        self.assertIsNone(vpn.pipeline.candidate(self.db,HOME,body))

    def test_offer(self):
        url,name=self.db.execute("select official_url,name from vpn_services limit 1").fetchone()
        offer=url.rstrip('/')+'/offers'
        for end,reason in [('2000-01-01','expired_offer'),('2099-01-01','missing_offer_conditions')]:
            html=page(name,name='7 day free trial',price=0,validThrough=end)
            self.assertEqual(self.reason(offer,html),reason)
            self.assertIsNone(vpn.pipeline.official_offer(self.db,offer,html))

    def test_persist_and_redact(self):
        urls=[HOME,'https://example.net/','https://example.com/']
        for url in urls:
            self.db.execute("insert into vpn_leads(url,origin,kind,first_seen,last_seen) values(?,'test','directory','a','a')",(url,))
        vpn.pipeline.observe(self.db,HOME,vpn.pipeline.DIRECTORY,'directory',vpn.now())
        def fetch(client,url):
            client.used+=1
            if url==HOME:
                body=page('Example VPN',name='Example VPN',price=6,priceSpecification={'billingDuration':'P1M'})
                return vpn.Reply(url,body,{'http':200})
            if url==urls[1]:
                return vpn.Reply(url,'Please enable JavaScript',{'http':200})
            return vpn.Reply(url,'',{'error':'TimeoutError'})
        with patch.object(vpn.Client,'get',fetch):
            r=vpn.scan(self.db)
        self.assertEqual(r['field_gaps']['missing_traffic'],1)
        self.assertEqual(r['automatic_services'],1)
        self.assertEqual(r['verification_reasons']['javascript_required'],1)
        self.assertGreaterEqual(r['verification_reasons']['network_failure'],1)
        self.assertEqual(sum(r['verification_reasons'].values())+r['verified'],r['attempted'])
        self.assertNotIn('https:',json.dumps(r['verification_reasons']))
        states={u:(s,e) for u,s,e in self.db.execute('select url,status,reason from vpn_jobs')}
        self.assertEqual(states[urls[1]],('insufficient','javascript_required'))
        self.assertEqual(states[urls[2]],('retry','network_failure'))
