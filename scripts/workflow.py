"""Evidence-backed production journal for one shot, model, or interactive asset."""
import argparse
from contextlib import contextmanager
import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

import preflight
from requirements import need, words, validate, key, load
from dependencies import stages, invalidated
from quality_gate import people, request, read_reviews, trusted
from evidence import examine, local, inventory
from resource_plan import run, advise

STATE='.astra-v4.json'
REVIEWS={'pilot','review','approval'}
SCHEMA='astra-job/4'


def save(path, data, replace=False):
    raw=json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False).encode()+b'\n'
    if not replace:
        with path.open('xb') as out:
            out.write(raw)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(path)


def start(root, brief):
    b=validate(brief)
    root.mkdir(parents=True,exist_ok=True)
    contract=dict(id=uuid.uuid4().hex,brief=b)
    state=dict(schema=SCHEMA,contract=contract,pin=key(contract),records={},history=[])
    save(root/STATE,state)
    return state


@contextmanager
def lock(root):
    path=root/'.astra-v4.lock'
    need(not path.is_symlink(),'Unexpected lock link')
    with path.open('a+b') as f:
        if os.name=='nt':
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def read(root,pin=None):
    p=root/STATE
    need(not p.is_symlink(),'Unexpected journal link')
    s=load(p)
    need(s['schema']==SCHEMA and key(s['contract'])==s['pin'] and
         (pin is None or pin==s['pin']), 'Frozen contract mismatch. Start an explicit revision in a new directory.')
    b=validate(s['contract']['brief'])
    need(not set(s['records'])-set(stages(b)), 'Unknown stage')
    return s


def context(state,valid,stage):
    snapshot=dict(pin=state['pin'],records=valid)
    version=state.get('rounds',{}).get(stage)
    if version:
        snapshot['round']=version
    return snapshot


def pending(state):
    open_tasks={}
    for e in state['history']:
        k=e['stage']
        if k in REVIEWS:
            if e['status']=='CHECKED':
                open_tasks.pop(k,None)
            elif e.get('issues'):
                open_tasks[k]=e
    return open_tasks


def inspect(root,state,signers=None,deep=False):
    b=state['contract']['brief']
    graph=stages(b)
    valid={}
    rows={}
    last={}
    for item in state['history']:
        last[item['stage']]=item
    for stage,(parents,paths) in graph.items():
        missing=[p for p in parents if p not in valid]
        row=state['records'].get(stage)
        if missing:
            rows[stage]=dict(status='BLOCKED',reason=', '.join(missing))
            continue
        if not row:
            event=last.get(stage,{})
            if event.get('status')=='CHECKED':
                rows[stage]=dict(status='UNVERIFIED',reason='Recheck after upstream revision')
            else:
                rows[stage]=dict(status=event.get('status','NOT_STARTED'),reason=event.get('reason',''))
            continue
        try:
            need(words(row['note']) and row['parents']=={p:key(valid[p]) for p in parents},'Changed upstream')
            if stage in REVIEWS:
                paths,issues=read_reviews(root,b,context(state,valid,stage),stage,signers)
                need(not issues,'Unresolved review issues')
            need(inventory(root,paths)==row['files'],'Changed evidence')
            if stage=='device':
                need(words(row['data']['platform']), 'Missing device')
            elif stage not in REVIEWS and deep:
                data=examine(stage,root,b,valid,row['files'])
                if stage=='lighting':
                    data.update(budget_check(b,valid,row['meter']))
                need(data==row['data'],'Inspection result changed')
            valid[stage]=row
            rows[stage]=dict(status='CHECKED' if stage not in REVIEWS else
                             ('SIGNED' if signers else 'LOCAL_REVIEW'),reason=row['note'])
        except (ValueError,KeyError,OSError,IndexError,TypeError,subprocess.SubprocessError) as e:
            rows[stage]=dict(status='UNVERIFIED',reason=str(e))
    return valid,rows


def budget_check(b,valid,meter):
    device=valid['device']['data']
    need(meter['host']['system']==device['platform'] and
         meter['host']['arch']==device['arch'],'Re-probe on the pilot host')
    a=advise(b['budget'],device,meter,b.get('motion',{}).get('frames',1))
    need(not a['failures'],' | '.join(a['failures']))
    return dict(resource=a)


def summary(root,s):
    valid,rows=inspect(root,s)
    return dict(project=s['contract']['brief']['id'],pin=s['pin'],status='PREVIEW',
                next=[k for k,v in rows.items() if k not in valid and v['status']!='BLOCKED'],
                stages=rows,attempts=sum(e['status']=='IN_PROGRESS' for e in s['history']),
                tasks=[dict(stage=k,**issue) for k,e in pending(s).items() for issue in e['issues']])


def event(root,state,stage,status,reason,**details):
    stamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
    state['history'].append(dict(time=stamp,stage=stage,status=status,reason=reason,**details))
    save(root/STATE,state,True)


def reset(state,stage,reopen=False):
    for name in invalidated(state['contract']['brief'],stage):
        state['records'].pop(name,None)
        if name in REVIEWS and (name!=stage or reopen):
            state.setdefault('rounds',{})[name]=uuid.uuid4().hex


def prerequisites(root,state,stage):
    brief=state['contract']['brief']
    graph=stages(brief)
    need(stage in graph,'Stage outside scope')
    parents,paths=graph[stage]
    valid,rows=inspect(root,state)
    need(all(p in valid for p in parents), 'Resolve upstream stages first: '+
         ', '.join(p for p in parents if p not in valid))
    return brief,valid,parents,paths


def templates(root,state,stage,dest):
    need(stage in REVIEWS,'Choose pilot, review or approval')
    b,valid,_,_=prerequisites(root,state,stage)
    need(stage not in valid,'Reopen before commissioning a new review')
    dest.mkdir(parents=True,exist_ok=False)
    for reviewer in people(b,stage):
        save(dest/f'{stage}-{reviewer}.json',request(b,context(state,valid,stage),stage,reviewer))
    save(dest/'inspect.json',dict(brief=b,receipts=valid,
         instructions='Open all bound files. Mark each criterion pass, return or unverified. Keep review identity.'))


def rework(root,state,stage):
    tasks=pending(state)
    impacted=invalidated(state['contract']['brief'],stage)
    available=[e for name,e in tasks.items() if name in impacted]
    need(available and stage in stages(state['contract']['brief']) and stage not in REVIEWS,
         'Choose the first affected production stage following a returned review')
    reset(state,stage)
    event(root,state,stage,'NOT_STARTED',' | '.join(e['reason'] for e in available))


def advance(root,state,stage,note,argv=(),signers=None,pin=None):
    need(words(note),'Describe the actual intervention or observation')
    b,valid,parents,paths=prerequisites(root,state,stage)
    if stage=='output' and (signers or pin):
        need(pin==state['pin'] and signers and root not in signers.resolve().parents,
             'Use a pinned contract and external identity file')
        trusted(signers,b)
        need('pilot' in inspect(root,state,signers,deep=True)[0], 'Unsigned or stale pilot')
    need(stage not in valid,'Reopen explicitly to replace a checked result')
    need(stage not in REVIEWS or not argv, 'Review files must come from reviewers')
    need(stage!='lighting' or argv,'Run the representative pilot command for metering')
    need(stage!='device' or not argv,'Device probe runs automatically')
    reset(state,stage)
    event(root,state,stage,'IN_PROGRESS',note)
    meter=None
    try:
        if argv:
            # Never execute commands embedded in a received plan, file, or state.
            if stage=="lighting":
                for role in ('trial','holdout'):
                    target=root/b['files'][role]
                    need(not target.exists() and not target.is_symlink(),f'Archive previous {role} first')
            meter=run(argv,root)
            need(meter['returncode']==0,'Command failed, see foreground log')
        if stage in REVIEWS:
            paths,issues=read_reviews(root,b,context(state,valid,stage),stage)
            if issues:
                state.setdefault('rounds',{})[stage]=uuid.uuid4().hex
                reason=' | '.join(x['id']+' '+x['area']+' → '+x['fix'] for x in issues)
                event(root,state,stage,'FAILED' if any(x['result']=='return' for x in issues)
                      else 'UNVERIFIED',reason,issues=issues)
                return False
        files=inventory(root,paths)
        if stage=='device':
            data=preflight.check(preflight.blender_path(),root)
        else:
            data=examine(stage,root,b,valid,files)
        if stage=='lighting':
            data.update(budget_check(b,valid,meter))
        need(all(inventory(root,r['files'])==r['files'] for r in valid.values()),
             'Upstream file changed while running')
        need(inventory(root,paths)==files,'Evidence changed during check')
        record=dict(note=note,files=files,data=data,parents={p:key(valid[p]) for p in parents})
        if meter:
            record.update(meter=meter,program=Path(argv[0]).name)
        state['records'][stage]=record
        event(root,state,stage,'CHECKED',note,record=record)
        return True
    except Exception as e:
        reset(state,stage)
        event(root,state,stage,'FAILED',str(e),meter=meter)
        raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    cmd=p.add_subparsers(dest='cmd',required=True)
    for k in ('start','status','advance','run','request','reopen','rework'):
        a=cmd.add_parser(k)
        a.add_argument('root',type=Path)
        if k=='start':
            a.add_argument('--brief',type=Path,required=True)
        elif k=='status':
            a.add_argument('--html',type=Path)
        else:
            a.add_argument('stage')
            if k=='request':
                a.add_argument('--out',type=Path,required=True)
            elif k!='rework':
                a.add_argument('--note',required=True)
                if k in ('advance','run'):
                    a.add_argument('--signers',type=Path)
                    a.add_argument('--pin')
    args=sys.argv[1:]
    pos=args.index('--') if '--' in args else len(args)
    a=p.parse_args(args[:pos])
    argv=args[pos+1:]
    need(bool(argv)==(a.cmd=='run'),'Use run ROOT STAGE --note NOTE -- PROGRAM ...')
    root=a.root.resolve()
    ok=True
    if a.cmd=='start':
        s=start(root,load(a.brief))
    elif a.cmd=='status':
        # Read an atomic snapshot without waiting for a long foreground render.
        s=read(root)
        if a.html:
            from progress import write
            write(root,s,summary(root,s),a.html)
    else:
        with lock(root):
            s=read(root)
            if a.cmd=='request':
                templates(root,s,a.stage,a.out)
            elif a.cmd=='rework':
                rework(root,s,a.stage)
            elif a.cmd=='reopen':
                need(a.stage in stages(s['contract']['brief']) and words(a.note),'Specify stage and reason')
                reset(s,a.stage,reopen=True)
                event(root,s,a.stage,'NOT_STARTED',a.note)
            elif a.cmd in ('advance','run'):
                need(a.stage=='output' or not (a.signers or a.pin),'Use pin and signers at output')
                ok=advance(root,s,a.stage,a.note,argv,a.signers,a.pin)
    print(json.dumps(summary(root,s),ensure_ascii=False,indent=2))
    if not ok:
        raise SystemExit(2)


if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError,KeyError,TypeError,ImportError,subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
