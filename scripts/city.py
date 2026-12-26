#!/usr/bin/env python3
"""Compile an Astra metre site into independently verifiable city tiles and a shot plan."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import tempfile

from check_site import audit, label, number, poly, require, unique_pairs
from city_plan import plan

LAYERS = ('buildings', 'trees', 'roads', 'water')
TILE_ID = re.compile(r'-?[0-9]+_-?[0-9]+')
COLOR = re.compile(r'#[0-9a-fA-F]{6}')


def read(path):
    return json.loads(path.read_text('utf-8-sig'), object_pairs_hook=unique_pairs)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, doc):
    with path.open('x', encoding='utf8') as out:
        json.dump(doc, out, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def bounds(points):
    xs, zs = zip(*points)
    return [min(xs), min(zs), max(xs), max(zs)]


def check_extra(site):
    refs = {s['id'] for s in site['sources']}
    for b in site['buildings']:
        uid = b['id']
        facade = b.get('facade', {})
        require(number(b.get('ground', 0)) and type(b.get('landmark', False)) is bool
                and type(b.get('floors', 1)) is int and 1 <= b.get('floors', 1) <= 500
                and COLOR.fullmatch(b.get('color', '#ffffff'))
                and b.get('roof', 'flat') in ('flat', 'gable'), f'{uid} bad height, floors, color or roof')
        require(number(facade.get('bay', 3.5)) and 1 <= facade.get('bay', 3.5) <= 30 and
                type(facade.get('balconies', False)) is bool, f'{uid} bad facade')
        for field, record in b.get('evidence', {}).items():
            require(label(record['method']) and isinstance(record['sourceIds'], list) and
                    all(s in refs for s in record['sourceIds']), f'{uid} bad evidence {field}')
        if b.get('sections'):
            require(abs(max(s['top'] for s in b['sections'])-b['height']) <= .001,
                    f'{uid} tallest section must match building height')
        for s in b.get('sections', []):
            poly(s, uid, False)
            require(number(s['top']) and number(s['bottom']) and
                    0 <= s['bottom'] < s['top'] <= b['height']+.001, f'{uid} bad section extent')
    if 'terrain' in site:
        g = site['terrain']
        require(all(number(g[k]) for k in ('x0', 'z0', 'step')) and g['step'] > 0
                and all(type(g[k]) is int and g[k] >= 2 for k in ('cols', 'rows'))
                and len(g['values']) == g['cols']*g['rows'] and all(map(number, g['values'])),
                'Bad terrain grid')


def apply_patches(site, paths):
    index = {b['id']: b for b in site['buildings']}
    patched = {}
    for path in paths:
        patch = read(path)
        uid, change = patch['id'], patch['set']
        require(set(patch) <= {'id', 'set', 'sources'} and uid in index and uid not in patched,
                f'Unknown or duplicate landmark {uid}')
        require(change and set(change) <= {'outer', 'holes', 'height', 'clearance', 'base', 'name',
                'ground', 'floors', 'sections', 'facade', 'color', 'roof', 'level', 'note',
                'sourceIds', 'evidence'}, 'Unsupported patch field')
        b = index[uid]
        changed = set(change) & {'outer', 'holes', 'height', 'ground', 'sections', 'floors', 'base', 'clearance'}
        if changed:
            require({'note', 'level', 'sourceIds', 'evidence'} <= set(change),
                    'Reassess evidence after changing geometry')
            fields = {('outline' if k in ('outer', 'holes', 'clearance', 'base') else k) for k in changed}
            require(fields <= set(change['evidence']), 'Provide evidence for every changed field')
        site['sources'].extend(patch.get('sources', []))
        if "evidence" in change:
            change["evidence"] = {**b.get("evidence", {}), **change["evidence"]}
        b.update(change, landmark=True)
        patched[uid] = sha(path)
    return patched


def corners(p):
    return len(p['outer'])+sum(len(h)+2 for h in p['holes'])


def building_cost(b, lod):
    level = min(4, lod+int(b.get('landmark', False)))
    parts = b.get('sections') if level else None
    count = 0
    for part in parts or [b]:
        count += 4*corners(part)+12
        if level < 2:
            continue
        height = part['top']-part['bottom'] if parts else b['height']-b.get('clearance', 0)
        floors = max(1, round(height/3.25)) if parts else b.get('floors', max(1, round(height/3.25)))
        bay = b.get('facade', {}).get('bay', 3.5)
        ring = part['outer']
        for a, c in zip(ring, ring[1:]+ring[:1]):
            length = math.dist(a, c)
            if length >= 2:
                count += floors*(2 if level == 2 else max(1, int(length/bay))*(6 if level == 3 else 32))
    return count + sum(4*corners(p) for p in b.get('base', []))


def split(site, size):
    tiles = {}
    for field in LAYERS:
        for item in site[field]:
            if field == 'trees':
                x, z = item['x'], item['z']
            else:
                l, u, r, v = bounds(item['outer'])
                x, z = (l+r)/2, (u+v)/2
            key = f'{math.floor(x/size)}_{math.floor(z/size)}'
            if key not in tiles:
                tiles[key] = dict(id=key, **{k: [] for k in LAYERS})
            # One owner for a whole feature. Cull using its actual extent rather than the grid cell.
            tiles[key][field].append(item)
    require(tiles, 'Empty scene')
    return tiles


def describe(tile, path, terrain):
    points, ys = [], [0]
    if terrain and (tile['water'] or tile['roads'] or tile['trees']):
        ys.extend(terrain)
    fixed = 0
    for b in tile['buildings']:
        points.extend(b['outer'])
        if b.get('facade', {}).get('balconies'):
            l, u, r, v = bounds(b['outer'])
            points.extend(([l-1, u-1], [r+1, v+1]))
        for p in b.get('sections', []):
            points.extend(p['outer'])
        y = b.get('ground', 0)
        ys.extend((y, y+b['height']+3))
    for p in tile['roads']+tile['water']:
        points.extend(p['outer'])
        fixed += corners(p)
    for t in tile['trees']:
        x, z, h = t['x'], t['z'], t['height']
        points.extend(([x-h*.4, z-h*.4], [x+h*.4, z+h*.4]))
        ys.append(h+max(terrain or [0]))
        fixed += 64
    l, u, r, v = bounds(points)
    counts = [fixed+sum(building_cost(b, lod) for b in tile['buildings']) for lod in range(5)]
    return dict(id=tile['id'], bounds=[l, u, r, v], box=[l, min(ys), u, r, max(ys)+.5, v],
                bytes=path.stat().st_size, sha256=sha(path), triangles=counts,
                buildings=len(tile['buildings']))


def terrain_range(doc):
    g = doc.get('terrain')
    return (min(g['values']), max(g['values'])) if g else None


def base_cost(city):
    # The web terrain is always resident, independently of the shot's visible geometry.
    if 'terrain' in city:
        grid = city['terrain']
        w, h = grid['cols'], grid['rows']
        n = (w-1)*(h-1)*2
        return n, w*h*64+n*12
    n = sum(corners(p) for p in city['boundary'])
    return n, n*96


def compile_pack(args, root):
    site = read(args.site)
    audit(site)
    require(site['unit'] == 'm', 'Calibrate the site in metres first')
    patches = apply_patches(site, args.landmark)
    report = audit(site)
    check_extra(site)
    require(8 <= args.tile <= 2048, 'Use 8..2048 metre tiles')
    chunks = split(site, args.tile)
    folder = root/'tiles'
    folder.mkdir()
    meta = {k: site[k] for k in ('title', 'unit', 'origin', 'boundary', 'sources', 'terrain') if k in site}
    meta.update(schema='astra-city/1', tileSize=args.tile, tiles=[], patches=patches,
                sourceSha256=sha(args.site), evidence=report['evidence'],
                heightMethods=Counter(b.get('evidence', {}).get('height', {}).get('method', 'unknown')
                                      for b in site['buildings']))
    heights = terrain_range(site)
    for k, tile in sorted(chunks.items()):
        path = folder/(k+'.json')
        write(path, tile)
        meta['tiles'].append(describe(tile, path, heights))
    write(root/'city.json', meta)
    route = read(args.route)
    write(root/'route.json', route)
    flight = plan(route, meta['tiles'], chunks, sha(root/'city.json'), base_cost(meta), meta.get('terrain'))
    require(not args.strict or not flight['summary']['collisions'], 'Camera intersects a building or ground')
    write(root/'plan.json', flight)
    write(root/'checks.json', {k: sha(root/k) for k in ('city.json', 'route.json', 'plan.json')})
    return meta, flight


def verify(root):
    require(read(root/'checks.json') == {k: sha(root/k) for k in ('city.json', 'route.json', 'plan.json')},
            'Pack metadata changed')
    city = read(root/'city.json')
    require(city['schema'] == 'astra-city/1', 'Wrong city format')
    tiles = {}
    heights = terrain_range(city)
    for t in city['tiles']:
        k = t['id']
        require(TILE_ID.fullmatch(k) and k not in tiles, 'Bad tile id')
        path = root/'tiles'/(k+'.json')
        require(not path.is_symlink() and sha(path) == t['sha256'], f'Tile {k} changed')
        tile = tiles[k] = read(path)
        require(describe(tile, path, heights) == t, f'Tile {k} metadata mismatch')
    flight = read(root/'plan.json')
    expected = plan(read(root/'route.json'), city['tiles'], tiles, sha(root/'city.json'), base_cost(city), city.get('terrain'))
    require(flight == expected, 'Flight or resource schedule mismatch')
    return city, flight


def main():
    p = argparse.ArgumentParser(description=__doc__)
    tasks = p.add_subparsers(dest='cmd', required=True)
    build = tasks.add_parser('build')
    build.add_argument('site', type=Path)
    build.add_argument('--route', type=Path, required=True)
    build.add_argument('--tile', type=int, default=128)
    build.add_argument('--landmark', type=Path, action='append', default=[])
    build.add_argument('--out', type=Path, required=True)
    tasks.add_parser('verify').add_argument('pack', type=Path)
    for task in tasks.choices.values():
        task.add_argument('--strict', action='store_true', help='Reject building intersections')
    args = p.parse_args()
    try:
        if args.cmd == 'build':
            require(not args.out.exists() and not args.out.is_symlink(), 'Use a new output directory')
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
                folder = Path(tmp)/'pack'
                folder.mkdir()
                city, flight = compile_pack(args, folder)
                folder.rename(args.out)
        else:
            city, flight = verify(args.pack)
        summary = flight['summary']
        print(json.dumps(dict(tiles=len(city['tiles']), buildings=sum(city['evidence'].values()),
                              **{k: v for k, v in summary.items() if k != 'collisions'},
                              collisions=len(summary['collisions'])), ensure_ascii=False))
        require(not args.strict or not summary['collisions'], 'Camera intersects a building or ground')
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, AttributeError) as err:
        sys.exit(f'City error: {err}')


if __name__ == '__main__':
    main()
