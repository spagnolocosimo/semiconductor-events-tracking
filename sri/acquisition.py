"""Explicitly approved transcript acquisition queue; no automatic rights inference."""
import csv, hashlib, json, os, re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from .core import ingest, now, sha, WORD, valid_url, date

SCHEMA='''
CREATE TABLE IF NOT EXISTS acquisition_jobs(job_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(event_id), spec TEXT NOT NULL, status TEXT NOT NULL, document_id TEXT REFERENCES documents(document_id), input_hash TEXT, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS acquisition_runs(run_id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES acquisition_jobs(job_id), started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, error TEXT);
CREATE TABLE IF NOT EXISTS transcript_quality(document_id TEXT PRIMARY KEY REFERENCES documents(document_id), method TEXT NOT NULL, completeness TEXT NOT NULL, word_count INTEGER NOT NULL, labeled_words INTEGER NOT NULL, qa_words INTEGER NOT NULL, quality_flags TEXT NOT NULL, assessed_at TEXT NOT NULL);
'''

def setup(db):
    db.executescript(SCHEMA)

def local_file(root, locator):
    base=Path(root).resolve(); p=(base/locator).resolve()
    if not p.is_relative_to(base): raise ValueError('input must be under approved root')
    return p

def register_jobs(db, manifest):
    setup(db); rows=json.loads(Path(manifest).read_text(encoding='utf-8'))
    if not isinstance(rows,list): raise ValueError('manifest must contain a list')
    with db:
        for r in rows:
            if not re.fullmatch(r'[A-Za-z0-9_.-]+',r['job_id']): raise ValueError('invalid job ID')
            ev=db.execute('SELECT * FROM events WHERE event_id=?',(r['event_id'],)).fetchone()
            if not ev: raise ValueError('unknown event')
            if r['method'] not in ('local_text','https_text','local_audio'): raise ValueError('unsupported method')
            if r['rights'] not in ('owned','licensed','permitted','demo') or bool(ev['is_demo'])!=(r['rights']=='demo'): raise ValueError('rights/event mismatch')
            if not str(r.get('rights_basis','')).strip(): raise ValueError('document rights basis required')
            if r.get('language','en')!='en': raise ValueError('English only')
            if r.get('completeness','unknown') not in ('full','partial','unknown'): raise ValueError('invalid completeness')
            if r['method']=='https_text' and urlparse(r['locator']).scheme!='https': raise ValueError('HTTPS required')
            if r['method']=='local_audio' and r.get('external_processing_allowed') is not True: raise ValueError('explicit external processing permission required')
            valid_url(r['source_url']); date(r['published_date'])
            spec=json.dumps(r,sort_keys=True)
            old=db.execute('SELECT spec FROM acquisition_jobs WHERE job_id=?',(r['job_id'],)).fetchone()
            if old and old[0]!=spec: raise ValueError('job specification immutable; create a new job ID')
            db.execute('INSERT OR IGNORE INTO acquisition_jobs VALUES(?,?,?,?,?,?,?)',(r['job_id'],r['event_id'],spec,'pending',None,None,now()))
    return len(rows)

def fetch_text(url):
    with urlopen(Request(url,headers={'User-Agent':'Semiconductor Strategic Intelligence/0.3','Accept':'text/plain'}),timeout=30) as resp:
        if urlparse(resp.geturl()).scheme!='https' or resp.headers.get_content_type()!='text/plain': raise ValueError('expected HTTPS plain-text transcript')
        data=resp.read(5_000_001)
    if len(data)>5_000_000: raise ValueError('text exceeds size limit')
    return data

def transcribe_audio(path, model):
    from openai import OpenAI
    with path.open('rb') as f:
        response=OpenAI(timeout=180,max_retries=0).audio.transcriptions.create(model=model,file=f,language='en')
    return response.text

def assess(text):
    role='unknown'; section='unknown'; words=labeled=qa=0
    for line in text.splitlines():
        m=re.fullmatch(r'\[([^|]+)\|([^|]+)\|([^|]+)\]',line.strip())
        if m: role,_,section=(x.strip().lower() for x in m.groups()); continue
        n=len(WORD.findall(line)); words+=n; labeled+=n if role in ('ceo','cfo','management','analyst','operator','executive') else 0; qa+=n if section=='qa' else 0
    flags=[]
    if words<100: flags.append('short_transcript')
    if labeled<words: flags.append('unattributed_words')
    if not qa: flags.append('qa_not_identified')
    return words,labeled,qa,flags

def acquire(db, root='.', allow_network=False, allow_audio=False, refresh=False, fetch=fetch_text, transcribe=transcribe_audio):
    setup(db); results=[]
    for job in db.execute('SELECT * FROM acquisition_jobs ORDER BY job_id').fetchall():
        spec=json.loads(job['spec']); jid=job['job_id']; method=spec['method']
        if job['status']=='complete' and not refresh: continue
        if method=='https_text' and not allow_network or method=='local_audio' and not allow_audio: continue
        with db:
            rid=db.execute('INSERT INTO acquisition_runs(job_id,started_at,status) VALUES(?,?,?)',(jid,now(),'running')).lastrowid
        try:
            ev=db.execute('SELECT status FROM events WHERE event_id=?',(job['event_id'],)).fetchone()
            if ev[0]!='completed': raise ValueError('event must be completed before transcript acquisition')
            if method=='https_text': raw=fetch(spec['locator'])
            else:
                p=local_file(root,spec['locator']); limit=25_000_000 if method=='local_audio' else 5_000_000
                if p.stat().st_size>limit: raise ValueError('input exceeds size limit; split authorized audio externally')
                raw=p.read_bytes()
            digest=hashlib.sha256(raw).hexdigest()
            if job['status']=='complete' and digest==job['input_hash']:
                did=job['document_id']; status='unchanged'
            else:
                if method=='local_audio':
                    model=os.environ.get('SRI_TRANSCRIPTION_MODEL','gpt-transcribe'); text=transcribe(p,model)
                    # No inferred speaker identity or sections. Treat audio transcript as unlabeled.
                    text='\n'.join(line for line in text.splitlines() if not re.fullmatch(r'\[([^|]+)\|([^|]+)\|([^|]+)\]',line.strip()))
                else: text=raw.decode('utf-8-sig')
                if not WORD.search(text) or re.match(r'\s*(?:<!doctype|<html)',text,re.I): raise ValueError('not a usable transcript')
                with db:
                    did=ingest(db,spec,text); words,labeled,qa,flags=assess(text)
                    db.execute('INSERT OR IGNORE INTO transcript_quality VALUES(?,?,?,?,?,?,?,?)',(did,method,spec.get('completeness','unknown'),words,labeled,qa,json.dumps(flags),now()))
                    db.execute('UPDATE acquisition_jobs SET status=?,document_id=?,input_hash=?,updated_at=? WHERE job_id=?',('complete',did,digest,now(),jid))
                status='complete'
            with db: db.execute('UPDATE acquisition_runs SET finished_at=?,status=? WHERE run_id=?',(now(),status,rid))
            results.append({'job_id':jid,'status':status,'document_id':did})
        except Exception as exc:
            # Avoid storing URLs, API response bodies, credentials or transcript fragments in logs.
            error=type(exc).__name__
            with db:
                db.execute('UPDATE acquisition_runs SET finished_at=?,status=?,error=? WHERE run_id=?',(now(),'error',error,rid))
                if job['status']!='complete': db.execute('UPDATE acquisition_jobs SET status=?,updated_at=? WHERE job_id=?',('error',now(),jid))
            results.append({'job_id':jid,'status':'error','error':error})
    return results

def export_quality(db,out,include_demo=False):
    setup(db); out=Path(out); out.mkdir(parents=True,exist_ok=True)
    cur=db.execute('SELECT q.*,d.event_id,e.company,e.is_demo FROM transcript_quality q JOIN documents d USING(document_id) JOIN events e USING(event_id) WHERE e.is_demo=0 OR ? ORDER BY d.event_id,q.document_id',(int(include_demo),))
    rows=[dict(r) for r in cur]
    with (out/'transcript_quality.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=[c[0] for c in cur.description]); w.writeheader(); w.writerows([{k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in r.items()} for r in rows])
    (out/'transcript_quality.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
    return {'transcript_quality':len(rows)}
