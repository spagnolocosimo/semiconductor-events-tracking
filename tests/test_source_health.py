import csv, json, tempfile, unittest
from pathlib import Path
from sri.core import connect
from sri.discovery import register, export_discovery

class SourceHealthTest(unittest.TestCase):
    def test_registered_source_without_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            db=connect(root/'test.sqlite')
            try:
                source=root/'sources.csv'
                source.write_text('source_id,company,provider,locator,enabled\nsec-test,TEST,sec,123,1\n')
                register(db,source)
                result=export_discovery(db,root/'out')
                self.assertEqual(result['source_health'],1)
                row=json.loads((root/'out/source_health.json').read_text())[0]
                self.assertEqual(row['cumulative_records'],0)
                self.assertIsNone(row['status'])
            finally:
                db.close()
