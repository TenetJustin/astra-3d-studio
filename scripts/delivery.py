"""Publish only the exact bytes bound to an independently pinned and signed job."""
import argparse
import hashlib
import os
from pathlib import Path
import json
import shutil
import sys
import subprocess
import tempfile
import zipfile
from workflow import read, inspect, lock, REVIEWS
from quality_gate import trusted, people
from requirements import need, encode
from dependencies import stages
from evidence import local, digest


def publish(root,pin,signers,out):
    root=root.resolve()
    need(signers.is_file() and root not in signers.resolve().parents, 'External allowed_signers required')
    need(not out.exists() and not out.is_symlink(), 'New output only')
    need(out.suffix=='.zip','Use .zip')
    out.parent.mkdir(parents=True,exist_ok=True)
    with lock(root),tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        tmp=Path(tmp)
        trust=tmp/'trust'
        shutil.copyfile(signers,trust)
        state=read(root,pin)
        brief=state['contract']['brief']
        trusted(trust,brief)
        valid,rows=inspect(root,state,trust,deep=True)
        for stage in stages(brief):
            need(stage in valid,stage+' '+rows[stage]['reason'])
        f=brief['files']
        outputs=[f['final'],f['source'],*f['dependencies'],*f['extras']]
        hashes={name:value for r in valid.values() for name,value in r['files'].items()}
        need(all(name in hashes for name in outputs),'Unreviewed deliverable')
        report=dict(status='APPROVED',intent=brief['intent'],project=brief['id'],pin=pin,
                    trust=digest(trust),deliverables={name:hashes[name] for name in outputs},
                    references=[{k:v for k,v in r.items() if k!='file'} for r in brief['references']],
                    signatures={},requirements=brief['requirements'])
        # Exclude private project inputs, host information and reference images by default.
        archive=tmp/'delivery'
        with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,allowZip64=True) as z:
            for stage in stages(brief):
                if stage not in REVIEWS:
                    continue
                for person in people(brief,stage):
                    name=f'reviews/{stage}-{person}.json'
                    report['signatures'][name]=person
                    for item in (name,name+'.sig'):
                        z.write(local(root,item),item)
            for name in outputs:
                z.write(local(root,name),'work/'+name)
            z.writestr('release.json',encode(report))
        with zipfile.ZipFile(archive) as z:
            need(z.testzip() is None,'Corrupt archive')
            for name,expected in report['deliverables'].items():
                h=hashlib.sha256()
                with z.open('work/'+name) as fp:
                    for chunk in iter(lambda:fp.read(1024*1024),b''):
                        h.update(chunk)
                need(h.hexdigest()==expected,'Changed during export: '+name)
            for name in report['signatures']:
                need(hashlib.sha256(z.read(name)).hexdigest()==hashes[name] and
                     z.read(name+'.sig')==local(root,name+'.sig').read_bytes(),'Changed decision')
        end=read(root,pin)
        need(state==end and valid==inspect(root,end,trust)[0],'Changes during publication')
        os.link(archive,out)
        return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--pin',required=True)
    p.add_argument('--signers',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(publish(a.root,a.pin,a.signers,a.out),ensure_ascii=False))


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,KeyError,ImportError,TypeError,subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
