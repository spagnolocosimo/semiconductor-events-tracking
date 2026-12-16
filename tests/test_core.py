import unittest, tempfile, json
from pathlib import Path
from sri.core import connect,event,ingest,export

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.db=connect(self.root/'test.sqlite')
        self.e={'event_id':'a','company':'demo','event_type':'earnings','event_date':'2026-01-01','title':'Example','source_url':'https://example.com','status':'completed','is_demo':1}
        event(self.db,self.e)
        self.d={'event_id':'a','source_url':'https://example.com/a','published_date':'2026-01-01','rights':'demo'}
    def tearDown(self): self.db.close(); self.tmp.cleanup()
    def test_idempotent(self):
        a=ingest(self.db,self.d,'HBM demand is growing.'); b=ingest(self.db,self.d,'HBM demand is growing.')
        self.assertEqual(a,b); self.assertEqual(self.db.execute('select count(*) from documents').fetchone()[0],1)
    def test_revision_and_source_dedup(self):
        ingest(self.db,self.d,'HBM.'); ingest(self.db,self.d,'HBM HBM.'); ingest(self.db,dict(self.d,source_url='https://example.com/b'),'HBM HBM HBM.')
        export(self.db,self.root/'out',True); data=json.loads((self.root/'out/intelligence.json').read_text())['data']; self.assertEqual(len(data['documents']),3); self.assertEqual(len([r for r in data['keywords'] if r['topic']=='hbm']),1); self.assertEqual(next(r['count'] for r in data['keywords'] if r['topic']=='hbm'),2)
    def test_demo_exclusion(self):
        ingest(self.db,self.d,'HBM.'); self.assertEqual(export(self.db,self.root/'out')['events'],0)
    def test_rights(self):
        with self.assertRaises(ValueError): ingest(self.db,dict(self.d,rights='unknown'),'HBM.')
    def test_signal_context(self):
        did=ingest(self.db,self.d,'[analyst | A | qa]\nIs demand slowing?\n[CEO | B | prepared]\nWe do not expect delays.\nWe may increase capex.')
        rows=self.db.execute('select stance from signals where document_id=?',(did,)).fetchall(); self.assertEqual({r[0] for r in rows},{'question','negation_review','conditional_or_forward'})
    def test_zero_counts(self):
        did=ingest(self.db,self.d,'No relevant terms.'); self.assertEqual(self.db.execute("select count from keywords where document_id=? and topic='hbm'",(did,)).fetchone()[0],0)
    def test_demo_cannot_be_relabelled(self):
        with self.assertRaises(ValueError): event(self.db,dict(self.e,is_demo=0))
    def test_reopen_persistence(self):
        ingest(self.db,self.d,'HBM.'); self.db.commit(); self.db.close(); self.db=connect(self.root/'test.sqlite'); self.assertEqual(self.db.execute('select count(*) from documents').fetchone()[0],1)
if __name__=='__main__': unittest.main()
