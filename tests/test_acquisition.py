import json,tempfile,unittest
from pathlib import Path
from sri.core import connect,event,export
from sri.acquisition import register_jobs,acquire,export_quality
class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.db=connect(self.root/'a.sqlite')
        event(self.db,dict(event_id='e',company='DEMO',event_type='earnings_call',event_date='2026-01-01',title='Demo',source_url='https://example.com',status='completed',is_demo=1))
        self.spec=dict(job_id='j',event_id='e',source_url='https://example.com/t',published_date='2026-01-01',rights='demo',rights_basis='Synthetic test',method='local_text',locator='t.txt',completeness='full')
        (self.root/'t.txt').write_text('[CEO | A | prepared]\nHBM demand is growing.\n[analyst | B | qa]\nIs demand slowing?')
    def tearDown(self): self.db.close(); self.tmp.cleanup()
    def queue(self,*specs):
        p=self.root/'jobs.json';p.write_text(json.dumps(specs));return register_jobs(self.db,p)
    def test_persistence_refresh(self):
        self.queue(self.spec); self.assertEqual(acquire(self.db,self.root)[0]['status'],'complete'); self.assertEqual(acquire(self.db,self.root),[]); self.assertEqual(acquire(self.db,self.root,refresh=True)[0]['status'],'unchanged'); (self.root/'t.txt').write_text('HBM HBM.'); self.assertEqual(acquire(self.db,self.root,refresh=True)[0]['status'],'complete'); self.assertEqual(self.db.execute('select count(*) from documents').fetchone()[0],2)
    def test_rights(self):
        with self.assertRaises(ValueError): self.queue(dict(self.spec,rights_basis=''))
    def test_external_permission(self):
        with self.assertRaises(ValueError): self.queue(dict(self.spec,method='local_audio'))
    def test_network_opt_in(self):
        self.queue(dict(self.spec,method='https_text',locator='https://example.com/t')); self.assertEqual(acquire(self.db,self.root),[]); self.assertEqual(acquire(self.db,self.root,allow_network=True,fetch=lambda url:b'HBM demand.')[0]['status'],'complete')
    def test_audio_opt_in_and_unknown_role(self):
        self.queue(dict(self.spec,method='local_audio',external_processing_allowed=True)); self.assertEqual(acquire(self.db,self.root),[]); self.assertEqual(acquire(self.db,self.root,allow_audio=True,transcribe=lambda p,m:'HBM demand is growing.')[0]['status'],'complete'); self.assertEqual(self.db.execute('select role from signals').fetchone()[0],'unknown')
    def test_failure_retry(self):
        self.queue(dict(self.spec,locator='missing.txt')); self.assertEqual(acquire(self.db,self.root)[0]['status'],'error'); (self.root/'missing.txt').write_text('HBM.'); self.assertEqual(acquire(self.db,self.root)[0]['status'],'complete')
    def test_path_escape(self):
        self.queue(dict(self.spec,locator='../outside.txt')); self.assertEqual(acquire(self.db,self.root)[0]['status'],'error')
    def test_quality_and_demo_filter(self):
        self.queue(self.spec); acquire(self.db,self.root); q=self.db.execute('select * from transcript_quality').fetchone(); self.assertEqual(q['word_count'],q['labeled_words']); self.assertGreater(q['qa_words'],0); self.assertEqual(export_quality(self.db,self.root/'out')['transcript_quality'],0); self.assertEqual(export_quality(self.db,self.root/'out',True)['transcript_quality'],1)
    def test_prefer_full(self):
        (self.root/'partial.txt').write_text('HBM HBM.'); self.queue(self.spec,dict(self.spec,job_id='p',locator='partial.txt',source_url='https://example.com/p',published_date='2026-01-02',completeness='partial')); acquire(self.db,self.root); export(self.db,self.root/'out',True); data=json.loads((self.root/'out/intelligence.json').read_text())['data']; self.assertEqual(next(r['count'] for r in data['keywords'] if r['topic']=='hbm'),1)
    def test_immutable(self):
        self.queue(self.spec)
        with self.assertRaises(ValueError): self.queue(dict(self.spec,completeness='partial'))
