"""Explicit local opt-in. Never copy references, private files or free-form history into a library."""
import argparse
import json
from pathlib import Path

from requirements import load, key, words, need
from workflow import read, summary, save


def record(root,library,tags,lesson):
    s=read(root)
    b=s['contract']['brief']
    need(words(lesson) and tags and all(words(t) for t in tags),'Explain what was learned')
    data=dict(schema='astra-experience/4',domain=b['domain'],tags=sorted(set(tags)),lesson=lesson,
              project=s['pin'],intent=b['intent'],status='unverified',
              checks={k:v['status'] for k,v in summary(root,s)['stages'].items()})
    library.mkdir(parents=True,exist_ok=True,mode=0o700)
    save(library/('lesson4-'+key(data)+'.json'),data)
    return data


def find(library,tags):
    match=[]
    for path in library.glob('lesson4-*.json'):
        if path.is_symlink():
            continue
        data=load(path)
        need(path.stem=='lesson4-'+key(data),'Edited lesson: '+path.name)
        if set(tags).intersection(data['tags']):
            match.append(data)
    return match


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('library',type=Path)
    p.add_argument('--tag',required=True,action='append')
    p.add_argument('--record',type=Path)
    p.add_argument('--lesson')
    a=p.parse_args()
    print(json.dumps(record(a.record,a.library,a.tag,a.lesson) if a.record else find(a.library,a.tag),
                     ensure_ascii=False,indent=2))
