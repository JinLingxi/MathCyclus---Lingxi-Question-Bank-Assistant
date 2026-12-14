"""Verify duplicate snapshot bytes across retained archive ZIPs and loose backups."""
from collections import defaultdict
from datetime import datetime
import hashlib,json,sqlite3,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
INVENTORY=ROOT/'reports/remaining_cold_archive_inventory_20261116_000528.json'
BACKUPS=ROOT/'data/backups'
def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for x in iter(lambda:f.read(1024*1024),b''):h.update(x)
 return h.hexdigest()
def members(meta):
 if 'members' in meta:
  base=meta['base'];return sorted((m['path'][len(base):],m['sha256'],m['bytes'],m['entry']) for m in meta['members'])
 return [('',meta['sha256'],meta['bytes'],'snapshot.sqlite3')]
def main():
 inventory=json.loads(INVENTORY.read_text(encoding='utf8')); groups=defaultdict(list); sizes=defaultdict(list)
 for p in BACKUPS.glob('*.sqlite3'):
  if p.is_symlink() or p.is_junction():continue
  if any(Path(str(p)+s).exists() and Path(str(p)+s).stat().st_size for s in ('-wal','-journal')):continue
  sizes[p.stat().st_size].append(p)
 matching_sizes=set()
 for e in inventory['entries']:
  p=(ROOT/e['archive']).resolve();assert p.is_relative_to((BACKUPS/'cold_archives').resolve()) and p.is_file()
  with zipfile.ZipFile(p) as z:
   meta=json.loads(z.read('_manifest.json'));ms=members(meta);sig=tuple((suffix,sha,size) for suffix,sha,size,_ in ms)
   groups[sig].append({'kind':'zip','path':e['archive'],'original_path':e['original_path'],'bytes':e['archive_bytes']})
   if len(sig)==1 and sig[0][0]=='' and sig[0][2] in sizes:matching_sizes.add(sig[0][2])
 for size in matching_sizes:
  for p in sizes[size]:
   sig=(('',digest(p),size),)
   if sig in groups:groups[sig].append({'kind':'loose_backup','path':p.relative_to(ROOT).as_posix(),'bytes':size})
 duplicate_groups=[(sig,items) for sig,items in groups.items() if len(items)>1]
 out=[];candidate_count=candidate_bytes=0
 for index,(sig,items) in enumerate(duplicate_groups,1):
  # Prefer an existing non-archived checkpoint when one matches exactly.
  survivor=next((x for x in items if x['kind']=='loose_backup'),items[0])
  verified=[]
  for item in items:
   p=ROOT/item['path']
   if item['kind']=='zip':
    with zipfile.ZipFile(p) as z:
     meta=json.loads(z.read('_manifest.json'));actual=[]
     for suffix,expected,size,name in members(meta):
      h=hashlib.sha256();length=0
      with z.open(name) as f:
       for block in iter(lambda:f.read(1024*1024),b''):h.update(block);length+=len(block)
      assert h.hexdigest()==expected and length==size
      actual.append((suffix,expected,size))
     assert tuple(actual)==sig
     verified.append({**item,'archive_sha256':digest(p),'content_verified':True})
   else:
    assert not any(Path(str(p)+s).exists() and Path(str(p)+s).stat().st_size for s in ('-wal','-journal'))
    assert digest(p)==sig[0][1]
    with sqlite3.connect(p.resolve().as_uri()+'?mode=ro&immutable=1',uri=True) as db:assert db.execute('pragma quick_check').fetchone()[0]=='ok'
    verified.append({**item,'content_verified':True,'sqlite_quick_check':'ok'})
  candidates=[x for x in verified if x['kind']=='zip' and x['path']!=survivor['path']]
  candidate_count+=len(candidates);candidate_bytes+=sum(x['bytes'] for x in candidates)
  out.append({'signature':[{'suffix':a,'sha256':b,'bytes':c} for a,b,c in sig],
              'keep':survivor,'candidates':candidates,'all_verified_copies':verified})
  print(json.dumps({'verified_groups':index,'total':len(duplicate_groups),'candidates':candidate_count}),flush=True)
 report={'status':'read_only_verified','groups':out,'candidate_count':candidate_count,'candidate_bytes':candidate_bytes,
         'caveat':'快照字节相同，但原路径和恢复清单可能不同；删除任一ZIP后必须保留恢复映射。未删除文件。'}
 path=ROOT/'reports'/('exact_duplicate_archive_audit_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
 path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print(json.dumps({'report':str(path.relative_to(ROOT)),'groups':len(out),'candidates':candidate_count,'mib':round(candidate_bytes/2**20,2)},ensure_ascii=False),flush=True)
if __name__=='__main__':main()
