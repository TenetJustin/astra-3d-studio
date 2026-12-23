"""python3 probe_m5.py - fresh Blender process, no project needed, local-only.
Only uses a factory scene. The output directory is next to this script.
"""
import hashlib, sys, os, shutil, statistics, subprocess, tempfile, time, json
from pathlib import Path
from datetime import datetime

def start():
    app=shutil.which('blender') or '/Applications/Blender.app/Contents/MacOS/Blender'
    if not Path(app).is_file():
        sys.exit("Blender not found. Run with blender -b --factory-startup --disable-autoexec -P probe_m5.py")
    sys.exit(subprocess.call([app,'-b','--factory-startup','--disable-autoexec','--python-exit-code','1','-P',str(Path(__file__).resolve())]))

if 'bpy' not in sys.modules:
    start()
import bpy
if not bpy.app.background or '--factory-startup' not in sys.argv or bpy.data.filepath:
    raise RuntimeError("Use a factory background process only")
out=Path(tempfile.mkdtemp(prefix='M5-test-',dir=str(Path(__file__).resolve().parent)))
report={'blender':bpy.app.version_string,'started':datetime.now().isoformat(timespec='seconds'),
        'probe_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'timing':'wall seconds per render including PNG, first separate from next 3',
        'denoise':False,'adaptive_sampling':False,'persistent_data':False,
        'device_note':'Requested backends, not telemetry. Inspect Blender console for fallback.',
        'runs':[]}
def save():
    tmp=out/'report.tmp'
    tmp.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    tmp.replace(out/'report.json')
    print('RESULT:',out/'report.json',flush=True)

def setup():
    s=bpy.context.scene
    s.render.engine='CYCLES'
    prefs=bpy.context.preferences.addons['cycles'].preferences
    prefs.refresh_devices()
    report['cycles']=[(d.type,d.name) for d in prefs.devices]
    bpy.ops.mesh.primitive_plane_add(size=200,location=(0,0,-1))
    cube=bpy.data.objects['Cube']
    bevel=cube.modifiers.new('Roundover','BEVEL')
    bevel.width=.15
    bevel.segments=5
    mat=bpy.data.materials.new('Coating')
    mat.use_nodes=True
    node=mat.node_tree.nodes.get('Principled BSDF')
    node.inputs['Base Color'].default_value=(.03,.24,.28,1)
    node.inputs['Metallic'].default_value=.5
    cube.data.materials.clear()
    cube.data.materials.append(mat)
    light=bpy.data.objects['Light']
    light.data.type='AREA'
    light.data.size=4
    s.render.resolution_x=640
    s.render.resolution_y=360
    s.render.resolution_percentage=100
    s.render.image_settings.file_format='PNG'
    s.cycles.samples=8
    s.cycles.use_adaptive_sampling=False
    s.cycles.use_denoising=False
    s.cycles.device='CPU'
    s.render.threads_mode='FIXED'
    s.render.threads=min(4,os.cpu_count() or 1)
    report['settings']=dict(width=640,height=360,samples=8,denoise=False,threads=s.render.threads)

    s.render.use_persistent_data=False
    return s,prefs

def trial(label,w,h,samples,auto_threads):
    s.render.threads_mode='AUTO' if auto_threads else 'FIXED'
    s.render.resolution_x=w
    s.render.resolution_y=h
    s.cycles.samples=samples
    row=dict(label=label,size=[w,h],samples=samples,threads=s.render.threads_mode,
             device=s.cycles.device,seconds=[])
    if s.cycles.device=='GPU':
        row['enabled']=[(d.type,d.name) for d in prefs.devices if d.use]
    report['runs'].append(row)
    save()
    for i in range(4):
        path=out/(label+'_'+str(i)+'.png')
        s.render.filepath=str(path)
        start_time=time.perf_counter()
        result=bpy.ops.render.render(write_still=True)
        elapsed=time.perf_counter()-start_time
        if 'FINISHED' not in result or not path.is_file() or path.stat().st_size<100:
            raise RuntimeError('Render failed')
        row['seconds'].append(round(elapsed,4))
        if i==0: row['first_s']=row['seconds'][0]
        if i==3: row['warm_median_s']=statistics.median(row['seconds'][1:])
        save()
        if i>0 and elapsed>45:
            row['stopped']='Repeated render exceeded 45 s. Skipped remaining trials for this backend.'
            save()
            return False
    return True

s,prefs=setup()
report['fixed_cpu_threads']=s.render.threads
report.pop('settings',None)
save()
for target in ['CPU','METAL']:
    try:
        if target=='METAL':
            if not any(d.type=='METAL' for d in prefs.devices):
                report['metal_status']='No Metal device detected'
                continue
            prefs.compute_device_type='METAL'
            prefs.refresh_devices()
            for d in prefs.devices:
                d.use=(d.type=='METAL')
            if not any(d.type=='METAL' and d.use for d in prefs.devices):
                raise RuntimeError('No enabled Metal GPU')
            s.cycles.device='GPU'
        if trial(target+'_small',640,360,8,False):
            trial(target+'_medium',960,540,32,True)
    except Exception as exc:
        report[target+'_error']=str(exc)[:300]
    finally:
        save()
report['finished']=True
save()
