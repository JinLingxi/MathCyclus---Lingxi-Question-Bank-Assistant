"""Inventory three completed Sujiao stage-archive groups; deletion is explicit only."""
import argparse, hashlib, json, os, re, sqlite3, sys, zipfile
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import compact_completed_task_snapshots as compact
from services.database_service import connect_existing_database

BACKUPS=ROOT/'data/backups';COLD=BACKUPS/'cold_archives';LIVE=ROOT/'data/mathcyclus.sqlite3'
GROUPS={
 'sujiao_xb2_completed_20261115_160941':(109,('data/imports/sujiao_elective2/','data/backups/before_sujiao_xb2_section','data/backups/before_sujiao_elective2_20')),
 'sujiao_xb1_completed_20261114_225013':(84,('data/imports/sujiao_elective1/','data/backups/before_sujiao_xb1_section','data/backups/before_sujiao_xb1_batch_labels_','data/backups/before_sujiao_elective1_20','reports/sujiao_elective1_formal_commit_rehearsal_')),
 'sujiao_bx2_completed_20261115_174323':(17,('data/backups/before_sujiao_required2_20',)),
}
COUNTS={'sujiao-bx1-':946,'sujiao-bx2-':1259,'sujiao-xb1-':914,'sujiao-xb2-':563}
KEEP=[
 'before_sujiao_required1_formal_commit_20261109_230859.sqlite3',
 'before_sujiao_required2_formal_commit_20261113_224747.sqlite3',
 'before_sujiao_elective1_formal_commit_20261114_223803.sqlite3',
 'before_sujiao_elective2_formal_entry_20261115_111150.sqlite3',
 'after_sujiao_bx2_completed_before_backup_cleanup_20261115_174323.sqlite3',
]
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def checked(root,relative):
 root=root.resolve();p=root/relative;r=p.resolve()
 assert r.is_relative_to(COLD.resolve()) and p.parent.name in GROUPS
 assert p.suffix=='.zip' and re.fullmatch(r'[0-9a-f]{24}\.zip',p.name)
 for x in [p,*p.parents]:
  if x==root:break
  assert not x.is_symlink() and not x.is_junction()
 if p.exists():assert p.is_file() and p.stat().st_nlink==1
 return r
def safeguard():
 with sqlite3.connect(LIVE.as_uri()+'?mode=ro',uri=True) as db:
  assert db.execute('pragma quick_check').fetchone()[0]=='ok';assert not db.execute('pragma foreign_key_check').fetchall()
  for prefix,expected in COUNTS.items():
   assert dict(db.execute('select review_status,count(*) from question_import_draft where source_item_id like ? group by review_status',(prefix+'%',)))=={'committed':expected}
  formal=db.execute('select count(*) from question').fetchone()[0]
 kept=[]
 for name in KEEP:
  p=BACKUPS/name;assert p.is_file()
  assert not any(Path(str(p)+s).exists() and Path(str(p)+s).stat().st_size for s in ('-wal','-journal'))
  with sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True) as db:
   assert db.execute('pragma quick_check').fetchone()[0]=='ok';kept.append({'path':p.relative_to(ROOT).as_posix(),'questions':db.execute('select count(*) from question').fetchone()[0]})
 return {'formal_questions':formal,'retained_checkpoints':kept,'book_questions':sum(COUNTS.values())}
def build_plan():
 protected=safeguard();items=[]
 for group,(expected,prefixes) in GROUPS.items():
  folder=COLD/group;assert folder.is_dir() and not folder.is_symlink() and not folder.is_junction()
  files=sorted(folder.glob('*.zip'));assert len(files)==expected,(group,len(files))
  for index,p in enumerate(files,1):
   p=checked(ROOT,p.relative_to(ROOT));info=p.stat()
   with zipfile.ZipFile(p) as z:
    manifest=json.loads(z.read('_manifest.json'));base=manifest['base'].replace('\\','/')
    assert base.startswith(prefixes) and 'formal_commit_' not in base.replace('formal_commit_rehearsal_','rehearsal_')
    assert manifest['members'] and all(m.get('sha256') and m.get('path') for m in manifest['members'])
   items.append({'path':p.relative_to(ROOT).as_posix(),'bytes':info.st_size,'sha256':digest(p),'original_paths':[m['path'] for m in manifest['members']]})
   if len(items)%40==0:print(json.dumps({'inspected':len(items),'total':210}),flush=True)
 return {'mode':'inventory_only','groups':list(GROUPS),'files':items,'bytes':sum(i['bytes'] for i in items),'safeguard':protected}
def main():
 a=argparse.ArgumentParser();a.add_argument('--apply-plan',type=Path);args=a.parse_args()
 if not args.apply_plan:
  plan=build_plan();path=ROOT/'reports'/('sujiao_old_stage_archive_inventory_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
  path.write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps({'inventory':str(path),'files':len(plan['files']),'gib':round(plan['bytes']/2**30,3)}),flush=True);return
 path=args.apply_plan.resolve();assert path.parent==(ROOT/'reports').resolve() and path.name.startswith('sujiao_old_stage_archive_inventory_')
 plan=json.loads(path.read_text(encoding='utf8'));assert plan['mode']=='inventory_only' and plan['groups']==list(GROUPS)
 assert len(plan['files'])==sum(v[0] for v in GROUPS.values());safeguard()
 compact.checked_path=checked;events=[];journal=path.with_name(path.stem+'.deletion.jsonl')
 with journal.open('x',encoding='utf8') as out:
  for n,item in enumerate(plan['files'],1):
   try:
    p=checked(ROOT,item['path']);assert p.stat().st_size==item['bytes']
    compact.prune_verified(ROOT,item['path'],item['sha256']);result={'status':'deleted',**item}
   except Exception as e:result={'status':'retained','path':item['path'],'reason':str(e)}
   events.append(result);out.write(json.dumps(result,ensure_ascii=False)+'\n');out.flush();os.fsync(out.fileno())
   if n%20==0:print(json.dumps({'processed':n,'total':len(plan['files'])}),flush=True)
 result={'status':'complete','removed_files':sum(e['status']=='deleted' for e in events),
         'removed_bytes':sum(e.get('bytes',0) for e in events if e['status']=='deleted'),
         'retained':[e for e in events if e['status']!='deleted'],'safeguard_after':safeguard(),
         'disposition':'permanently_removed_old_intermediate_snapshots'}
 target=path.with_name(path.stem+'.result.json');target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps(result,ensure_ascii=False),flush=True)
if __name__=='__main__':main()
