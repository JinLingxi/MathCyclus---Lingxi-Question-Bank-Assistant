"""One-time label transfer. Default mode rolls back the schema and data together."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import argparse
import sqlite3
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from services.database_service import DEFAULT_DATABASE_PATH, connect_existing_database
from services.exam_taxonomy_pilot_service import PILOT_DB
from services.schema_migration_service import list_migration_files, apply_one_migration, backup_database, migration_status

TABLES = ('node','method','method_placement','classification','reviewed_solution')
KEY = 'taxonomy_import_v1'


def snapshot(conn, prefix):
    return {name: [tuple(row) for row in conn.execute(f'SELECT * FROM {prefix}_{name} ORDER BY 1,2,3' if name=='classification' else f'SELECT * FROM {prefix}_{name} ORDER BY 1')] for name in TABLES}


def migrate(source, target, apply=False):
    if source.resolve()==target.resolve():
        raise ValueError('源库和目标库不能相同')
    files = [f for f in list_migration_files() if f.version==23 and f.name=='question_taxonomy']
    if len(files)!=1:
        raise ValueError('未找到知识方法迁移文件')
    status=migration_status(target)
    if status['checksum_mismatches'] or status['current_version'] not in (22,23):
        raise ValueError('请核对已有数据库版本')
    with closing(connect_existing_database(target)) as db:
        if db.execute('SELECT 1 FROM app_meta WHERE key=?',(KEY,)).fetchone():
            print('已经完成迁移，保留正式库后续编辑。')
            return
        with closing(connect_existing_database(source,readonly=True)) as src:
            src.execute('BEGIN')
            data=snapshot(src,'pilot')
            if not all(data.values()):
                raise ValueError('源目录或标签不完整')
            if apply:
                print('迁移前备份',backup_database(target,datetime.now().strftime('%Y%m%d_%H%M%S')),flush=True)
            db.execute('BEGIN IMMEDIATE')
            try:
                if db.execute('SELECT 1 FROM app_meta WHERE key=?',(KEY,)).fetchone():
                    raise ValueError('另一进程已导入')
                before=[tuple(r) for r in db.execute('select * from question_knowledge_area order by 1,2')]
                if not db.execute('SELECT 1 FROM schema_migration WHERE version=23').fetchone():
                    apply_one_migration(db,files[0])
                if any(snapshot(db,'taxonomy').values()):
                    raise ValueError('正式库已有独立目录或标签，不覆盖')
                db.execute('PRAGMA defer_foreign_keys=ON')
                for name,entries in data.items():
                    bind=','.join('?' for _ in entries[0])
                    db.executemany(f'INSERT INTO taxonomy_{name} VALUES({bind})',entries)
                    if db.execute(f'PRAGMA foreign_key_check(taxonomy_{name})').fetchone():
                        raise ValueError('关联失效 '+name)
                if data!=snapshot(db,'taxonomy'):
                    raise ValueError('回读核对失败')
                if before!=[tuple(r) for r in db.execute('select * from question_knowledge_area order by 1,2')]:
                    raise ValueError('旧知识板块关联发生变化')
                db.execute('INSERT INTO app_meta(key,value,updated_at) VALUES(?,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)',(KEY,))
                print({k:len(v)for k,v in data.items()},'旧关联',len(before))
                if apply:
                    db.commit()
                    print('提交完成')
                else:
                    db.rollback()
                    print('仅演练')
            except Exception:
                db.rollback()
                raise


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    migrate(PILOT_DB,Path(DEFAULT_DATABASE_PATH),parser.parse_args().apply)
