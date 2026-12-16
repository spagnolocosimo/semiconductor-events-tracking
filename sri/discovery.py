"""Discovery adapters. Filing dates are not earnings-call dates."""
import csv, json, os, re, time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from datetime import date, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from .core import event, sha, now

SCHEMA='''
CREATE TABLE IF NOT EXISTS discovery_sources(source_id TEXT PRIMARY KEY, company TEXT NOT NULL, provider TEXT NOT NULL, locator TEXT NOT NULL, enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS discovery_runs(run_id INTEGER PRIMARY KEY, source_id TEXT NOT NULL REFERENCES discovery_sources(source_id), started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, records INTEGER NOT NULL DEFAULT 0, error TEXT);
CREATE TABLE IF NOT EXISTS event_sources(event_id TEXT NOT NULL REFERENCES events(event_id), source_id TEXT NOT NULL REFERENCES discovery_sources(source_id), external_id TEXT NOT NULL, source_url TEXT NOT NULL, published_date TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, PRIMARY KEY(source_id,external_id));
CREATE TABLE IF NOT EXISTS event_observations(observation_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(event_id), source_id TEXT NOT NULL, observed_at TEXT NOT NULL, payload TEXT NOT NULL);
'''

def setup(db):
    db.executescript(SCHEMA)

def register(db, file):
    setup(db)
    with open(file,encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    with db:
        for r in rows:
            if r['provider'] not in ('sec','calendar_csv','rss'): raise ValueError('unsupported provider')
            if r['provider']=='rss' and urlparse(r['locator']).scheme!='https': raise ValueError('RSS requires HTTPS')
            if r['provider']=='sec' and not re.fullmatch(r'\d{1,10}',r['locator']): raise ValueError('invalid CIK')
            if int(r['enabled']) not in (0,1): raise ValueError('invalid enabled flag')
            old=db.execute('SELECT company,provider,locator FROM discovery_sources WHERE source_id=?',(r['source_id'],)).fetchone()
            identity=(r['company'].upper(),r['provider'],r['locator'])
            if old and tuple(old)!=identity: raise ValueError('source identity immutable; create new source ID')
            db.execute('INSERT INTO discovery_sources VALUES(?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET enabled=excluded.enabled',(r['source_id'],*identity,int(r['enabled'])))
    return len(rows)

def fetch_sec(cik):
    agent=os.environ.get('SEC_USER_AGENT','')
    if '@' not in agent: raise ValueError('set SEC_USER_AGENT to organization and real contact email')
    url=f'https://data.sec.gov/submissions/CIK{int(cik):010d}.json'
    req=Request(url,headers={'User-Agent':agent,'Accept':'application/json'})
    try:
        with urlopen(req,timeout=25) as resp: return json.load(resp)
    finally: time.sleep(0.25)

def sec_records(source, payload, since):
    cik=int(source['locator']); recent=payload['filings']['recent']
    if int(payload['cik'])!=cik: raise ValueError('CIK mismatch')
    for i,form in enumerate(recent['form']):
        if form!='8-K': continue
        items={x.strip() for x in recent['items'][i].split(',')}
        filed=date.fromisoformat(recent['filingDate'][i])
        if '2.02' not in items or filed<since: continue
        accession=recent['accessionNumber'][i]
        if not re.fullmatch(r'\d{10}-\d{2}-\d{6}',accession): raise ValueError('invalid accession')
        url=f'https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace("-", "")}/{accession}-index.html'
        yield dict(external_id=accession,event_type='earnings_disclosure',event_date=filed.isoformat(),published_date=filed.isoformat(),fiscal_period='',title='Form 8-K — Item 2.02 results disclosure',source_url=url,status='completed',is_demo=0)

def fetch_rss(url):
    with urlopen(Request(url,headers={'User-Agent':'Semiconductor Strategic Intelligence/0.2'}),timeout=25) as resp:
        raw=resp.read(4_000_001)
    if len(raw)>4_000_000 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper(): raise ValueError('unsupported RSS document')
    return raw

def rss_records(source,raw,since):
    root=ET.fromstring(raw)
    if root.tag!='rss': raise ValueError('expected RSS 2.0')
    for item in root.findall('./channel/item'):
        title=item.findtext('title','').strip(); link=item.findtext('link','').strip(); pub=item.findtext('pubDate','')
        if not (title and link and pub): continue
        published=parsedate_to_datetime(pub).date()
        if published<since: continue
        # Publication date of event notice, never inferred conference date.
        yield dict(external_id=item.findtext('guid') or link,event_type='event_notice',event_date=published.isoformat(),published_date=published.isoformat(),fiscal_period='',title=title,source_url=link,status='completed',is_demo=0)

def calendar_records(source, root, since):
    with (Path(root)/source['locator']).open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            if r['company'].upper()!=source['company']: continue
            if date.fromisoformat(r['event_date'])<since: continue
            if r['event_type'] not in ('earnings_call','investor_day','technology_conference','capital_markets_day','product_event'): raise ValueError('unsupported calendar event type')
            if not r['external_id'].strip(): raise ValueError('missing stable external ID')
            if r.get('published_date'): date.fromisoformat(r['published_date'])
            yield r

def save(db, source, r):
    sid=source['source_id']; ext=r['external_id']; demo=int(r.get('is_demo',0))
    # SEC accession is the event identity; calendar earnings use issuer fiscal period when supplied.
    identity=(source['company'],r['event_type'],str(demo),r['fiscal_period']) if r['event_type']=='earnings_call' and r.get('fiscal_period') else (source['company'],r['event_type'],str(demo),sid,ext)
    old=db.execute('SELECT event_id FROM event_sources WHERE source_id=? AND external_id=?',(sid,ext)).fetchone()
    eid=old[0] if old else 'disc-'+sha(json.dumps(identity))[:32]
    payload={k:v for k,v in r.items() if k!='external_id'}
    payload.update(event_id=eid,company=source['company'],is_demo=demo)
    prior=db.execute('SELECT event_id,company,event_type,is_demo FROM events WHERE event_id=?',(eid,)).fetchone()
    if prior and (prior['company'],prior['event_type'],prior['is_demo'])!=(source['company'],r['event_type'],demo): raise ValueError('event identity conflict')
    obs=sha(json.dumps([sid,ext,payload],sort_keys=True))
    fresh=not db.execute('SELECT 1 FROM event_observations WHERE observation_id=?',(obs,)).fetchone()
    primary=db.execute('SELECT source_id FROM event_sources WHERE event_id=? ORDER BY first_seen,source_id LIMIT 1',(eid,)).fetchone()
    if not prior or (fresh and (not primary or primary[0]==sid)): event(db,payload)
    db.execute('INSERT INTO event_sources VALUES(?,?,?,?,?,?,?) ON CONFLICT(source_id,external_id) DO UPDATE SET source_url=excluded.source_url,published_date=excluded.published_date,last_seen=excluded.last_seen',(eid,sid,ext,r['source_url'],r.get('published_date') or None,now(),now()))
    db.execute('INSERT OR IGNORE INTO event_observations VALUES(?,?,?,?,?)',(obs,eid,sid,now(),json.dumps(payload,sort_keys=True)))
    return fresh

def discover(db, since=None, root='.', provider=None, fetch=fetch_sec, rss_fetch=fetch_rss):
    setup(db); since=date.fromisoformat(since) if since else date.today()-timedelta(days=90)
    results=[]
    for s in db.execute('SELECT * FROM discovery_sources WHERE enabled=1 ORDER BY source_id').fetchall():
        if provider and s['provider']!=provider: continue
        with db:
            run=db.execute('INSERT INTO discovery_runs(source_id,started_at,status) VALUES(?,?,?)',(s['source_id'],now(),'running')).lastrowid
        try:
            rows=list(sec_records(s,fetch(s['locator']),since) if s['provider']=='sec' else rss_records(s,rss_fetch(s['locator']),since) if s['provider']=='rss' else calendar_records(s,root,since))
            with db:
                changed=sum(save(db,s,r) for r in rows)
                db.execute('UPDATE discovery_runs SET finished_at=?,status=?,records=? WHERE run_id=?',(now(),'ok',len(rows),run))
            results.append(dict(source=s['source_id'],status='ok',records=len(rows),new_observations=changed))
        except Exception as exc:
            with db: db.execute('UPDATE discovery_runs SET finished_at=?,status=?,error=? WHERE run_id=?',(now(),'error',str(exc)[:500],run))
            results.append(dict(source=s['source_id'],status='error',error=str(exc)[:500]))
    return results

def export_discovery(db,out,include_demo=False):
    setup(db); out=Path(out); out.mkdir(parents=True,exist_ok=True)
    data={}
    for name in ('event_sources','event_observations'):
        cur=db.execute(f'SELECT t.* FROM {name} t JOIN events e ON e.event_id=t.event_id WHERE e.is_demo=0 OR ? ORDER BY t.event_id,t.source_id',(int(include_demo),))
        rows=[dict(r) for r in cur]; data[name]=rows
        with (out/(name+'.csv')).open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=[c[0] for c in cur.description]); w.writeheader(); w.writerows([{k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in r.items()} for r in rows])
    (out/'discovery.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    health=[dict(r) for r in db.execute('''SELECT s.source_id,s.company,s.provider,s.enabled,r.finished_at,r.status,r.records, (SELECT COUNT(*) FROM event_sources es JOIN events e ON e.event_id=es.event_id WHERE es.source_id=s.source_id AND e.is_demo=0) AS cumulative_records FROM discovery_sources s LEFT JOIN discovery_runs r ON r.run_id=(SELECT MAX(run_id) FROM discovery_runs WHERE source_id=s.source_id) ORDER BY s.source_id''')]
    fields=['source_id','company','provider','enabled','finished_at','status','records','cumulative_records']
    with (out/'source_health.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(health)
    (out/'source_health.json').write_text(json.dumps(health,indent=2),encoding='utf-8')
    return {**{k:len(v) for k,v in data.items()},'source_health':len(health)}
