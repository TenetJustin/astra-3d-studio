"""Compare timing reports with the same workload. Seconds include file writes."""
import argparse,json,statistics,math
from pathlib import Path
ap=argparse.ArgumentParser()
ap.add_argument("reports",nargs="+",type=Path)
ap.add_argument("--frames",type=int,default=4,help="Same-process repeated workload")
a=ap.parse_args()
if a.frames<1: ap.error('Expected positive frame count')
groups={}
for i,path in enumerate(a.reports):
    doc=json.loads(path.read_text())
    for trial in doc['runs']:
        ts=trial['seconds']
        if len(ts)<4 or not all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in ts):
            print('Skipped incomplete run',trial['label'])
            continue
        workload=doc.get('probe_sha256') or f'unverified-report-{i+1}'
        key=(doc['blender'],workload,tuple(trial['size']),trial['samples'],trial['threads'],
             doc.get('fixed_cpu_threads') if trial['threads']=='FIXED' else None,
             doc.get('denoise'),doc.get('adaptive_sampling'),doc.get('persistent_data'))
        m=statistics.median(ts[1:])
        groups.setdefault(key,[]).append(dict(report=i+1,blender=doc['blender'],trial=trial['label'],first_s=ts[0],
            warm_s=m,actual_four_s=round(sum(ts[:4]),4),estimate_s=round(ts[0]+(a.frames-1)*m,4)))
if not groups: raise SystemExit('No valid measurements')
for key,rows in groups.items():
    print(json.dumps(dict(settings=key,frames=a.frames,by_estimate=sorted(rows,key=lambda x:x['estimate_s'])),ensure_ascii=False))
