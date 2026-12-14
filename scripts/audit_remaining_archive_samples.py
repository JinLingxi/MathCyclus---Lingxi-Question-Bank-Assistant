"""Inspect representative retained snapshots and compare them to a protected checkpoint."""
from contextlib import closing
from datetime import datetime
import hashlib,json,sqlite3,sys,tempfile,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import compact_snapshot_bundles as bundles
from scripts.archived_checkpoint import checkpoint_path

SOURCE=ROOT/'reports/remaining_cold_archive_inventory_20261116_000528.json'
CHECKPOINT=ROOT/'data/backups/after_sujiao_bx2_completed_before_backup_cleanup_20261115_174323.sqlite3'
TEMPDIR=ROOT/'data/cache/remaining_archive_inspection'

def restore_check(archive,folder):
 with zipfile.ZipFile(archive) as z:
  manifest=json.loads(z.read('_manifest.json'))
  if 'members' in manifest:
   m,_=bundles.verify_zip(archive,folder)
   return folder/Path(m['base']).name,m
  target=folder/'snapshot.sqlite3';h=hashlib.sha256()
  with z.open('snapshot.sqlite3') as inp,target.open('xb') as out:
   for b in iter(lambda:inp.read(1024*1024),b''):out.write(b);h.update(b)
  assert h.hexdigest()==manifest['sha256'] and target.stat().st_size==manifest['bytes']
  return target,manifest

def count(db,sql):return db.execute(sql).fetchone()[0]
def inspect(entry):
 archive=(ROOT/entry['archive']).resolve();assert archive.is_relative_to((ROOT/'data/backups/cold_archives').resolve()) and archive.is_file()
 TEMPDIR.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='sample-',dir=TEMPDIR) as t:
  folder=Path(t).resolve();assert folder.is_relative_to(TEMPDIR.resolve()) and not folder.is_symlink() and not folder.is_junction()
  restored,manifest=restore_check(archive,folder)
  with checkpoint_path(CHECKPOINT, scratch=folder) as checkpoint, closing(sqlite3.connect(restored.as_uri()+'?mode=ro',uri=True)) as db:
   assert db.execute('pragma quick_check').fetchone()[0]=='ok'
   db.execute('attach database ? as retained',(checkpoint.as_uri()+'?mode=ro&immutable=1',))
   old={r[0] for r in db.execute("select name from main.sqlite_master where type='table'")};new={r[0] for r in db.execute("select name from retained.sqlite_master where type='table'")}
   out={'archive':entry['archive'],'original_path':entry['original_path'],'category':entry['category'],'quick_check':'ok','counts':{}}
   for table in ('question','question_import_draft','question_asset','question_analysis','question_revision','draft_review_event','book','book_exercise_question'):
    if table in old:out['counts'][table]=count(db,f'SELECT count(*) FROM main."{table}"')
   pairs={'question':'question_id','question_import_draft':'draft_id','question_asset':'asset_id','question_analysis':'question_id',
          'question_import_draft_asset':'draft_asset_id','question_revision':'revision_id','draft_review_event':'event_id',
          'book':'book_id','book_section':'section_id','book_exercise_question':'book_exercise_question_id',
          'import_report_item':'item_id','import_batch':'batch_id'}
   out['identifiers_missing_in_checkpoint']={}
   for table,key in pairs.items():
    if table in old and table in new:
     out['identifiers_missing_in_checkpoint'][table]=count(db,f'SELECT count(*) FROM main."{table}" o LEFT JOIN retained."{table}" n ON n."{key}"=o."{key}" WHERE n."{key}" IS NULL')
   for table,key in [('question','question_id'),('question_import_draft','draft_id')]:
    if table not in old or table not in new:continue
    col={r[1] for r in db.execute(f'pragma main.table_info("{table}")')};needed={'stem_tex','choices_json','answer_tex','solution_tex'}
    if needed<=col:
     out[table+'_content_changed']=count(db,f'''SELECT count(*) FROM main."{table}" o JOIN retained."{table}" n ON n."{key}"=o."{key}"
      WHERE o.stem_tex IS NOT n.stem_tex OR o.choices_json IS NOT n.choices_json OR o.answer_tex IS NOT n.answer_tex OR o.solution_tex IS NOT n.solution_tex''')
   return out

def main():
 data=json.loads(SOURCE.read_text(encoding='utf8'));categories={}
 for e in data['entries']:
  cat=e['category']
  if cat=='人教与沪教隔离演练':continue
  if cat not in categories or e['archive_bytes']>categories[cat]['archive_bytes']:categories[cat]=e
 result=[]
 for i,(cat,e) in enumerate(categories.items(),1):
  try:r=inspect(e)
  except Exception as exc:r={'archive':e['archive'],'original_path':e['original_path'],'category':cat,'error':str(exc)}
  result.append(r);print(json.dumps({'checked':i,'total':len(categories),'category':cat,'error':r.get('error'),'missing':{k:v for k,v in r.get('identifiers_missing_in_checkpoint',{}).items() if v}},ensure_ascii=False),flush=True)
 report={'status':'sample_complete','sample_count':len(result),'inventory_count':len(data['entries']),
         'checkpoint':CHECKPOINT.relative_to(ROOT).as_posix(),'results':result,
         'limitation':'每个类别仅抽取一份，不能据此证明全部归档没有独有历史状态；未删除任何归档。'}
 out=ROOT/'reports'/('remaining_cold_archive_samples_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
 out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print('report:',out,flush=True)
if __name__=='__main__':main()
