"""Compare two standalone ZIP manifests to their retained source files."""
import hashlib,json,zipfile
from datetime import datetime
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
def main():
 result=[]
 for filename,manifest_name,source in [('historical_backups_20261103.zip','_archive_manifest.json',ROOT/'.backups'),('maintenance_sources_20261103.zip','script_manifest.json',ROOT)]:
  archive=ROOT/'data/backups/cold_archives'/filename
  with zipfile.ZipFile(archive) as z:entries=json.loads(z.read(manifest_name))['entries']
  same=[];missing=[];changed=[]
  for item in entries:
   path=(source/item['path']).resolve();assert path.is_relative_to(source.resolve())
   if not path.is_file():missing.append(item['path'])
   elif path.stat().st_size==item['bytes'] and digest(path)==item['sha256']:same.append(item['path'])
   else:changed.append(item['path'])
  result.append({'archive':archive.relative_to(ROOT).as_posix(),'archive_bytes':archive.stat().st_size,
                 'entries':len(entries),'identical':len(same),'missing':missing,'changed':changed,
                 'note':'一致不代表删除后仍保有第二份灾备副本。'})
 out=ROOT/'reports'/('standalone_archive_copy_comparison_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
 out.write_text(json.dumps({'status':'read_only','results':result},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print(json.dumps({'report':str(out.relative_to(ROOT)),'results':result},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
