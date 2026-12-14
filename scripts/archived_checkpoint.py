"""Open a historical SQLite checkpoint for read-only maintenance audits."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import os
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def checkpoint_path(source, *, root=ROOT, scratch=None):
    """Prefer the existing file. Restore only the exact recorded backup when missing."""
    root = Path(root).resolve()
    source = Path(source)
    if not source.is_absolute():
        source = root / source
    if source.resolve() != source or source.suffix != '.sqlite3':
        raise ValueError('历史库路径无效')
    if source.parent == root / 'data/backups':
        group = 'backup'
    elif source.is_relative_to(root / 'data/imports'):
        group = 'import'
    else:
        raise ValueError('仅支持历史备份和导入阶段库')
    wal = Path(str(source) + '-wal')
    if os.path.lexists(str(source) + '-journal') or (wal.exists() and wal.stat().st_size):
        raise ValueError('原库仍有事务日志，不能按静态快照读取')
    if source.is_file():
        yield source
        return
    if any(os.path.lexists(str(source)+s) for s in ('', '-wal', '-shm')):
        raise ValueError('原路径存在异常或残留配套文件')
    relative = source.relative_to(root).as_posix()
    directory = root / 'data/archive/storage_20261214' / group
    name = hashlib.sha256(relative.encode()).hexdigest()[:24]+'.zip'
    archive = directory / name
    if not archive.is_file() or archive.resolve() != archive:
        raise FileNotFoundError(source)
    index_path = directory / 'index.json'
    if index_path.resolve() != index_path:
        raise ValueError('归档索引路径无效')
    index = json.loads(index_path.read_text(encoding='utf8'))
    records = [r for r in index if r['source'] == relative]
    if len(records) != 1 or records[0]['archive'] != archive.relative_to(root).as_posix():
        raise ValueError('归档索引与原路径不一致')
    record = records[0]
    if record.get('integrity_check', 'ok') != 'ok' or record.get('foreign_key_issues'):
        raise ValueError('归档记录未通过数据库检查')
    if record['files'].get('-wal', {}).get('bytes') or '-journal' in record['files']:
        raise ValueError('不能忽略归档中的事务日志')
    with archive.open('rb') as raw:
        digest = hashlib.sha256()
        while chunk := raw.read(1024*1024):
            digest.update(chunk)
        if digest.hexdigest() != record['sha256']:
            raise ValueError('归档校验失败')
        raw.seek(0)
        with zipfile.ZipFile(raw) as z, tempfile.TemporaryDirectory(dir=scratch) as temp:
            target = Path(temp).resolve()/'checkpoint.sqlite3'
            expected = record['files']['']
            if z.getinfo(relative).file_size != expected['bytes']:
                raise ValueError('快照大小不符')
            digest = hashlib.sha256()
            with z.open(relative) as src, target.open('xb') as dst:
                while chunk := src.read(1024*1024):
                    digest.update(chunk)
                    dst.write(chunk)
            if digest.hexdigest() != expected['sha256']:
                raise ValueError('快照校验失败')
            yield target
