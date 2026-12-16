import argparse
import csv
import json
from pathlib import Path
from .discovery import register, discover, export_discovery
from .acquisition import register_jobs, acquire, export_quality
from .core import connect, event, ingest, export, analyze

def main():
    p=argparse.ArgumentParser(description='Semiconductor strategic intelligence')
    p.add_argument('--db',default='data/intelligence.sqlite')
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('init')
    s=sub.add_parser('sources'); s.add_argument('file',type=Path)
    s=sub.add_parser('discover'); s.add_argument('--since'); s.add_argument('--root',default='.'); s.add_argument('--provider',choices=['sec','calendar_csv','rss'])
    for name in ('events','ingest'):
        s=sub.add_parser(name); s.add_argument('file',type=Path)
    s=sub.add_parser('export'); s.add_argument('--out',default='exports'); s.add_argument('--include-demo',action='store_true')
    sub.add_parser('reanalyze')
    s=sub.add_parser('queue'); s.add_argument('file',type=Path)
    s=sub.add_parser('acquire'); s.add_argument('--root',default='.'); s.add_argument('--allow-network',action='store_true'); s.add_argument('--allow-audio',action='store_true'); s.add_argument('--refresh',action='store_true')
    a=p.parse_args(); db=connect(a.db)
    try:
        with db:
            if a.command=='queue': result=register_jobs(db,a.file)
            elif a.command=='acquire': result=acquire(db,a.root,a.allow_network,a.allow_audio,a.refresh)
            elif a.command=='sources': result=register(db,a.file)
            elif a.command=='discover': result=discover(db,a.since,a.root,a.provider)
            elif a.command=='events':
                with a.file.open(encoding='utf-8-sig',newline='') as f: result=[event(db,r) for r in csv.DictReader(f)]
            elif a.command=='ingest':
                items=json.loads(a.file.read_text(encoding='utf-8')); result=[ingest(db,r,(a.file.parent/r['text_file']).read_text(encoding='utf-8')) for r in items]
            elif a.command=='export':
                result=export(db,a.out,a.include_demo); result.update(export_discovery(db,a.out,a.include_demo)); result.update(export_quality(db,a.out,a.include_demo))
            elif a.command=='reanalyze':
                ids=[r[0] for r in db.execute('SELECT document_id FROM documents')]; [analyze(db,i) for i in ids]; result={'documents':len(ids)}
            else: result={'database':a.db}
        print(json.dumps(result,indent=2))
    finally: db.close()
    if a.command in ('discover','acquire') and any(r['status']=='error' for r in result): raise SystemExit(1)
if __name__=='__main__': main()
