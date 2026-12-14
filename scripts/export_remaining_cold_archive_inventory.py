"""Write an Excel-friendly list of remaining archive manifests; no deletion."""
import csv,json,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
source=ROOT/'reports/remaining_cold_archive_inventory_20261116_000528.json'
data=json.loads(source.read_text(encoding='utf8'))
target=ROOT/'reports/remaining_cold_archive_inventory_20261116.csv'
with target.open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f);w.writerow(['归档组','粗略分类','原始文件路径','归档文件路径','压缩大小（MiB）','包含文件数'])
 for x in data['entries']:
  w.writerow([Path(x['archive']).parent.name,x['category'],x['original_path'],x['archive'],round(x['archive_bytes']/2**20,3),x['members']])
 for x in data['standalone_archives']:
  w.writerow(['独立压缩包','历史资料或脚本归档','见压缩包内部清单','data/backups/cold_archives/'+x['name'],round(x['bytes']/2**20,3),x['zip_entries']])
print(str(target),'rows',len(data['entries'])+len(data['standalone_archives']))
for filename,manifest,outname in [
 ('historical_backups_20261103.zip','_archive_manifest.json','historical_backup_archive_contents_20261116.csv'),
 ('maintenance_sources_20261103.zip','script_manifest.json','maintenance_source_archive_contents_20261116.csv')]:
 with zipfile.ZipFile(ROOT/'data/backups/cold_archives'/filename) as z:
  meta=json.loads(z.read(manifest))
 out=ROOT/'reports'/outname
 with out.open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(['归档内原始相对路径','字节数','SHA-256'])
  for item in meta['entries']:w.writerow([item['path'],item['bytes'],item['sha256']])
 print(str(out),'rows',len(meta['entries']))
