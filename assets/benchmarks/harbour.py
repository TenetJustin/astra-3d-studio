"""Matched renders of the original Astra 3.2 Harbour frame and its 4.0 treatment.

Use Blender --background --factory-startup --disable-autoexec, or Python with bpy.
Inputs are local. See references/district-finish.md for licence and preparation.
"""
import argparse
import hashlib
import json
import platform
from pathlib import Path
import resource
import shutil
import sys
import time

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'scripts'))
from district_finish import backdrop, context, finish, ferries, lobby

BASE = '844ceaaacf2f46320b5f29bf5efb4b87bc3fb4258628e63edc669c4f5b0ba17d'
MAP = '8187cb8293402bfb59c783eb5f5a54878cd9761bf561123ffd4531ccf9d5e4b3'
TILES = [(x,y) for x in (1673,1674) for y in (893,894)]
CURTAIN = dict(w1415166820=1,w25590249=0,w25608721=1,w1047822852=2,
               w200726114=1,w1443753442=1,w387482610=1,w1001704136=1,w1001704137=1,w984424587=1,w185036075=1)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as source:
        for data in iter(lambda:source.read(1024*1024),b''):
            h.update(data)
    return h.hexdigest()


def settings(s):
    return dict(blender=bpy.app.version_string, device=s.cycles.device,
                engine=s.render.engine, lens=s.camera.data.lens,
                matrix=[list(row) for row in s.camera.matrix_world],
                resolution=[s.render.resolution_x,s.render.resolution_y],
                transform=s.view_settings.view_transform, look=s.view_settings.look,
                exposure=s.view_settings.exposure, seed=s.cycles.seed, samples=s.cycles.samples,
                adaptive=s.cycles.use_adaptive_sampling, denoiser=s.cycles.denoiser,
                frame=s.frame_current, threads=s.render.threads)


def run(args):
    if bpy.data.filepath or not bpy.app.background:
        raise ValueError('Use a fresh background process')
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    metrics = out/'metrics.json'
    info = json.loads(metrics.read_text()) if metrics.is_file() else dict(schema='astra-harbour/1',views={})
    phase = args.phase
    project = out/('before.blend' if phase=='before' else 'after.blend')
    frame = out/(phase+'.png')
    if frame.exists() or (phase!='holdout' and project.exists()) or phase in info['views']:
        raise FileExistsError('Use a new destination per experiment')
    if not 1 <= args.threads <= 1024:
        raise ValueError('Expected a positive thread count')
    if info.get('schema') != 'astra-harbour/1':
        raise ValueError('Wrong benchmark metrics')
    for previous in ('before','after','holdout'):
        if previous == phase:
            break
        evidence = info['views'].get(previous)
        if not evidence or digest(out/(previous+'.png'))!=evidence['image'] or digest(
                out/(previous+'.blend'))!=evidence['project']:
            raise ValueError('Missing or changed evidence from '+previous)
    source = args.base if phase!='holdout' else project
    if digest(args.base)!=BASE or digest(args.map)!=MAP:
        raise ValueError('Expected the unmodified 3.2 Harbour example inputs')
    if phase == 'holdout':
        for x,y in TILES:
            tile = args.tiles/f'{x}-{y}.png'
            if digest(tile)!=info['source']['relief/'+tile.name]:
                raise ValueError('Elevation source changed before holdout')
    else:
        info['source'] = {'before.blend':BASE,'scene.json':MAP}
    info['hostNote'] = ('Peak RSS is process-wide, including scene, acceleration structures and '
                        'render. No GPU allocation inference. Separate fresh processes per view.')
    start = time.monotonic()
    bpy.ops.wm.open_mainfile(filepath=str(source),load_ui=False,use_scripts=False)
    s = bpy.context.scene
    s.render.resolution_x,s.render.resolution_y=1024,576
    s.render.resolution_percentage=100
    s.cycles.samples=12
    s.cycles.device='CPU'
    s.cycles.use_denoising=True
    s.cycles.denoiser='OPENIMAGEDENOISE'
    s.render.threads_mode='FIXED'
    s.render.threads=args.threads
    if phase=='before':
        # Preserve the previously released editable project byte-for-byte.
        shutil.copyfile(source,project)
    elif phase=='after':
        group, report = finish(s, CURTAIN)
        report.update(context(s,group,json.loads(args.map.read_text()),(-830,1690,0),
                              garden_zones=[(-936,1351,-141,1610),(-1145,1710,-801,2099)]))
        report['vessels'] = ferries(group, [(-922,2215,.65,1.64),(-1065,1962,-.64,1.05),
                                             (-517,1213,.54,1.49),(-305,1308,2.3,.92)])
        hero = next(o for o in s.objects if o.get('astra_id')=='w25590249')
        report['flaredFaces'] = lobby(group,hero)
        report['reliefFaces'] = backdrop(group,args.tiles,TILES,114.168,22.288)
        for x,y in TILES:
            p = args.tiles/f'{x}-{y}.png'
            info['source']['relief/'+p.name] = digest(p)
        info['added'] = report
        info['inferred'] = ['tower lobby, facade details and finishes', 'weather and lighting',
                            'planting, promenade, vehicles, vessels', 'pier and kerb profiles']
        s.render.filepath = '//render/'
        bpy.ops.wm.save_as_mainfile(filepath=str(project),compress=True,copy=True)
    else:
        # Independent reserved camera. Do not retune the scene on this view.
        s.camera.location = Vector((-1380,1585,310))
        s.camera.rotation_euler = (Vector((-835,1690,225))-s.camera.location).to_track_quat('-Z','Y').to_euler()
    bpy.context.view_layer.update()
    cfg = settings(s)
    old = info['views'].get('before',{}).get('settings')
    if phase=='after' and cfg!=old:
        raise ValueError('A/B camera, sampling or colour mismatch')
    if phase=='holdout':
        if old['matrix']==cfg['matrix'] or dict(cfg, matrix=old['matrix'])!=old:
            raise ValueError('Change only the camera transform for the holdout')
    s.render.filepath = str(frame)
    t = time.monotonic()
    bpy.ops.render.render(write_still=True)
    end = time.monotonic()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    info['views'][phase] = dict(settings=cfg,host=platform.system()+' '+platform.machine(),
            project=digest(project),seconds=round(end-t,4),setupSeconds=round(t-start,4),
            peakRSSBytes=rss if sys.platform=='darwin' else rss*1024,image=digest(frame))
    metrics.write_text(json.dumps(info,indent=2)+'\n')
    print(phase, info['views'][phase],flush=True)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('phase',choices=('before','after','holdout'))
    p.add_argument('--base',required=True,type=Path)
    p.add_argument('--map',required=True,type=Path)
    p.add_argument('--tiles',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--threads',type=int,default=2)
    run(p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:]))
