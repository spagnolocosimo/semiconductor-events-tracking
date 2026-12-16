import tempfile, unittest, csv
from pathlib import Path
from sri.core import connect
from sri.discovery import register, discover, export_discovery

class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.db=connect(self.root/'db.sqlite')
        self.reg=self.root/'sources.csv'; self.reg.write_text('source_id,company,provider,locator,enabled\nsec,NVDA,sec,1045810,1\n')
        register(self.db,self.reg)
        self.payload={'cik':'1045810','filings':{'recent':{'form':['8-K','8-K','10-Q'],'items':['2.02,9.01','5.02',''],'filingDate':['2026-12-10']*3,'accessionNumber':['0001045810-26-000001','0001045810-26-000002','0001045810-26-000003']}}}
    def tearDown(self): self.db.close(); self.tmp.cleanup()
    def run_discovery(self): return discover(self.db,'2026-01-01',fetch=lambda _:self.payload)
    def test_sec_filter_and_idempotence(self):
        self.assertEqual(self.run_discovery()[0]['new_observations'],1)
        self.assertEqual(self.run_discovery()[0]['new_observations'],0)
        row=self.db.execute('select * from events').fetchone(); self.assertEqual(row['event_type'],'earnings_disclosure'); self.assertEqual(row['event_date'],'2026-12-10'); self.assertEqual(row['fiscal_period'],'')
        self.assertEqual(self.db.execute('select count(*) from discovery_runs').fetchone()[0],2)
    def test_failure_logged(self):
        self.payload={}; self.assertEqual(self.run_discovery()[0]['status'],'error'); self.assertEqual(self.db.execute('select count(*) from events').fetchone()[0],0)
    def test_calendar_reschedule_and_merge(self):
        self.reg.write_text('source_id,company,provider,locator,enabled\na,NVDA,calendar_csv,a.csv,1\nb,NVDA,calendar_csv,b.csv,1\n'); register(self.db,self.reg)
        header='external_id,company,event_type,event_date,published_date,fiscal_period,title,source_url,status,is_demo\n'
        for name in ('a','b'): (self.root/(name+'.csv')).write_text(header+f'{name},NVDA,earnings_call,2026-12-10,2026-11-01,FY2026Q4,Call,https://example.com/{name},scheduled,1\n')
        discover(self.db,'2026-01-01',self.root,'calendar_csv'); self.assertEqual(self.db.execute('select count(*) from events').fetchone()[0],1)
        (self.root/'a.csv').write_text((self.root/'a.csv').read_text().replace('2026-12-10','2026-12-12'))
        discover(self.db,'2026-01-01',self.root,'calendar_csv'); self.assertEqual(self.db.execute('select event_date from events').fetchone()[0],'2026-12-12'); self.assertEqual(self.db.execute('select count(*) from event_observations').fetchone()[0],3)
        self.assertEqual(export_discovery(self.db,self.root/'out')['event_sources'],0)
    def test_source_identity(self):
        self.reg.write_text(self.reg.read_text().replace('1045810','2488'))
        with self.assertRaises(ValueError): register(self.db,self.reg)
if __name__=='__main__': unittest.main()

class RSSTests(unittest.TestCase):
    def test_notice_date_not_call_date(self):
        from sri.discovery import rss_records
        from datetime import date
        raw=b'<rss version="2.0"><channel><item><title>Future investor conference</title><link>https://example.com/event</link><guid>abc</guid><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'
        rows=list(rss_records({},raw,date(2026,1,1)))
        self.assertEqual(rows[0]['event_type'],'event_notice'); self.assertEqual(rows[0]['event_date'],'2026-12-01')
