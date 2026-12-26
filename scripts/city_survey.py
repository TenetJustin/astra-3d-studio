#!/usr/bin/env python3
"""Calibrate an Astra metric site from a terrain grid and/or streamed, registered points."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import median
import struct
import tempfile

from check_site import audit, number, require, unique_pairs


MAX_CELLS = 4_194_304
TILE = 32
SAMPLES = 96


def read_json(path):
    with path.open(encoding='utf-8-sig') as stream:
        return json.load(stream, object_pairs_hook=unique_pairs)


def validate_size(cols, rows, step):
    require(all(type(n) is int and n >= 2 for n in (cols, rows)) and cols*rows <= MAX_CELLS,
            "Grid must be at least 2 by 2 and up to 4194304 samples. Crop it first.")
    require(number(step) and step > 0, "Expected positive grid spacing in m")


def read_grid(path, origin):
    if path.suffix.lower() == '.json':
        require(path.stat().st_size <= 128*1024**2, "Crop the local grid JSON to 128 MiB or less")
        data = read_json(path)
        validate_size(data['cols'], data['rows'], data['step'])
        require(number(data['x0']) and number(data['z0']), "Invalid local grid origin")
        require(isinstance(data['values'], list)
                and len(data['values']) == data['rows']*data['cols']
                and all(map(number, data['values'])), "Grid needs finite, row-major local elevations")
        return {k: data[k] for k in ('x0','z0','cols','rows','step','values')}
    require(path.suffix.lower() == '.asc', "Use a local JSON grid or ESRI ASCII .asc")
    with path.open(encoding='utf-8-sig') as stream:
        header = {}
        for _ in range(6):
            k, v = next(stream, '').split()
            header[k.lower()] = v
        cols, rows, step = int(header['ncols']), int(header['nrows']), float(header['cellsize'])
        validate_size(cols, rows, step)
        nodata = float(header['nodata_value'])
        anchor = 'center' if 'xllcenter' in header else 'corner'
        shift = 0 if anchor == 'center' else step / 2
        x0 = float(header['xll'+anchor]) - origin[0] + shift
        z0 = origin[1] - float(header['yll'+anchor]) - shift - (rows-1)*step
        require(all(map(number, [x0, z0, nodata])), "Invalid ASCII grid header")
        values = []
        for line in stream:
            row = line.split()
            require(len(row) == cols and len(values) < cols*rows, "Wrong ASC row size or count")
            for word in row:
                v = float(word)
                require(v != nodata and number(v - origin[2]), "Crop out NoData or invalid elevations")
                values.append(v - origin[2])
        require(len(values) == cols*rows, "Missing ASC rows")
        return dict(x0=x0, z0=z0, cols=cols, rows=rows, step=step, values=values)


def sample(grid, x, z):
    """Bilinear interpolation at cell centres, never extrapolate across missing terrain."""
    u, v = (x-grid['x0'])/grid['step'], (z-grid['z0'])/grid['step']
    w, h = grid['cols'], grid['rows']
    if not (0 <= u <= w-1 and 0 <= v <= h-1):
        return None
    i, j = min(int(u), w-2), min(int(v), h-2)
    a, b = u-i, v-j
    y = grid['values']
    k = j*w+i
    return ((1-a)*y[k] + a*y[k+1])*(1-b) + ((1-a)*y[k+w] + a*y[k+w+1])*b


def las_points(path):
    """Read the standard XYZ/class bytes in uncompressed LAS 1.2–1.4, without GPS or VLR data."""
    with path.open('rb') as stream:
        h = stream.read(375)
        require(len(h) >= 227 and h[:4] == b'LASF' and h[24] == 1 and h[25] in (2, 3, 4),
                "Expected LAS 1.2, 1.3 or 1.4")
        size, offset = struct.unpack_from('<HI', h, 94)
        fmt, stride, count = struct.unpack_from('<BHI', h, 104)
        require(size >= (227, 235, 375)[h[25]-2] and size <= offset, "Bad LAS point offset")
        require(fmt <= (3, 5, 10)[h[25]-2], "Invalid point format or compressed LAS. Unpack LAZ first.")
        require(stride >= (20,28,26,34,57,63,30,36,38,59,67)[fmt], "Invalid LAS point stride")
        if h[25] == 4:
            count = struct.unpack_from('<Q', h, 247)[0] or count
        require(count > 0 and offset + count*stride <= path.stat().st_size, "Empty or truncated LAS")
        sx, sy, sz, ox, oy, oz = struct.unpack_from('<6d', h, 131)
        require(all(number(n) and n > 0 for n in (sx, sy, sz))
                and all(map(number, (ox, oy, oz))), "Invalid LAS scale or offset")
        stream.seek(offset)
        for _ in range(count):
            buf = stream.read(stride)
            x, y, z = struct.unpack_from('<iii', buf)
            cls = buf[15] if fmt >= 6 else buf[15] & 31
            # Ignore synthetic and withheld points. Legacy flags live alongside classification.
            flags = buf[15] >> 5 if fmt < 6 else buf[14]
            if flags & 5:
                continue
            yield x*sx+ox, y*sy+oy, z*sz+oz, cls


def points(path):
    ext = path.suffix.lower()
    if ext == '.las':
        yield from las_points(path)
        return
    require(ext in ('.xyz', '.csv'), "Use XYZ, CSV or uncompressed LAS")
    with path.open(encoding='utf-8-sig', newline='') as stream:
        columns = None
        if ext == '.csv':
            rows = csv.reader(stream)
            header = [s.strip().lower() for s in next(rows, ())]
            columns = len(header)
            require(header in (['east','north','height','class'], ['east','north','height']),
                    'Expected CSV header east,north,height[,class]')
        else:
            rows = (line.split() for line in stream if line.strip() and not line.lstrip().startswith('#'))
        for i, row in enumerate(rows, 1):
            require((len(row) == columns if columns else len(row) in (3, 4)),
                    f"Wrong point fields at record {i}")
            yield float(row[0]), float(row[1]), float(row[2]), int(row[3]) if len(row) == 4 else 0


def edges(ring):
    return zip(ring, ring[1:] + ring[:1])


def crossings(rings, z):
    return sorted(ax + (bx-ax)*(z-az)/(bz-az) for ring in rings
                  for (ax, az), (bx, bz) in edges(ring) if (az > z) != (bz > z))


def ground_probe(rings):
    # At mid-depth find the middle of the longest solid interval, avoiding courtyards.
    zs = [z for _, z in rings[0]]
    z = (min(zs)+max(zs)) / 2
    xs = crossings(rings, z)
    a, b = max(zip(xs[::2], xs[1::2]), key=lambda pair: pair[1]-pair[0])
    return (a+b)/2, z


def distance_sq(x, z, ring):
    distance = math.inf
    for (a, b), (c, d) in edges(ring):
        u, v = c-a, d-b
        t = max(0, min(1, ((x-a)*u+(z-b)*v)/(u*u+v*v)))
        distance = min(distance, (x-a-t*u)**2 + (z-b-t*v)**2)
    return distance


class Samples:
    """One return per half-metre cell, retaining only a bounded bottom-k spatial sample."""
    def __init__(self):
        self.cells = {}
        self.limit = None
        self.hits = 0

    def add(self, x, z, y):
        self.hits += 1
        cell = (math.floor(2*x), math.floor(2*z))
        rank = (hash(cell), cell)
        if rank in self.cells or (self.limit is not None and rank >= self.limit):
            return
        if self.limit is not None:
            del self.cells[self.limit]
        self.cells[rank] = y
        if len(self.cells) == SAMPLES:
            self.limit = max(self.cells)

    def summary(self, minimum):
        ys = list(self.cells.values())
        mid = median(ys) if ys else None
        support = sum(abs(y-mid) <= .75 for y in ys)
        ok = support >= minimum and support >= .7*len(ys)
        return dict(hits=self.hits, cells=len(ys), support=support, median=mid, reliable=ok)


def collect(args, buildings):
    bins = defaultdict(list)
    groups = [defaultdict(Samples) for _ in buildings]
    pad = args.collar
    for i, b in enumerate(buildings):
        xs, zs = zip(*b['outer'])
        x0, x1, z0, z1 = min(xs)-pad, max(xs)+pad, min(zs)-pad, max(zs)+pad
        tx = range(math.floor(x0/TILE), math.floor(x1/TILE)+1)
        tz = range(math.floor(z0/TILE), math.floor(z1/TILE)+1)
        require(len(tx)*len(tz) <= 65536, "Check building dimensions or units")
        box = (i, x0, x1, z0, z1, [b['outer'], *b['holes']])
        for u in tx:
            for v in tz:
                bins[u, v].append(box)
    classes = Counter()
    for e, n, h, cls in points(args.points):
        x, z, y = e-args.origin[0], args.origin[1]-n, h-args.origin[2]
        require(all(map(number, (x, z, y))) and 0 <= cls <= 255, "Invalid point or class")
        classes[str(cls)] += 1
        if cls not in (0, 1, 2, 6):
            continue
        roofs = []
        for i, x0, x1, z0, z1, rings in bins.get((math.floor(x/TILE), math.floor(z/TILE)), ()):
            if not (x0 <= x <= x1 and z0 <= z <= z1):
                continue
            if cls == 2:
                if distance_sq(x, z, rings[0]) <= pad*pad:
                    groups[i]['ground'].add(x, z, y)
            elif sum(xx > x for xx in crossings(rings, z)) % 2 and all(
                    distance_sq(x, z, r) >= args.inset**2 for r in rings):
                roofs.append(i)
        # One return cannot independently confirm adjacent overlapping footprints.
        if len(roofs) == 1:
            groups[roofs[0]]['roof' if cls == 6 else 'unknown'].add(x, z, y)
        elif roofs:
            for i in roofs:
                groups[i]['ambiguous'] = groups[i].get('ambiguous', 0) + 1
    require(classes, "No usable input records")
    return groups, dict(classes)


def calibrate(args, building, data, grid, sources):
    """Keep point support and input estimates visible, including when a proposal is rejected."""
    require('survey' not in building and isinstance(building.get('evidence', {}), dict),
            "Use the original site before survey")
    require('ground' not in building or number(building['ground']), "Invalid existing ground")
    info = building['survey'] = dict(originalHeight=building['height'], sourceIds=list(sources.values()))
    flags = info['review'] = []
    ground = roof = None
    ground_sources = []
    if grid:
        probe = ground_probe([building['outer'], *building['holes']])
        ground = sample(grid, *probe)
        info.update(probe=probe, terrainHeight=ground)
        if ground is not None:
            ground_sources = [sources['dem']]
    if args.points:
        measurements = info['samples'] = {kind: data[kind].summary(args.minimum)
                                           for kind in ('ground', 'roof', 'unknown')}
        info['ambiguousSkipped'] = data.get('ambiguous', 0)
        if measurements['ground']['reliable']:
            local = measurements['ground']['median']
            if ground is not None and abs(local-ground) > 1:
                flags.append('terrain_ground_conflict')
            if ground is None:
                ground = local
                ground_sources = [sources['points']]
        if measurements['roof']['reliable']:
            roof = measurements['roof']['median']
        elif not measurements['roof']['hits'] and measurements['unknown']['reliable']:
            roof = measurements['unknown']['median']
            flags.append('unclassified_surface')
        else:
            flags.append('weak_roof_support')
    if 'ground' in building:
        info['originalGround'] = building['ground']
        if ground is not None and abs(ground-building['ground']) > 1:
            flags.append('existing_ground_conflict')
    if ground is None:
        flags.append('no_ground')
    info['proposedGround'] = ground
    can_place = (ground is not None and 'terrain_ground_conflict' not in flags
                 and 'existing_ground_conflict' not in flags)
    if roof is not None and ground is not None:
        height = roof-ground
        info.update(proposedHeight=height, delta=height-building['height'])
        if building.get('sections'):
            # A measured roof does not describe how to move podiums, setbacks or the crown.
            flags.append('section_geometry')
        if height <= building.get('clearance', 0):
            flags.append('invalid_height')
        if abs(info['delta']) > max(2, .2*building['height']):
            flags.append('height_conflict')
    accepted = building['id'] in args.accept
    require(not accepted or (can_place and roof is not None and 'invalid_height' not in flags
                             and 'section_geometry' not in flags),
            f"{building['id']} needs manual geometry or better measurements")
    applied = info['applied'] = []
    if args.apply and can_place:
        def update(field, value, method, refs):
            evidence = building.setdefault('evidence', {})
            if field in evidence:
                info.setdefault('originalEvidence', {})[field] = evidence[field]
            evidence[field] = dict(method=method, sourceIds=refs)
            building[field] = value
            building['sourceIds'] = list(dict.fromkeys(building['sourceIds'] + refs))
            applied.append(field)

        update('ground', ground, 'dem-bilinear' if grid and info['terrainHeight'] is not None
               else 'cloud-ground-median', ground_sources)
        if roof is not None and (not flags or accepted):
            info['explicitlyAccepted'] = accepted
            update('height', height, 'surface-median' if 'unclassified_surface' in flags
                   else 'roof-median', list(dict.fromkeys(ground_sources + [sources['points']])))


def run(args):
    require(args.dem or args.points, "Provide --dem or --points")
    require(all(map(number, args.origin)) and 0 < args.inset < 100 and 0 < args.collar < 100
            and 3 <= args.minimum <= SAMPLES, "Invalid origin, inset, collar or sample minimum")
    require(args.apply or not args.accept, "Use --accept with --apply")
    require(not args.out.exists() and not args.out.is_symlink(), "Choose a new output file")
    site = read_json(args.site)
    audit(site)
    require(site['unit'] == 'm' and 'survey' not in site, "Use an original, unsurveyed metre site")
    require(not args.dem or 'terrain' not in site, "Existing terrain, start from a copy without terrain")
    buildings = site['buildings']
    require(set(args.accept) <= {b['id'] for b in buildings}, "Unknown accepted building id")
    sources = {}
    for kind, path in [('dem', args.dem), ('points', args.points)]:
        if not path:
            continue
        digest = hashlib.sha256()
        with path.open('rb') as f:
            for chunk in iter(lambda: f.read(1024*1024), b''):
                digest.update(chunk)
        uid = sources[kind] = kind + '-' + digest.hexdigest()[:16]
        entry = dict(id=uid, ref=path.name, sha256=digest.hexdigest())
        if args.credit:
            entry['ref'] += ' · ' + args.credit
        site['sources'].append(entry)
    grid = None
    if args.dem:
        grid = site['terrain'] = read_grid(args.dem, args.origin)
    groups, counts = collect(args, buildings) if args.points else ([{}]*len(buildings), {})
    for building, data in zip(buildings, groups):
        calibrate(args, building, data, grid, sources)
    summary = site['survey'] = dict(schema='astra-survey/1', originENU=args.origin,
                                    sourceIds=sources, pointClasses=counts, inset=args.inset,
                                    collar=args.collar, minimum=args.minimum, buildings=len(buildings),
                                    groundApplied=sum('ground' in b['survey']['applied'] for b in buildings),
                                    heightsApplied=sum('height' in b['survey']['applied'] for b in buildings),
                                    review=sum(bool(b['survey']['review']) for b in buildings))
    audit(site)
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        dest = Path(tmp)/'survey.json'
        with dest.open('w', encoding='utf-8') as f:
            json.dump(site, f, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        os.link(dest, args.out)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('site', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--dem', type=Path)
    parser.add_argument('--points', type=Path)
    parser.add_argument('--origin', type=float, nargs=3, metavar=('E','N','H'), default=[0,0,0])
    parser.add_argument('--inset', type=float, default=.5, help='Roof inset in metres')
    parser.add_argument('--collar', type=float, default=3., help='Ground sampling band in metres')
    parser.add_argument('--minimum', type=int, default=6, help='Minimum supported cells per estimate')
    parser.add_argument('--credit', help='Source attribution, licence and acquisition date')
    parser.add_argument('--apply', action='store_true', help='Apply supported ground and height estimates')
    parser.add_argument('--accept', action='append', default=[], metavar='ID',
                        help='Also accept a reviewed unclassified surface or height discrepancy for this ID')
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, OverflowError, csv.Error, struct.error) as err:
        parser.error(str(err))
