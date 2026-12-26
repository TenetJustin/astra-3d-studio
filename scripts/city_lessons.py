#!/usr/bin/env python3
"""Record verified city pack statistics and separate human notes in an external local library."""
import argparse
from datetime import datetime, timezone
import hashlib
import heapq
import json
import os
from pathlib import Path
import sys
import tempfile

from check_site import require
from city import sha, verify

SKILL = Path(__file__).resolve().parents[1]
SCHEMA = 'astra-city-lesson/1'


def snapshot(args):
    require(args.result == 'unverified' or args.retest.strip(), 'Describe the retest for pass or fail')
    pack = args.pack.resolve()
    require(args.library != pack and pack not in args.library.parents, 'Keep lessons outside the pack')
    manifest = sha(pack/'checks.json')
    city, flight = verify(pack)
    require(manifest == sha(pack/'checks.json'), 'Pack changed during verification')
    summary = flight['summary']
    issues = summary['collisions']
    tags, pending = set(args.tag), list(args.pending)
    if issues:
        tags.add('collision')
        pending.append('复查相机碰撞，按原路径核对净空。')
    if summary['reduced']:
        tags.add('lod')
        pending.append('逐帧复查预算降级处的轮廓和立面。')
    if 'terrain' in city:
        tags.add('terrain')
    if any(city['heightMethods'].get(k) for k in ('unknown', 'estimate', 'floors', 'scene')):
        tags.add('height')
        pending.append('用实测或有出处的记录核对推定高度。')
    if args.result == 'unverified':
        pending.append('尚无人工复验结论。')
    elif args.result == 'fail':
        pending.append('人工复验未通过，保留失败原因并另存修订版。')
    sources = [{k: row[k] for k in ('id','ref','license','sha256') if k in row} for row in city['sources']]
    return dict(schema=SCHEMA, recorded=datetime.now(timezone.utc).isoformat(), title=city['title'],
                tags=sorted(tags), checksSha256=manifest, siteSha256=city['sourceSha256'],
                tiles=len(city['tiles']), evidence=city['evidence'], heightMethods=city['heightMethods'],
                sources=sources, budget={k: flight[k] for k in ('memoryMiB','triangles','lead','hz')},
                plan={**summary, 'collisions':len(issues), 'firstCollisions':issues[:10]},
                authorNotes=dict(issue=args.issue, fix=args.fix, retest=args.retest,
                                 result=args.result, preference=args.preference), pending=pending)


def record(args):
    row = snapshot(args)
    raw = json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    name = 'lesson-' + hashlib.sha256(raw).hexdigest() + '.json'
    args.library.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=args.library) as tmp:
        path = Path(tmp)/'record'
        with path.open('xb') as f:
            f.write(raw)
        path.chmod(0o600)
        os.link(path, args.library/name)
    return {'file':name, 'lesson':row}


def phrases(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from phrases(item)


def matches(args):
    require(args.library.is_dir() and 1 <= args.limit <= 100, 'Check library and result limit (1..100)')
    tags = {t.casefold() for t in args.tag}
    query = args.query.casefold()
    for path in args.library.glob('lesson-*.json'):
        require(not path.is_symlink() and path.is_file(), 'Not a regular lesson file')
        raw = path.read_bytes()
        require(path.name == 'lesson-'+hashlib.sha256(raw).hexdigest()+'.json', f'Changed {path.name}')
        row = json.loads(raw)
        require(row['schema'] == SCHEMA, 'Unsupported lesson format')
        if tags <= {t.casefold() for t in row['tags']} and any(query in s.casefold() for s in phrases(row)):
            yield {'file':path.name, 'lesson':row}


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cmd = p.add_subparsers(dest='command', required=True)
    add = cmd.add_parser('record')
    add.add_argument('pack', type=Path)
    for field in ('issue', 'fix', 'retest', 'preference'):
        add.add_argument('--'+field, default='')
    add.add_argument('--pending', action='append', default=[])
    add.add_argument('--result', choices=['unverified','pass','fail'], default='unverified')
    search = cmd.add_parser('search')
    search.add_argument('--query', default='')
    search.add_argument('--limit', type=int, default=10)
    for task in (add, search):
        task.add_argument('--tag', action='append', default=[])
        task.add_argument('--library', type=Path, required=True)
    args = p.parse_args()
    args.library = args.library.expanduser().resolve()
    require(args.library != SKILL and SKILL not in args.library.parents, 'Keep lessons outside the skill')
    require(all(t.strip() for t in args.tag), 'Use non-empty tags')
    if args.command == 'record':
        return record(args)
    return heapq.nlargest(args.limit, matches(args), key=lambda r:r['lesson']['recorded'])


if __name__ == '__main__':
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, AttributeError, RecursionError) as exc:
        sys.exit(f'City lessons error: {exc}')
