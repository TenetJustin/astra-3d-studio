"""Freeze one shot/asset contract. Never infer requirements from completed files."""
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re


def need(value, message):
    if not value:
        raise ValueError(message)


def words(value):
    return isinstance(value, str) and bool(value.strip())


def identifier(value):
    return words(value) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,80}', value)


def positive(x):
    return type(x) in (float, int) and math.isfinite(x) and x > 0


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs), 'Duplicate JSON key')
    return obj


def load(path):
    def invalid(n):
        raise ValueError('Non-finite JSON number ' + n)
    return json.loads(Path(path).read_text(encoding='utf-8-sig'),
                      object_pairs_hook=unique, parse_constant=invalid)


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode()


def key(data):
    return hashlib.sha256(encode(data)).hexdigest()


def filename(name):
    need(words(name) and not any(c in name for c in ('\\', ':', '\x00')), 'Use relative project files')
    p = PurePosixPath(name)
    need(p.parts and p.as_posix() == name and not p.is_absolute() and
         all(s not in ('.', '..') and not s.startswith('.') for s in p.parts),
         f'Unsafe project path {name}')
    return name


def validate(b):
    fields = {'id', 'maker', 'domain', 'intent', 'requirements', 'size', 'references', 'files',
              'reviewers', 'motion', 'budget', 'approver'}
    need(isinstance(b, dict) and not set(b)-fields, 'Check brief fields')
    need(identifier(b['id']) and identifier(b['maker']) and words(b['domain']), 'Missing id/maker/domain')
    need(b['intent'] in ('realistic', 'design'), 'Choose realistic or design explicitly')
    req = b['requirements']
    need(isinstance(req, dict) and req and all(identifier(k) and words(v) for k,v in req.items()),
         'Specify each observable requirement and its test under a unique ID')
    need(isinstance(b['size'],list) and len(b['size'])==2 and
         all(type(n) is int and 0 < n <= 65536 for n in b['size']), 'Target pixel size required')
    reviewers = b['reviewers']
    need(isinstance(reviewers,list) and reviewers and all(identifier(r) for r in reviewers),
         'List the designated independent reviewers')
    people = [b['maker']] + reviewers
    if 'approver' in b:
        need(identifier(b['approver']), 'Invalid approver')
        people.append(b['approver'])
    need(len(set(p.casefold() for p in people)) == len(people), 'Separate creator, reviewers and approver')
    refs = b['references']
    need(isinstance(refs,list) and len(refs)>0, 'List references before building')
    for r in refs:
        need(isinstance(r,dict) and set(r)=={'file','source','license','scope','kind'} and
             all(words(v) for v in r.values()) and r['kind'] in ('photo','drawing','study'),
             'Each reference needs file, source, license, scope and kind')
    need(b['intent'] != 'realistic' or any(r['kind']=='photo' for r in refs), 'Missing photo target')
    budget = b['budget']
    need(isinstance(budget,dict) and set(budget)=={'memoryGiB','reserveGiB','seconds','diskGiB'} and
         all(positive(v) for v in budget.values()) and budget['memoryGiB']>budget['reserveGiB'],
         'Specify memory, headroom, disk and available render time')
    roles = {'layout','source','audit','neutral','trial','holdout','final','dependencies','extras'}
    if 'motion' in b:
        roles.add('trace')
        m=b['motion']
        need(isinstance(m,dict) and set(m)=={'fps','frames','audio','maxJump'} and positive(m['fps'])
             and type(m['frames']) is int and m['frames']>=3 and type(m['audio']) is bool
             and positive(m['maxJump']), 'Motion requires fps, frames, audio and per-frame displacement limit')
    f=b['files']
    need(isinstance(f,dict) and set(f)==roles, 'Expected file roles '+', '.join(sorted(roles)))
    names = [filename(r['file']) for r in refs]
    for k,v in f.items():
        if k in ('dependencies','extras'):
            need(isinstance(v,list), k+' must be a list')
            names.extend(filename(x) for x in v)
        else:
            names.append(filename(v))
    need(len({n.casefold() for n in names})==len(names), 'Use distinct paths for each role')
    return b
