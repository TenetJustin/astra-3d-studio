"""Validate the actual input bytes. All artifact paths are relative to the job."""
import hashlib
import json
import math
from pathlib import Path
import subprocess
from fractions import Fraction

from requirements import filename, load, need, words, positive


def local(root, name):
    here=root
    for part in Path(filename(name)).parts:
        here=here/part
        need(not here.is_symlink(), 'Symlink is not evidence: '+name)
    need(here.is_file() and here.stat().st_size>0, 'Missing or empty: '+name)
    return here


def digest(p):
    sha=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):
            sha.update(block)
    return sha.hexdigest()


def inventory(root, paths):
    return {name:digest(local(root,name)) for name in paths}


def image(path, size=None):
    from PIL import Image, ImageOps
    with Image.open(path,formats=['PNG','JPEG','WEBP','TIFF']) as src:
        need(not getattr(src,'is_animated',False), 'Use a still for '+path.name)
        src.load()
        im=ImageOps.exif_transpose(src)
        need(not size or list(im.size)==size, f'Wrong dimensions: {path.name}, expected {size}')
        rgba=im.convert('RGBA')
        need(rgba.getbbox() and any(a!=b for a,b in rgba.getextrema()), 'Blank image '+path.name)
        # Ignore EXIF, filenames, and compression when checking accidental proof reuse.
        h=hashlib.sha256()
        for y in range(0,im.height,128):
            h.update(rgba.crop((0,y,im.width,min(im.height,y+128))).tobytes())
        return dict(pixels=h.hexdigest(),size=list(im.size))


def movie(path, size, m):
    args=['-v','error','-protocol_whitelist','file','-f','mov']
    data=json.loads(subprocess.check_output(['ffprobe',*args,'-count_frames','-show_streams',
                                             '-of','json',str(path)],text=True))
    video=[s for s in data['streams'] if s['codec_type']=='video']
    audio=[s for s in data['streams'] if s['codec_type']=='audio']
    need(len(video)==1 and len(audio)==int(m['audio']), 'Wrong stream count')
    v=video[0]
    need([v['width'],v['height']]==size and int(v['nb_read_frames'])==m['frames']
         and abs(float(Fraction(v['avg_frame_rate']))-m['fps'])<.001,'Video format or length mismatch')
    need(all(abs(float(s['duration'])-m['frames']/m['fps'])<=max(1/m['fps'],.05)
             and abs(float(s.get('start_time',0)))<=max(1/m['fps'],.05) for s in video+audio),
         'Check A/V start and duration')
    subprocess.run(['ffmpeg','-nostdin','-xerror',*args,'-i',str(path),'-map','0:v','-map','0:a?',
                    '-f','null','-'],check=True)
    return dict(frames=m['frames'],duration=float(v['duration']),audio=bool(audio))


def motion(path, m, source):
    d=load(path)
    need(d['sourceSha256']==source and d['fps']==m['fps'], 'Wrong motion source/fps')
    points=d['tracks']
    need(isinstance(points,dict) and points, 'No tracked anchors')
    peaks={}
    for name,track in points.items():
        need(words(name) and isinstance(track,list) and len(track)==m['frames'], 'Missing motion samples')
        for i,p in enumerate(track):
            need(isinstance(p,list) and len(p)==4 and type(p[0]) is int and p[0]==i and
                 all(type(x) in (int,float) and math.isfinite(x) for x in p), 'Invalid [index,x,y,z] sample')
        peak=max((math.dist(a[1:],b[1:]),b[0]) for a,b in zip(track,track[1:]))
        need(peak[0]<=m['maxJump'],f'{name} frame {peak[1]} jump {peak[0]} > {m["maxJump"]}')
        peaks[name]=list(peak)
    return dict(peaks=peaks)


def audit(path, f, inventory):
    data=load(path)
    expected={p:inventory[p] for p in [f['source'],*f['dependencies']]}
    need(data['inputs']==expected,'Source or asset changed since audit')
    need(data['errors']==[] and words(data['tool']),'Technical audit failed')
    for key in ('geometry','materials','camera'):
        need(isinstance(data[key],dict) and data[key] and
             all(words(k) and positive(v) for k,v in data[key].items()),'No measured '+key)
    need(isinstance(data['warnings'],list) and all(words(w) for w in data['warnings']), 'Invalid warnings')
    return dict(tool=data['tool'],warnings=data['warnings'])


def examine(stage, root, brief, records, files):
    f=brief['files']
    if stage=='asset':
        return audit(root/f['audit'],f,files)
    if stage=='motion':
        return motion(root/f['trace'],brief['motion'],records['asset']['files'][f['source']])
    if stage=='output' and 'motion' in brief:
        return movie(root/f['final'],brief['size'],brief['motion'])
    sizes={'reference':None,'layout':None,'material':None,'lighting':brief['size'],'output':brief['size']}
    if stage in sizes:
        pics={}
        seen=set()
        for prev in records.values():
            seen.update(x['pixels'] for x in prev.get('data',{}).get('images',{}).values())
        for name in files:
            if stage=='output' and name!=f['final']:
                continue
            p=image(root/name,sizes[stage])
            # A still may reuse a full-quality pilot, never a reference, layout or holdout.
            same_pilot=(stage=='output' and
                        p['pixels']==records['lighting']['data']['images'][f['trial']]['pixels'])
            need(p['pixels'] not in seen or same_pilot,'Repeated proof pixels: '+name)
            pics[name]=p
            seen.add(p['pixels'])
        return dict(images=pics)
    return {}
