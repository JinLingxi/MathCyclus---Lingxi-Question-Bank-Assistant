"""Remove rebuilt browser preview artifacts for fully committed book tasks."""
from collections import defaultdict
from datetime import datetime
import hashlib,json,re,sqlite3,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'));import qj_book_pipeline as common
ALLOWED=re.compile(r'(?:pep_[ab]_(?:required[1-4]|elective[1-3])|shanghai_(?:required[1-4]|elective[1-3])|sujiao_(?:required[12]|elective[12])|qj_(?:2010_2015|2016_2020|2021_2025))')
NAMES={'browser_preview.html','browser_first_screen.png'}
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def checked(p):
 p=Path(p);resolved=p.resolve();base=(ROOT/'data/imports').resolve()
 assert resolved.is_relative_to(base) and p.parent.parent.resolve()==base and ALLOWED.fullmatch(p.parent.name)
 assert p.name in NAMES and p.is_file() and p.stat().st_nlink==1
 for a in [p,*p.parents]:
  if a==ROOT:break
  assert not a.is_symlink() and not a.is_junction()
 return resolved
def preflight():
 files=[];retained=[];statuses=defaultdict(list);source_checked=0
 with sqlite3.connect(common.LIVE.as_uri()+'?mode=ro',uri=True) as db:
  assert db.execute('pragma quick_check').fetchone()[0]=='ok'
  for sid,st in db.execute("select source_item_id,review_status from question_import_draft where source_item_id<>''"):statuses[sid].append(st)
  paths=set()
  for table,cols in [('question_asset',['file_path']),('question_import_draft_asset',['source_path','planned_file_path'])]:
   for row in db.execute('select '+','.join(cols)+' from '+table):
    for v in row:
     if v:
      p=Path(v);paths.add((p if p.is_absolute() else ROOT/p).resolve())
  for d in (ROOT/'data/imports').iterdir():
   if not d.is_dir() or d.is_symlink() or d.is_junction() or not ALLOWED.fullmatch(d.name):continue
   try:
    pp=d/'visual_payloads.json';browser=d/'preview_browser_checks.json'
    if not pp.is_file() or not browser.is_file():continue
    rows=json.loads(pp.read_text(encoding='utf8'));check=json.loads(browser.read_text(encoding='utf8'))
    assert rows and check['status']=='ok' and check['payload_sha256']==digest(pp) and check['questions']==len(rows)
    assert len({p['source_item_id'] for p in rows})==len(rows)
    source=[]
    for p in rows:
     assert statuses[p['source_item_id']]==['committed']
     for a in p.get('assets',[]):
      f=Path(a['source_path']);f=f if f.is_absolute() else ROOT/f
      assert f.is_file() and digest(f)==a['extra']['file_sha256'],str(f);source.append(f.resolve())
    source_checked+=len(source)
    for name in NAMES:
     candidate=d/name
     if not candidate.exists():continue
     candidate=checked(candidate);assert candidate not in paths and candidate not in source
     files.append({'path':candidate.relative_to(ROOT).as_posix(),'bytes':candidate.stat().st_size,'sha256':digest(candidate)})
   except (OSError,ValueError,KeyError,TypeError,AssertionError) as e:
    files=[x for x in files if not x['path'].startswith('data/imports/'+d.name+'/')]
    retained.append({'task':d.name,'reason':str(e)})
 return {'files':files,'retained':retained,'source_assets_checked':source_checked}
def main():
 stamp=datetime.now().strftime('%Y%m%d_%H%M%S');prefix=ROOT/'reports'/('completed_browser_preview_cleanup_'+stamp)
 plan=preflight();Path(str(prefix)+'.plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print(json.dumps({'stage':'plan','files':len(plan['files']),'mib':round(sum(x['bytes'] for x in plan['files'])/2**20,2),'retained':plan['retained']}),flush=True)
 if '--apply' not in sys.argv:return
 events=[]
 for row in plan['files']:
  try:
   p=checked(ROOT/row['path']);assert p.stat().st_size==row['bytes'] and digest(p)==row['sha256'];p.unlink();events.append({**row,'status':'removed'})
  except (OSError,AssertionError) as e:events.append({'path':row['path'],'status':'retained','reason':str(e)})
 with sqlite3.connect(common.LIVE.as_uri()+'?mode=ro',uri=True) as db:
  assert db.execute('pragma quick_check').fetchone()[0]=='ok';assert not db.execute('pragma foreign_key_check').fetchall()
 result={'status':'ok','removed_files':sum(x['status']=='removed' for x in events),'removed_bytes':sum(x.get('bytes',0) for x in events if x['status']=='removed'),
         'source_assets_checked':plan['source_assets_checked'],'retained_tasks':plan['retained'],'retained_files':[x for x in events if x['status']!='removed'],'events':events}
 Path(str(prefix)+'.result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps({k:v for k,v in result.items() if k!='events'},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
