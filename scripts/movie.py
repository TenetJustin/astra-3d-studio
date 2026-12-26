"""Encode six-digit PNG frames to H.264. Python 3.9+, FFmpeg and ffprobe."""
from pathlib import Path
from fractions import Fraction
import argparse,json,subprocess,struct,tempfile,os
ap=argparse.ArgumentParser()
ap.add_argument("folder",type=Path)
ap.add_argument("output",type=Path)
ap.add_argument("--start",type=int,default=1)
ap.add_argument("--step",type=int,default=1,help="Stride through input frames. Set --fps to the output rate.")
ap.add_argument("--count",type=int,required=True)
ap.add_argument("--fps",type=Fraction,default=Fraction(24))
ap.add_argument("--audio",type=Path)
ap.add_argument("--srgb",action="store_true",help="Input is full-range RGB sRGB. Encode limited-range BT.709 matrix, retain sRGB transfer.")
args=ap.parse_args()
if args.fps<=0 or args.step<1 or args.count<1 or args.start<0 or args.output.suffix.lower()!='.mp4' or args.output.exists():
    ap.error("Expected positive fps, step and frame count, nonnegative start and unused MP4 path")
first=None
numbers=range(args.start,args.start+args.step*args.count,args.step)
for k in numbers:
    p=args.folder/f'frame-{k:06d}.png'
    if not p.is_file(): raise SystemExit('Missing frame: '+p.name)
    with p.open('rb') as f: h=f.read(24)
    if len(h)<24 or not h.startswith(b'\x89PNG\r\n\x1a\n'): raise SystemExit('Invalid PNG: '+p.name)
    size=struct.unpack('>II',h[16:24])
    if not first: first=size
    if size!=first or any(x%2 for x in size): raise SystemExit('Need equal even sizes: '+p.name)
with tempfile.TemporaryDirectory(dir=args.output.parent) as d:
    temp=Path(d)/'movie.mp4'
    folder=args.folder
    if args.step!=1:
        # A view of the exact requested frames, without copying a large sequence.
        folder=Path(d)
        for i,k in enumerate(numbers,start=args.start):
            source=(args.folder/f'frame-{k:06d}.png').resolve()
            try:
                os.link(source,folder/f'frame-{i:06d}.png')
            except OSError:
                (folder/f'frame-{i:06d}.png').symlink_to(source)
    cmd=['ffmpeg','-nostdin','-v','error','-xerror','-framerate',str(args.fps),'-start_number',str(args.start),'-i',str(folder/'frame-%06d.png')]
    if args.audio:
        cmd+=['-i',str(args.audio),'-map','0:v:0','-map','1:a:0','-af','apad','-c:a','aac','-b:a','192k']
    if args.srgb:
        tags=dict(color_range='tv',color_space='bt709',color_primaries='bt709',color_transfer='iec61966-2-1')
        cmd+=['-vf','scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p,'
              'setparams=range=limited:color_primaries=bt709:color_trc=iec61966-2-1:colorspace=bt709']
    cmd+=['-t',str(float(args.count/args.fps)),'-c:v','libx264','-pix_fmt','yuv420p','-crf','17','-movflags','+faststart',str(temp)]
    subprocess.run(cmd,check=True)
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(temp)]))
    streams=probe['streams']
    v=next(x for x in streams if x['codec_type']=='video')
    if args.srgb and any(v.get(k)!=value for k,value in tags.items()):
        raise SystemExit("Output color metadata mismatch")
    if (int(v['nb_read_frames'])!=args.count or Fraction(v['avg_frame_rate'])!=args.fps
        or (v['width'],v['height'])!=first or abs(float(v['duration'])-float(args.count/args.fps))>0.001):
        raise SystemExit('Video timeline or dimensions mismatch')
    if args.audio and not any(x['codec_type']=='audio' for x in streams): raise SystemExit('Missing audio')
    subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(temp),'-f','null','-'],check=True)
    os.link(temp,args.output)
    print(json.dumps({k:v[k] for k in ('width','height','avg_frame_rate','nb_read_frames','duration')}))
