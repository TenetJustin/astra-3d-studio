"""Review receipts bind every required decision to a frozen brief and stage inputs."""
import subprocess

from requirements import key, need, words, load

DECISIONS=('pass','return','unverified')


def people(b,stage):
    return [b['approver']] if stage=='approval' else b['reviewers']


def request(b, current, stage, reviewer):
    need(reviewer in people(b,stage),'Not a designated reviewer')
    return dict(schema='astra-review/4',project=b['id'],stage=stage,reviewer=reviewer,
                binding=key(dict(contract=b,history=current)),
                decisions={name:dict(result='unverified',area='',observation='',fix='')
                           for name in b['requirements']},limitations='')


def check(row, expected):
    need(set(row)==set(expected) and all(row[k]==v for k,v in expected.items()
         if k not in ('decisions','limitations')), 'Wrong reviewer or stale review request')
    need(words(row['limitations']) and isinstance(row['decisions'],dict) and
         set(row['decisions'])==set(expected['decisions']), 'Missing decision or limitations')
    issues=[]
    for req,item in row['decisions'].items():
        need(isinstance(item,dict) and set(item)==set(expected['decisions'][req]) and
             item['result'] in DECISIONS and words(item['observation']) and words(item['area'])
             and isinstance(item['fix'],str),'Missing observed area or verdict for '+req)
        if item['result']!='pass':
            need(words(item['fix']),'Return requires specific retest or fix')
            issues.append(dict(id=req,**item))
    return issues


def verify(path, signature, identities, reviewer):
    # The allowed_signers file must be supplied by the trusted publisher, outside the job.
    result=subprocess.run(['ssh-keygen','-Y','verify','-f',str(identities.resolve()),'-I',reviewer,
                           '-n','astra-v4','-s',str(signature.resolve())],input=path.read_bytes(),
                          capture_output=True)
    need(result.returncode==0,'Independent signature missing or invalid: '+reviewer)


def trusted(identities, b):
    """Require a distinct, explicitly named SSH key per reviewer. No wildcards or CA options."""
    keys={}
    for line in identities.read_text(encoding='utf8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        row=line.split()
        need(len(row)>=3 and row[1]=='ssh-ed25519' and row[0] not in keys, 'One explicit Ed25519 key per person')
        keys[row[0]]=row[2]
    names=[*b['reviewers'],b['maker']]+([b['approver']] if 'approver' in b else [])
    need(all(name in keys for name in names) and len(set(keys.values()))==len(keys),
         'Require unique maker, reviewer and approver identities')


def read_reviews(root,b,prior,stage,signers=None):
    from evidence import local
    paths=[]
    issues=[]
    for name in people(b,stage):
        rel=f'reviews/{stage}-{name}.json'
        path=local(root,rel)
        row=load(path)
        expected=request(b,prior,stage,name)
        for problem in check(row,expected):
            issues.append(dict(reviewer=name,**problem))
        paths.append(rel)
        if signers:
            verify(path,local(root,rel+'.sig'),signers,name)
    return paths,issues
