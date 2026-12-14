"""Inventory retained cold archives and original purposes; never deletes data."""
from collections import Counter,defaultdict
from datetime import datetime
import json,re,sqlite3,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
COLD=ROOT/'data/backups/cold_archives';DB=ROOT/'data/mathcyclus.sqlite3'
GROUPS=['completed_tasks_20261108_222128','snapshot_bundles_20261108_230945',
        'selected_backup_copies_20261109_144029','xiang_completed_20261109_075327',
        'report_rehearsals_20261109_231558']
def classify(group,path,manifest):
 p=path.replace('\\','/').lower();family=str(manifest.get('group') or manifest.get('family') or '').lower()
 if group.startswith('xiang_'):return '湘教任务阶段快照'
 if group.startswith('report_rehearsals'):return '人教与沪教隔离演练'
 if 'smoke' in p or 'accept_' in p:return '功能测试与验收'
 if 'schema_migration' in p:return '数据库结构或数据迁移'
 if 'qj' in p or 'qj' in family:return '清北强基任务快照'
 if 'amc' in p or 'amc' in family:return 'AMC竞赛任务快照'
 if 'shanghai' in p:return '沪教任务快照'
 if 'pep_' in p or 'pep_' in family:return '人教任务快照'
 if re.search(r'(?:codex_20\d{2}_restart|20\d{2}_visual|before_20\d{2}_)',p) or 'gaokao_' in family:return '高考录题快照'
 return '其他或需逐项辨认'
def main():
 groups=[];categories=defaultdict(lambda:{'files':0,'bytes':0});entries=[];issues=[]
 for name in GROUPS:
  directory=COLD/name;assert directory.is_dir() and not directory.is_symlink() and not directory.is_junction()
  group={'name':name,'files':0,'bytes':0,'source_categories':Counter()}
  for path in sorted(directory.glob('*.zip')):
   if path.is_symlink():issues.append({'path':str(path),'issue':'symlink'});continue
   try:
    with zipfile.ZipFile(path) as z:
     meta=json.loads(z.read('_manifest.json'));source=str(meta.get('base') or meta.get('path') or '')
     assert source
     kind=classify(name,source,meta);size=path.stat().st_size
     member_count=len(meta.get('members') or [1]);group['files']+=1;group['bytes']+=size;group['source_categories'][kind]+=1
     categories[kind]['files']+=1;categories[kind]['bytes']+=size
     entries.append({'archive':path.relative_to(ROOT).as_posix(),'archive_bytes':size,'original_path':source,'category':kind,'members':member_count})
   except (OSError,AssertionError,ValueError,KeyError,zipfile.BadZipFile) as e:issues.append({'path':str(path),'issue':str(e)})
  group['source_categories']=dict(group['source_categories']);groups.append(group)
 standalone=[]
 for name,manifest in [('historical_backups_20261103.zip','_archive_manifest.json'),('maintenance_sources_20261103.zip','script_manifest.json')]:
  path=COLD/name
  with zipfile.ZipFile(path) as z:
   meta=json.loads(z.read(manifest));names=z.namelist()
  standalone.append({'name':name,'bytes':path.stat().st_size,'zip_entries':len(names),'manifest_type':type(meta).__name__})
 with sqlite3.connect(DB.as_uri()+'?mode=ro',uri=True) as db:
  pending_total=db.execute("select count(*) from question_import_draft where review_status='needs_review'").fetchone()[0]
  statuses={}
  for label,pat in [('强基','%qj%'),('AMC','%amc%'),('湘教','%xiang%'),('人教','%pep%'),('沪教','%shanghai%')]:
   statuses[label]=dict(db.execute('select review_status,count(*) from question_import_draft where source_item_id like ? group by review_status',(pat,)))
  integrity=db.execute('pragma quick_check').fetchone()[0];fk=len(db.execute('pragma foreign_key_check').fetchall())
 result={'created_at':datetime.now().isoformat(),'mode':'read_only_inventory','deleted_files':0,'archive_groups':groups,
         'source_categories':dict(categories),'standalone_archives':standalone,'draft_statuses':statuses,
         'pending_drafts_total':pending_total,'database_quick_check':integrity,'foreign_key_errors':fk,'issues':issues,'entries':entries,
         'limitations':['仅依据归档内清单识别原路径，未逐份解压检查内容。','数据库快照包含创建时的全库状态，不等于仅含目录名对应的任务。','无静态引用不等于可以删除。']}
 path=ROOT/'reports'/('remaining_cold_archive_inventory_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
 path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print(json.dumps({'report':str(path.relative_to(ROOT)),'archive_groups':groups,'source_categories':dict(categories),'standalone':standalone,'draft_statuses':statuses,'pending_total':pending_total,'issues':len(issues)},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
