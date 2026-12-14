"""Read-only sample audit of archived stage snapshots against a retained checkpoint."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime
import json, re, sqlite3, sys, tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import compact_snapshot_bundles as bundles
from scripts.archived_checkpoint import checkpoint_path

INVENTORY=ROOT/'reports/sujiao_old_stage_archive_inventory_20261115_182334.json'
CHECKPOINT=ROOT/'data/backups/after_sujiao_bx2_completed_before_backup_cleanup_20261115_174323.sqlite3'
TEMPBASE=ROOT/'data/cache/sujiao_archive_readonly_audit'

def category(path):
    name=Path(path).name
    if name.startswith('staged_'):return 'staged'
    if name.startswith('stage_baseline_'):return 'stage_baseline'
    if 'section' in name and 'label' in name:return 'section_labels'
    if name.startswith('before_sujiao_'):return 'pre_stage'
    if 'formal_commit_rehearsal_' in path:return 'rehearsal'
    return 'other'

def count(db,sql):return db.execute(sql).fetchone()[0]
def inspect(archive):
    TEMPBASE.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='inspection-',dir=TEMPBASE) as name:
        folder=Path(name).resolve();assert folder.is_relative_to(TEMPBASE.resolve()) and not folder.is_symlink() and not folder.is_junction()
        manifest,counts=bundles.verify_zip(archive,folder)
        restored=folder/Path(manifest['base']).name
        with checkpoint_path(CHECKPOINT, scratch=folder) as checkpoint, closing(sqlite3.connect(restored.as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('ATTACH DATABASE ? AS retained',(checkpoint.as_uri()+'?mode=ro&immutable=1',))
            tables={r[0] for r in db.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
            out={'archive':str(archive.relative_to(ROOT)),'original':manifest['base'],'category':category(manifest['base']),
                 'quick_check':'ok','counts':counts}
            if 'question' in tables:
                out['formal_ids_missing_from_retained']=count(db,'SELECT count(*) FROM main.question o LEFT JOIN retained.question n ON n.question_id=o.question_id WHERE n.question_id IS NULL')
                out['formal_content_changed_in_retained']=count(db,"""SELECT count(*) FROM main.question o JOIN retained.question n ON n.question_id=o.question_id
                    WHERE o.stem_tex IS NOT n.stem_tex OR o.choices_json IS NOT n.choices_json OR o.answer_tex IS NOT n.answer_tex OR o.solution_tex IS NOT n.solution_tex""")
            if 'question_import_draft' in tables:
                out['draft_ids_missing_from_retained']=count(db,'SELECT count(*) FROM main.question_import_draft o LEFT JOIN retained.question_import_draft n ON n.draft_id=o.draft_id WHERE n.draft_id IS NULL')
                out['other_task_drafts_missing_from_retained']=count(db,"""SELECT count(*) FROM main.question_import_draft o LEFT JOIN retained.question_import_draft n ON n.draft_id=o.draft_id
                    WHERE n.draft_id IS NULL AND o.source_item_id NOT LIKE 'sujiao-%'""")
                out['other_task_draft_content_changed_in_retained']=count(db,"""SELECT count(*) FROM main.question_import_draft o JOIN retained.question_import_draft n ON n.draft_id=o.draft_id
                    WHERE o.source_item_id NOT LIKE 'sujiao-%' AND (o.stem_tex IS NOT n.stem_tex OR o.choices_json IS NOT n.choices_json OR o.answer_tex IS NOT n.answer_tex OR o.solution_tex IS NOT n.solution_tex)""")
                out['sujiao_draft_content_changed_in_retained']=count(db,"""SELECT count(*) FROM main.question_import_draft o JOIN retained.question_import_draft n ON n.draft_id=o.draft_id
                    WHERE o.source_item_id LIKE 'sujiao-%' AND (o.stem_tex IS NOT n.stem_tex OR o.choices_json IS NOT n.choices_json OR o.answer_tex IS NOT n.answer_tex OR o.solution_tex IS NOT n.solution_tex)""")
            id_columns={'question_analysis':'question_id','question_asset':'asset_id','question_import_draft_asset':'draft_asset_id',
                        'book':'book_id','book_section':'section_id','book_exercise_question':'book_exercise_question_id',
                        'question_revision':'revision_id','draft_review_event':'event_id','import_report_item':'item_id','import_batch':'batch_id'}
            retained_tables={r[0] for r in db.execute("SELECT name FROM retained.sqlite_master WHERE type='table'")}
            out['other_missing_identifiers']={}
            for table,key in id_columns.items():
                if table not in tables or table not in retained_tables:continue
                out['other_missing_identifiers'][table]=count(db,f'SELECT count(*) FROM main."{table}" o LEFT JOIN retained."{table}" n ON n."{key}"=o."{key}" WHERE n."{key}" IS NULL')
            return out

def main():
    data=json.loads(INVENTORY.read_text(encoding='utf8'));families=defaultdict(list)
    for row in data['files']:
        group=Path(row['path']).parent.name;original=row['original_paths'][0];families[(group,category(original))].append(row)
    selected=[]
    for (group,cat),rows in sorted(families.items()):
        rows.sort(key=lambda x:re.search(r'20\d{6}_\d{6}',x['original_paths'][0]).group() if re.search(r'20\d{6}_\d{6}',x['original_paths'][0]) else x['original_paths'][0])
        indices=sorted(set([0,len(rows)//2,len(rows)-1])) if cat=='pre_stage' else [len(rows)//2]
        selected.extend(rows[i] for i in indices)
    result=[]
    for i,row in enumerate(selected,1):
        archive=(ROOT/row['path']).resolve();assert archive.is_relative_to((ROOT/'data/backups/cold_archives').resolve()) and archive.is_file()
        r=inspect(archive);result.append(r);print(json.dumps({'checked':i,'total':len(selected),'missing_other_drafts':r.get('other_task_drafts_missing_from_retained'),'changed_other_drafts':r.get('other_task_draft_content_changed_in_retained')}),flush=True)
    report={'status':'sample_audit_complete','selected':len(result),'inventory_total':len(data['files']),
            'scope':'代表性抽样，不能证明全部历史状态均可由当前快照重建','checkpoint':str(CHECKPOINT.relative_to(ROOT)),'results':result}
    target=ROOT/'reports'/('sujiao_archive_sample_audit_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8');print(json.dumps({'report':str(target),'checked':len(result)},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
