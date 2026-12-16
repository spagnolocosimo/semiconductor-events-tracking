import csv
import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

VERSION = '1.0.0'
TOPICS = {
    'hbm': [r'\bHBM\d?[Ee]?\b', r'\bhigh.bandwidth memory\b'],
    'dram': [r'\bDRAM\b'], 'nand': [r'\bNAND\b'],
    'advanced_packaging': [r'\badvanced packaging\b', r'\bCoWoS\b', r'\bSoIC\b', r'\bhybrid bonding\b', r'\bchiplets?\b'],
    'photonics': [r'\bsilicon photonics\b', r'\bco.packaged optics\b', r'\bCPO\b'],
    'lithography': [r'\bEUV\b', r'\bhigh.NA\b', r'\blithography\b'],
    'advanced_nodes': [r'\bGAA\b', r'\bnanosheets?\b', r'\bCFET\b', r'\bbackside power\b', r'\b[123]nm\b'],
    'ai_compute': [r'\bAI\b', r'\bGPUs?\b', r'\bASICs?\b', r'\binference\b', r'\bhyperscalers?\b'],
    'capex': [r'\bcapex\b', r'\bcapital expenditures?\b', r'\bcapital spending\b'],
    'capacity': [r'\bcapacity\b', r'\butili[sz]ation\b', r'\bramp.up\b'],
    'demand': [r'\bdemand\b', r'\borders?\b', r'\bbacklog\b', r'\bdesign wins?\b'],
    'inventory': [r'\binventor(?:y|ies)\b'], 'pricing': [r'\bpricing\b', r'\bASP[s]?\b'],
    'execution': [r'\byields?\b', r'\bqualification\b', r'\bproduction ramp\b'],
    'risk': [r'\bexport controls?\b', r'\bbottlenecks?\b', r'\bdelays?\b', r'\btariffs?\b', r'\boversupply\b'],
}
SIGNALS = {
 'demand_expansion': r'\b(?:strong|growing|accelerating|increasing)\s+(?:customer\s+)?demand\b|\bdemand\s+(?:is\s+)?(?:accelerating|increasing|growing)\b',
 'demand_weakness': r'\b(?:weak|weakening|soft|slowing|declining)\s+(?:customer\s+)?demand\b|\bdemand\s+(?:is\s+)?(?:weakening|slowing|declining)\b',
 'capacity_expansion': r'\b(?:expand(?:ing)?|increase|increasing|adding)\s+(?:our\s+)?(?:production\s+)?capacity\b',
 'capex_increase': r'\b(?:increase|increasing|raise|raising|higher)\s+(?:our\s+)?(?:capex|capital spending|capital expenditures?)\b',
 'capex_decrease': r'\b(?:reduce|reducing|cut|lower|lowering)\s+(?:our\s+)?(?:capex|capital spending|capital expenditures?)\b',
 'supply_constraint': r'\b(?:fully booked|supply constrained|capacity constraints?|supply shortages?)\b',
 'commercialization': r'\b(?:customer qualification|volume production|design wins?|production ramp)\b',
 'pricing_pressure': r'\b(?:pricing pressure|lower ASPs?|price declines?)\b',
 'inventory_normalization': r'\binventory (?:normalization|correction|reduction)\b',
 'execution_risk': r'\b(?:delays?|postponed|qualification challenges?|yield challenges?)\b',
}
NEGATION = re.compile(r"\b(?:not|no|never|unlikely|cannot|can't|didn't|don't|doesn't|without)\b", re.I)
UNCERTAINTY = re.compile(r'\b(?:may|might|could|if|potential|possible|whether|expect|anticipate|plan|target)\b', re.I)
WORD = re.compile(r"\b[\w]+(?:[-'][\w]+)*\b")
STOP = set('the a an and or to of in is are was were be been being for on with as at by from it its we our you your they their this that these those i he she will would can could should have has had do does did not no but so about more also than then there here which who what when how all any some into up out over per one two quarter company year'.split())

def now(): return datetime.now(timezone.utc).isoformat()
def sha(s): return hashlib.sha256(s.encode('utf-8')).hexdigest()
def date(s):
    from datetime import date as D
    return D.fromisoformat(s).isoformat()
def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path); db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS events(event_id TEXT PRIMARY KEY, company TEXT NOT NULL, event_type TEXT NOT NULL, event_date TEXT NOT NULL, fiscal_period TEXT, title TEXT NOT NULL, source_url TEXT NOT NULL, status TEXT NOT NULL, is_demo INTEGER NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS documents(document_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(event_id), source_url TEXT NOT NULL, published_date TEXT NOT NULL, acquired_at TEXT NOT NULL, rights TEXT NOT NULL, language TEXT NOT NULL, content_hash TEXT NOT NULL, text TEXT NOT NULL, revision INTEGER NOT NULL, UNIQUE(event_id,source_url,content_hash));
    CREATE TABLE IF NOT EXISTS analyses(document_id TEXT NOT NULL REFERENCES documents(document_id), version TEXT NOT NULL, word_count INTEGER NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(document_id,version));
    CREATE TABLE IF NOT EXISTS keywords(document_id TEXT NOT NULL, version TEXT NOT NULL, topic TEXT NOT NULL, count INTEGER NOT NULL, per_10000 REAL NOT NULL, PRIMARY KEY(document_id,version,topic), FOREIGN KEY(document_id,version) REFERENCES analyses(document_id,version));
    CREATE TABLE IF NOT EXISTS signals(document_id TEXT NOT NULL, version TEXT NOT NULL, signal TEXT NOT NULL, line_no INTEGER NOT NULL, speaker TEXT NOT NULL, role TEXT NOT NULL, section TEXT NOT NULL, evidence TEXT NOT NULL, stance TEXT NOT NULL, PRIMARY KEY(document_id,version,signal,line_no,evidence), FOREIGN KEY(document_id,version) REFERENCES analyses(document_id,version));
    CREATE TABLE IF NOT EXISTS terms(document_id TEXT NOT NULL, version TEXT NOT NULL, term TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(document_id,version,term), FOREIGN KEY(document_id,version) REFERENCES analyses(document_id,version));
    ''')
    return db

def valid_url(s):
    p = urlparse(s)
    if p.scheme not in ('http','https') or not p.netloc: raise ValueError('source_url must be HTTP(S)')
    return s

def event(db, item):
    eid = item['event_id'].strip()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+',eid): raise ValueError('invalid event_id')
    status = item.get('status','scheduled')
    if status not in ('scheduled','completed','cancelled','postponed'): raise ValueError('invalid event status')
    demo = int(item.get('is_demo',0))
    if demo not in (0,1): raise ValueError('is_demo must be 0 or 1')
    old = db.execute('SELECT is_demo FROM events WHERE event_id=?',(eid,)).fetchone()
    if old and old['is_demo'] != demo: raise ValueError('cannot change demo classification')
    values = (eid,item['company'].strip().upper(),item['event_type'],date(item['event_date']),item.get('fiscal_period',''),item['title'],valid_url(item['source_url']),status,demo,now())
    db.execute('''INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(event_id) DO UPDATE SET company=excluded.company,event_type=excluded.event_type,event_date=excluded.event_date,fiscal_period=excluded.fiscal_period,title=excluded.title,source_url=excluded.source_url,status=excluded.status,updated_at=excluded.updated_at''',values)
    return eid

def ingest(db, item, text):
    eid = item['event_id']; source = valid_url(item['source_url']); pub = date(item['published_date'])
    if item.get('rights') not in ('owned','licensed','permitted','demo'): raise ValueError('explicit permitted rights required')
    ev = db.execute('SELECT * FROM events WHERE event_id=?',(eid,)).fetchone()
    if not ev: raise ValueError('unknown event_id; import event first')
    if bool(ev['is_demo']) != (item['rights']=='demo'): raise ValueError('demo rights/event mismatch')
    if item.get('language','en') != 'en': raise ValueError('MVP analysis supports English only')
    text = text.replace('\r\n','\n').strip()
    if not text: raise ValueError('empty transcript')
    h=sha(text); did=sha(eid+'\n'+source+'\n'+h)
    revision=db.execute('SELECT COALESCE(MAX(revision),0)+1 FROM documents WHERE event_id=? AND source_url=?',(eid,source)).fetchone()[0]
    db.execute('INSERT OR IGNORE INTO documents VALUES(?,?,?,?,?,?,?,?,?,?)',(did,eid,source,pub,now(),item['rights'],'en',h,text,revision))
    analyze(db,did)
    return did

def analyze(db,did):
    doc=db.execute('SELECT * FROM documents WHERE document_id=?',(did,)).fetchone()
    if db.execute('SELECT 1 FROM analyses WHERE document_id=? AND version=?',(did,VERSION)).fetchone(): return
    # Optional speaker header syntax: [CEO | Jane Doe | prepared] or [analyst | Alex | qa]
    speaker='unknown'; role='unknown'; section='unknown'; lines=[]
    for number,line in enumerate(doc['text'].splitlines(),1):
        match=re.fullmatch(r'\[([^|]+)\|([^|]+)\|([^|]+)\]',line.strip())
        if match:
            role,speaker,section=(x.strip() for x in match.groups()); role=role.lower(); section=section.lower(); continue
        if line.strip(): lines.append((number,line.strip(),speaker,role,section))
    body='\n'.join(x[1] for x in lines); words=WORD.findall(body); n=len(words)
    db.execute('INSERT INTO analyses VALUES(?,?,?,?)',(did,VERSION,n,now()))
    for topic,patterns in TOPICS.items():
        count=len(list(re.finditer('|'.join('(?:'+p+')' for p in patterns),body,re.I)))
        db.execute('INSERT INTO keywords VALUES(?,?,?,?,?)',(did,VERSION,topic,count,round(count*10000/n,4) if n else 0))
    counts=Counter(w.lower() for w in words if len(w)>2 and w.lower() not in STOP and not w.isdigit())
    db.executemany('INSERT INTO terms VALUES(?,?,?,?)',[(did,VERSION,w,c) for w,c in counts.most_common(100)])
    for number,line,speaker,role,section in lines:
        for sentence in re.split(r'(?<=[.!?])\s+',line):
            for signal,pattern in SIGNALS.items():
                if re.search(pattern,sentence,re.I):
                    stance='question' if role=='analyst' or sentence.endswith('?') else 'negation_review' if NEGATION.search(sentence) else 'conditional_or_forward' if UNCERTAINTY.search(sentence) else 'candidate'
                    db.execute('INSERT OR IGNORE INTO signals VALUES(?,?,?,?,?,?,?,?,?)',(did,VERSION,signal,number,speaker,role,section,sentence,stance))

def export(db, out, include_demo=False):
    out=Path(out); out.mkdir(parents=True,exist_ok=True)
    filt='1=1' if include_demo else 'e.is_demo=0'
    # One latest revision per source, then one source per event selected deterministically by publication date and URL.
    # This avoids double-counting alternate transcripts; all document metadata remains available.
    from .acquisition import setup
    setup(db)
    chosen=f'''WITH revisions AS (SELECT d.*, ROW_NUMBER() OVER(PARTITION BY d.event_id,d.source_url ORDER BY d.revision DESC) AS rev_rank FROM documents d JOIN events e ON e.event_id=d.event_id WHERE {filt}), ranked AS (SELECT *, ROW_NUMBER() OVER(PARTITION BY event_id ORDER BY CASE COALESCE((SELECT completeness FROM transcript_quality q WHERE q.document_id=revisions.document_id),'unknown') WHEN 'full' THEN 0 WHEN 'partial' THEN 2 ELSE 1 END, published_date DESC,source_url ASC,document_id ASC) AS rn FROM revisions WHERE rev_rank=1), selected AS (SELECT * FROM ranked WHERE rn=1)'''
    queries={
      'events':(f'SELECT e.* FROM events e WHERE {filt} ORDER BY event_date,event_id',()),
      'documents':(f'SELECT d.document_id,d.event_id,d.source_url,d.published_date,d.acquired_at,d.rights,d.language,d.content_hash,d.revision,e.is_demo FROM documents d JOIN events e ON e.event_id=d.event_id WHERE {filt} ORDER BY d.event_id,d.source_url,d.revision',()),
      'keywords':(chosen+' SELECT e.event_id,e.company,e.event_date,e.fiscal_period,e.is_demo,s.document_id,s.source_url,k.topic,k.count,k.per_10000,a.word_count FROM selected s JOIN events e ON e.event_id=s.event_id JOIN keywords k ON k.document_id=s.document_id JOIN analyses a ON a.document_id=k.document_id AND a.version=k.version WHERE k.version=? ORDER BY e.event_date,e.event_id,k.topic',(VERSION,)),
      'signals':(chosen+' SELECT e.event_id,e.company,e.event_date,e.is_demo,s.source_url,g.document_id,g.signal,g.line_no,g.speaker,g.role,g.section,g.stance FROM selected s JOIN events e ON e.event_id=s.event_id JOIN signals g ON g.document_id=s.document_id WHERE g.version=? ORDER BY e.event_date,e.event_id,g.line_no,g.signal',(VERSION,)),
      'terms':(chosen+' SELECT e.event_id,e.company,e.event_date,e.is_demo,s.document_id,t.term,t.count FROM selected s JOIN events e ON e.event_id=s.event_id JOIN terms t ON t.document_id=s.document_id WHERE t.version=? ORDER BY e.event_date,e.event_id,t.count DESC,t.term',(VERSION,)),
    }
    result={}
    for name,(sql,args) in queries.items():
        cur=db.execute(sql,args); rows=[dict(r) for r in cur]; result[name]=rows
        with (out/(name+'.csv')).open('w',newline='',encoding='utf-8') as f:
            writer=csv.DictWriter(f,fieldnames=[x[0] for x in cur.description]); writer.writeheader(); writer.writerows([{k: ("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in r.items()} for r in rows])
    groups={}
    for r in result['keywords']:
        month=r['event_date'][:7]; key=(month,r['topic'],r['is_demo']); g=groups.setdefault(key,{'mentions':0,'words':0,'companies':set(),'events':0,'mentioning_companies':set()}); g['mentions']+=r['count']; g['words']+=r['word_count']; g['companies'].add(r['company']); g['events']+=1
        if r['count']: g['mentioning_companies'].add(r['company'])
    momentum=[]
    for (month,topic,demo),g in sorted(groups.items()):
        momentum.append(dict(month=month,topic=topic,is_demo=demo,mentions=g['mentions'],word_count=g['words'],per_10000=round(10000*g['mentions']/g['words'],4) if g['words'] else 0,companies_covered=len(g['companies']),companies_mentioning=len(g['mentioning_companies']),events=g['events']))
    result['monthly_momentum']=momentum
    with (out/'monthly_momentum.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=['month','topic','is_demo','mentions','word_count','per_10000','companies_covered','companies_mentioning','events']); w.writeheader(); w.writerows(momentum)
    (out/'intelligence.json').write_text(json.dumps({'analysis_version':VERSION,'includes_demo':include_demo,'data':result},indent=2),encoding='utf-8')
    return {k:len(v) for k,v in result.items()}
