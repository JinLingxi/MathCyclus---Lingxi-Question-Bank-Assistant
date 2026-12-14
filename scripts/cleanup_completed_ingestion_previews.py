"""Remove regenerable preview files only for fully committed textbook tasks."""
from collections import Counter, defaultdict
from datetime import datetime
import argparse, hashlib, json, os, re, sqlite3, sys, time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import qj_book_pipeline as common
ALLOWED=re.compile(r'(?:pep_[ab]_(?:required[1-4]|elective[1-3])|shanghai_(?:required[1-4]|elective[1-3])|sujiao_(?:required[12]|elective[12])|qj_(?:2010_2015|2016_2020|2021_2025))')
SUFFIX={'.tex','.pdf','.aux','.log','.out'}
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def checked(p):
    p=Path(p);resolved=p.resolve();base=(ROOT/'data/imports').resolve()
    assert resolved.is_relative_to(base) and p.parent.parent.resolve()==base and ALLOWED.fullmatch(p.parent.name)
    assert (p.name.startswith('preview_') and p.suffix in SUFFIX) or p.name=='compile_cache.json'
    for x in [p,*p.parents]:
        if x==ROOT:break
        assert not x.is_symlink() and not x.is_junction()
    assert p.is_file() and p.stat().st_nlink==1
    return resolved
def plan():
    live=common.LIVE; protected=set();counts=defaultdict(Counter);by_source=Counter();candidates=[];retained=[]
    with sqlite3.connect(live.as_uri()+'?mode=ro',uri=True) as db:
        for sid,status in db.execute("select source_item_id,review_status from question_import_draft where source_item_id<>''"):
            counts[sid][status]+=1;by_source[sid]+=1
        for table,cols in [('question_asset',['file_path']),('question_import_draft_asset',['source_path','planned_file_path'])]:
            for row in db.execute('select '+','.join(cols)+' from '+table):
                for v in row:
                    if v:
                        p=Path(v);protected.add((p if p.is_absolute() else ROOT/p).resolve())
        for d in (ROOT/'data/imports').iterdir():
            if not d.is_dir() or d.is_symlink() or d.is_junction() or not ALLOWED.fullmatch(d.name):continue
            payload=d/'visual_payloads.json'
            if not payload.is_file():continue
            try:
                rows=json.loads(payload.read_text(encoding='utf8'))
                ids=[r['source_item_id'] for r in rows]
            except (OSError,ValueError,KeyError,TypeError):retained.append({'path':d.name,'reason':'invalid_payload'});continue
            if not ids or len(ids)!=len(set(ids)) or any(by_source[sid]!=1 or counts[sid]!=Counter({'committed':1}) for sid in ids):
                retained.append({'path':d.name,'reason':'not_fully_committed'});continue
            for p in d.iterdir():
                if not p.is_file() or not ((p.name.startswith('preview_') and p.suffix in SUFFIX) or p.name=='compile_cache.json'):continue
                try:r=checked(p)
                except (OSError,AssertionError):retained.append({'path':p.relative_to(ROOT).as_posix(),'reason':'path_check'});continue
                if r in protected or p.stat().st_mtime>time.time()-3600:
                    retained.append({'path':p.relative_to(ROOT).as_posix(),'reason':'protected_or_recent'});continue
                candidates.append({'path':p.relative_to(ROOT).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p)})
        # Full-path references in every SQLite text column override cache classification.
        bypath={x['path'].casefold():x for x in candidates};references=set()
        for (table,) in db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' and name not like 'question_search%'").fetchall():
            safe=table.replace('"','""');cols=[r[1] for r in db.execute(f'pragma table_info("{safe}")') if 'TEXT' in (r[2] or '').upper()]
            if not cols:continue
            quoted=','.join('"'+c.replace('"','""')+'"' for c in cols)
            for row in db.execute(f'SELECT {quoted} FROM "{safe}"'):
                for v in row:
                    if not isinstance(v,str) or ('preview_' not in v.casefold() and 'compile_cache.json' not in v.casefold()):continue
                    normalized=v.replace('\\','/').casefold()
                    for path in bypath:
                        if path in normalized:references.add(path)
    ready=[]
    for e in candidates:
        if e['path'].casefold() in references:retained.append({**e,'reason':'database_text_reference'})
        else:ready.append(e)
    return {'files':ready,'retained':retained,'bytes':sum(x['bytes'] for x in ready)}
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true');a=parser.parse_args()
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S');prefix=ROOT/'reports'/('completed_ingestion_preview_cleanup_'+stamp)
    p=plan();Path(str(prefix)+'.plan.json').write_text(json.dumps(p,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'stage':'plan','files':len(p['files']),'mib':round(p['bytes']/2**20,2),'retained':len(p['retained'])}),flush=True)
    if not a.apply:return
    events=[]
    for i,e in enumerate(p['files'],1):
        try:
            path=checked(ROOT/e['path']);assert path.stat().st_size==e['bytes'] and sha(path)==e['sha256'];path.unlink();events.append({'path':e['path'],'bytes':e['bytes'],'status':'removed'})
        except (OSError,AssertionError) as exc:events.append({'path':e['path'],'status':'retained','reason':str(exc)})
        if i%500==0:print(json.dumps({'processed':i,'total':len(p['files'])}),flush=True)
    with sqlite3.connect(common.LIVE.as_uri()+'?mode=ro',uri=True) as db:
        integrity=db.execute('pragma quick_check').fetchone()[0];fk=len(db.execute('pragma foreign_key_check').fetchall())
    result={'status':'ok' if integrity=='ok' and fk==0 else 'audit_failed','removed_files':sum(x['status']=='removed' for x in events),
            'removed_bytes':sum(x.get('bytes',0) for x in events),'retained_or_failed':[x for x in events if x['status']!='removed'],
            'quick_check':integrity,'foreign_key_errors':fk,'events':events}
    Path(str(prefix)+'.result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('events','retained_or_failed')},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
