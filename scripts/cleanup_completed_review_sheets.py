"""Clean regenerable contact sheets for fully committed textbook tasks only."""
from collections import defaultdict
from datetime import datetime
import hashlib,json,re,sqlite3,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'));import qj_book_pipeline as common
BOOKS={'pep_b_elective1':646,'pep_b_elective2':410,'pep_b_elective3':433,'pep_b_required2':606,
       'pep_b_required3':476,'pep_b_required4':571,'shanghai_elective1':589,'shanghai_elective2':418,
       'shanghai_elective3':30,'shanghai_required1':564,'shanghai_required2':611,
       'shanghai_required3':478,'shanghai_required4':25}
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def checked(p):
 p=Path(p);resolved=p.resolve();base=(ROOT/'data/imports').resolve()
 assert resolved.is_relative_to(base) and p.parent.name=='asset_review_sheets' and p.parent.parent.name in BOOKS
 assert re.fullmatch(r'sheet_\d+\.png',p.name) and p.is_file() and p.stat().st_nlink==1
 for part in [p,*p.parents]:
  if part==ROOT:break
  assert not part.is_symlink() and not part.is_junction()
 return resolved
def preflight():
 items=[];retained=[];verified_assets=0;statuses=defaultdict(list)
 with sqlite3.connect(common.LIVE.as_uri()+'?mode=ro',uri=True) as db:
  for sid,st in db.execute("select source_item_id,review_status from question_import_draft where source_item_id<>''"):statuses[sid].append(st)
  registered=set()
  for table,cols in [('question_asset',['file_path']),('question_import_draft_asset',['source_path','planned_file_path'])]:
   for row in db.execute('select '+','.join(cols)+' from '+table):
    for v in row:
     if v:
      p=Path(v);registered.add((p if p.is_absolute() else ROOT/p).resolve())
  for name,expected in BOOKS.items():
   try:
    d=ROOT/'data/imports'/name;payload=json.loads((d/'visual_payloads.json').read_text(encoding='utf8'));assert len(payload)==expected
    source_paths=[]
    for p in payload:
     assert statuses[p['source_item_id']]==['committed']
     for a in p['assets']:
      src=Path(a['source_path']);src=src if src.is_absolute() else ROOT/src
      assert src.is_file() and digest(src)==a['extra']['file_sha256'],str(src)
      source_paths.append(src.resolve())
    verified_assets+=len(source_paths)
    for sheet in (d/'asset_review_sheets').glob('sheet_*.png'):
     p=checked(sheet);assert p not in registered and p not in source_paths
     items.append({'path':p.relative_to(ROOT).as_posix(),'bytes':p.stat().st_size,'sha256':digest(p)})
   except (OSError,ValueError,AssertionError,KeyError,TypeError) as e:
    items=[x for x in items if not x['path'].startswith('data/imports/'+name+'/')]
    retained.append({'book':name,'reason':str(e)})
 return {'files':items,'retained_books':retained,'source_assets_checked':verified_assets}
def main():
 stamp=datetime.now().strftime('%Y%m%d_%H%M%S');prefix=ROOT/'reports'/('completed_review_sheet_cleanup_'+stamp)
 plan=preflight();Path(str(prefix)+'.plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf8')
 print(json.dumps({'stage':'plan','files':len(plan['files']),'mib':round(sum(x['bytes'] for x in plan['files'])/2**20,2),'retained':plan['retained_books']}),flush=True)
 if '--apply' not in sys.argv:return
 events=[]
 for item in plan['files']:
  try:
   p=checked(ROOT/item['path']);assert p.stat().st_size==item['bytes'] and digest(p)==item['sha256'];p.unlink();events.append({**item,'status':'removed'})
  except (OSError,AssertionError) as e:events.append({'path':item['path'],'status':'retained','reason':str(e)})
 with sqlite3.connect(common.LIVE.as_uri()+'?mode=ro',uri=True) as db:
  assert db.execute('pragma quick_check').fetchone()[0]=='ok';assert not db.execute('pragma foreign_key_check').fetchall()
 result={'status':'ok','removed_files':sum(x['status']=='removed' for x in events),'removed_bytes':sum(x.get('bytes',0) for x in events if x['status']=='removed'),
         'source_assets_checked':plan['source_assets_checked'],'retained_books':plan['retained_books'],
         'retained_files':[x for x in events if x['status']!='removed'],'events':events}
 Path(str(prefix)+'.result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print(json.dumps({k:v for k,v in result.items() if k!='events'},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
