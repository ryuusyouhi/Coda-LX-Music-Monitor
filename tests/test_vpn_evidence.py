from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import json
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import update_vpn as vpn
import vpn_stage as stage

HOME='https://example.org/'
OFFER=HOME+'offers'


def html(name,price,extra='',**fields):
    obj=dict({'@type':'Offer'},name=name,price=price,priceCurrency='USD',**fields)
    return ('<title>Example VPN</title>'+name+'. '+extra+
            '<script type="application/ld+json">'+json.dumps(obj)+'</script>')


def price(value):
    return html('Example VPN',value,'Billed monthly. Monthly traffic: 100 GB. Direct import: Clash. '
                'Supported protocol: WireGuard. <a href="/offers">offers</a>',
                priceSpecification={'billingDuration':'P1M'})


class Evidence(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=stage.Local(self.root/'private')
        self.path=self.root/'one'
        self.db=sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row
        for f in sorted(vpn.ROOT.glob('migrations/001*_vpn*.sql')):
            self.db.executescript(f.read_text(encoding='utf8'))
        vpn.seed(self.db)
        vpn.pipeline.observe(self.db,HOME,vpn.pipeline.DIRECTORY,'directory',vpn.now())
        self.db.commit()

    def test_two_days(self):
        def fetch(client,url):
            client.used+=1
            if url==HOME:
                return vpn.Reply(url,price(value),{'http':200})
            if url==OFFER:
                sample=html('7 day free trial',0,'No credit card required',validThrough='2099-01-01')
                return vpn.Reply(url,sample,{'http':200})
            return vpn.Reply(url,'',{'http':404})
        base=''
        for day,value in [('01',6),('02',7)]:
            path=self.root/day
            if base:
                stage.restore(self.store,path)
            else:
                path=self.path
            with closing(sqlite3.connect(path)) as db, patch.object(vpn.Client,'get',fetch), patch.object(vpn,'now',return_value='2030-01-'+day+'T12:00:00Z'):
                db.row_factory=sqlite3.Row
                r=vpn.scan(db)
                self.assertEqual((r['automatic_services'],r['automatic_benefits']),(1,1) if day=='01' else (0,0))
                self.assertEqual(sum(r['allocation'].values()),r['requests'])
                self.assertEqual(tuple(db.execute("select amount,traffic_gb from vpn_plans where source=?",(HOME,)).fetchone()),(value,100))
                self.assertEqual(db.execute("select count(*) from vpn_compat where source=?",(HOME,)).fetchone()[0],1)
                self.assertEqual(db.execute("select count(*) from vpn_history where service_id='web-example.org'").fetchone()[0],2 if day=='01' else 3)
                self.assertEqual(db.execute("select count(*) from vpn_benefits where source=?",(OFFER,)).fetchone()[0],1)
            base=stage.save(self.store,path,base)

    def test_access(self):
        vpn.scan(self.db,{HOME:price(6)})
        for label,kind in [('10 GB referral reward','invite'),('5 GB sign-up bonus','signup'),('2 GB promo code','code')]:
            sample=html(label,0,'Credit card required.',validThrough='2099-01-01')
            obj=vpn.pipeline.official_offer(self.db,OFFER,sample)
            self.assertEqual(obj['offers'][0]['access'],kind)
            self.assertEqual(obj['offers'][0]['requires_card'],1)
            for bad in [' after purchase',' expired',' 20% off']:
                self.assertIsNone(vpn.pipeline.official_offer(self.db,OFFER,sample+bad))
        sample=html('10 GB free plan',0,'monthly. No credit card required',priceSpecification={'billingDuration':'P1M'})
        self.assertEqual(vpn.pipeline.official_offer(self.db,OFFER,sample)['free'],1)

    def test_stale(self):
        vpn.scan(self.db,{HOME:price(6)})
        rule=vpn.pipeline.candidate(self.db,HOME,price(3))
        with self.assertRaisesRegex(ValueError,'stale'):
            vpn.pipeline.publish(self.db,rule,'2000-01-01',vpn.plan,vpn.snapshot,vpn.save)
        self.assertEqual(self.db.execute('select amount from vpn_plans where source=?',(HOME,)).fetchone()[0],6)

if __name__=='__main__':
    unittest.main()
