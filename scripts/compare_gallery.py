"""Build a single-file, native-resolution, offline A/B proof reader."""
import argparse
import base64
import json
from pathlib import Path
from requirements import load, words, need
from evidence import image, local


def build(spec, out):
    records=load(spec)
    need(isinstance(records,list) and records,'Empty comparison list')
    for r in records:
        need(set(r)=={'title','control','finding','limit','a','b'} and
             all(words(t) for t in r.values()),'See assets/benchmarks/gallery.json')
        for side in ('a','b'):
            path=local(spec.parent,r[side])
            need(path.suffix.lower()=='.png','PNG only')
            size=image(path,r.get('size'))['size']
            r.update(size=size)
            r[side]=base64.b64encode(path.read_bytes()).decode('ascii')
        need(r['a']!=r['b'],'Identical sources')
    layout=(Path(__file__).resolve().parents[1]/'assets'/'workflow'/'gallery.html').read_text(encoding='utf8')
    with out.open('x',encoding='utf8') as stream:
        stream.write(layout.replace('/*PAIRS*/[]',json.dumps(records,ensure_ascii=False).replace('<','\\u003c')))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spec',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    build(args.spec,args.out)
