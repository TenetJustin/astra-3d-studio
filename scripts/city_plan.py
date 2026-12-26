"""Camera sampling, conservative frustum tests, detail budgets and path clearance."""
import math

from check_site import require, number

DEFAULTS = dict(aspect=16/9, hz=4, far=3500, lead=1.5, hysteresis=0.18,
                distances=[45, 125, 300, 850], triangles=1800000, memoryMiB=384)


def vector(p):
    return isinstance(p, list) and len(p) == 3 and all(number(n) for n in p)


def sub(a, b):
    return [x-y for x, y in zip(a, b)]


def normalize(v):
    d = math.hypot(*v)
    require(d > 1e-8, 'Camera needs a nonvertical viewing direction')
    return [x/d for x in v]


def mix(a, b, t):
    return [x+(y-x)*t for x, y in zip(a, b)]


def sample(route):
    require(isinstance(route, dict) and set(route) <= set(DEFAULTS) | {'keys'},
            'Use keys and supported flight parameters')
    cfg = {**DEFAULTS, **route}
    keys = cfg.pop('keys')
    for k, (lo, hi) in dict(aspect=(.2, 5), hz=(1, 60), far=(1, 100000), lead=(0, 30),
                            hysteresis=(0, 1), triangles=(1, 10**9), memoryMiB=(.01, 65536)).items():
        require(number(cfg[k]) and lo <= cfg[k] <= hi, f'Invalid {k}')
    ds = cfg['distances']
    require(isinstance(ds, list) and len(ds) == 4 and all(number(d) and d > 0 for d in ds)
            and sorted(set(ds)) == ds, 'Provide four increasing LOD distances')
    require(isinstance(keys, list) and keys, 'Empty camera route')
    frames = []
    for i, k in enumerate(keys):
        require(vector(k['eye']) and vector(k['target']) and number(k['time'])
                and number(k.get('fov', 48)) and 10 <= k.get('fov', 48) <= 120, 'Bad camera key')
        if i == 0:
            require(k['time'] == 0, 'Start route at zero')
            continue
        a = keys[i-1]
        n = math.ceil((k['time'] - a['time'])*cfg['hz'])
        require(0 < n and len(frames)+n <= 30000, 'Check increasing times and sample count')
        for j in range(n):
            frames.append(dict(eye=mix(a['eye'], k['eye'], j/n), target=mix(a['target'], k['target'], j/n),
                               time=a['time']+(k['time']-a['time'])*j/n,
                               fov=a.get('fov', 48)+(k.get('fov', 48)-a.get('fov', 48))*j/n))
    frames.append(dict(time=k['time'], eye=k['eye'], target=k['target'], fov=k.get('fov', 48)))
    return cfg, frames


def frustum(camera, cfg):
    """Planes through the eye. A box outside any one plane cannot enter the image."""
    f = normalize(sub(camera['target'], camera['eye']))
    r = normalize([-f[2], 0, f[0]])
    u = [-r[2]*f[1], r[2]*f[0]-r[0]*f[2], r[0]*f[1]]
    v = math.tan(math.radians(camera['fov']*.5))
    planes = [(f, 0), ([-n for n in f], cfg['far'])]
    for axis, limit in ((r, v*cfg['aspect']), (u, v)):
        for sign in (-1, 1):
            planes.append(([limit*x+sign*y for x, y in zip(f, axis)], 0))
    return [(n, d-sum(x*y for x, y in zip(n, camera['eye']))) for n, d in planes]


def visible(planes, box):
    a, b, c, x, y, z = box
    for (i, j, k), d in planes:
        if (x if i > 0 else a)*i+(y if j > 0 else b)*j+(z if k > 0 else c)*k+d < -1e-6:
            return False
    return True


def distance(eye, box):
    return math.hypot(*(max(0, box[i]-x, x-box[i+3]) for i, x in enumerate(eye)))


def ring_hit(x, z, ring):
    odd = False
    a, b = ring[-1]
    for c, d in ring:
        if (b > z) != (d > z) and x < a+(c-a)*(z-b)/(d-b):
            odd = not odd
        a, b = c, d
    return odd


def intersects(a, b, p, bottom, top):
    """Split the eye segment at every edge and floor crossing, including courtyard rings."""
    dx, dy, dz = sub(b, a)
    cuts = [0., 1.]
    if dy:
        cuts.extend((y-a[1])/dy for y in (bottom, top) if 0 < (y-a[1])/dy < 1)
    for ring in [p['outer'], *p['holes']]:
        x, z = ring[-1]
        for u, v in ring:
            h, k = u-x, v-z
            det = dx*k-dz*h
            if det:
                t = ((x-a[0])*k-(z-a[2])*h)/det
                s = ((x-a[0])*dz-(z-a[2])*dx)/det
                if 0 < t < 1 and 0 <= s <= 1:
                    cuts.append(t)
            x, z = u, v
    cuts.sort()
    for l, r in zip(cuts, cuts[1:]):
        x, y, z = mix(a, b, (l+r)/2)
        if bottom < y < top and ring_hit(x, z, p['outer']) and not any(
                ring_hit(x, z, h) for h in p['holes']):
            return True
    return False


def blocked(a, b, obj):
    y = obj.get('ground', 0)
    if min(a[1], b[1]) > y+obj['height'] or max(a[1], b[1]) < y:
        return False
    if obj.get('sections'):
        return any(intersects(a, b, s, y+s['bottom'], y+s['top']) for s in obj['sections'])
    h = y+obj.get('clearance', 0)
    return (intersects(a, b, obj, h, y+obj['height']) or
            any(intersects(a, b, p, y, h) for p in obj.get('base', [])))


def cost(tile, lod):
    # Planning proxy only. Includes instance transforms, triangle buffers and JSON expansion.
    n = tile['triangles'][lod]
    return n, n*96+4*tile['bytes']


def ground_hit(a, b, grid):
    """Check the camera against the piecewise planar DEM at triangle boundaries."""
    if not grid:
        return min(a[1], b[1]) < 0
    w, h = grid['cols'], grid['rows']
    def uv(p):
        return [(p[0]-grid['x0'])/grid['step'], (p[2]-grid['z0'])/grid['step']]
    start, end = uv(a), uv(b)
    cuts = {0., 1.}
    for x, y, limit in zip(start+[sum(start)], end+[sum(end)], (w, h, w+h)):
        for edge in range(max(0, math.ceil(min(x, y))), min(limit, math.floor(max(x, y))+1)):
            if x != y:
                cuts.add((edge-x)/(y-x))
    data = grid['values']
    for t in cuts:
        u, v = mix(start, end, t)
        if not (0 <= u <= w-1 and 0 <= v <= h-1):
            continue
        x, z = min(w-2, int(u)), min(h-2, int(v))
        k, du, dv = z*w+x, u-x, v-z
        height = (data[k]*(1-du-dv)+data[k+1]*du+data[k+w]*dv if du+dv <= 1 else
                  data[k+w+1]*(du+dv-1)+data[k+w]*(1-du)+data[k+1]*(1-dv))
        if a[1]+t*(b[1]-a[1]) <= height:
            return True
    return False


def plan(route, tiles, objects, city_hash, base=(0, 0), grid=None):
    cfg, frames = sample(route)
    index = {t['id']: t for t in tiles}
    max_bytes = cfg['memoryMiB']*1048576
    old, issues, reduced = {}, [], 0
    for i, frame in enumerate(frames):
        eye = frame['eye']
        planes = frustum(frame, cfg)
        candidates = []
        prev = frames[max(0, i-1)]['eye']
        if ground_hit(prev, eye, grid):
            issues.append(dict(step=i, id='@terrain', reason='camera intersects ground'))
        for tile in tiles:
            k, box = tile['id'], tile['box']
            if all(max(x, y) >= box[j] and min(x, y) <= box[j+3]
                   for j, (x, y) in enumerate(zip(prev, eye))):
                for b in objects[k]['buildings']:
                    if blocked(prev, eye, b):
                        issues.append(dict(step=i, id=b['id'], reason='camera intersects building'))
            if not visible(planes, box):
                continue
            d = distance(eye, box)
            # Retain a higher level until the camera has crossed a wider exit threshold.
            want = sum(d <= limit*(1+(cfg['hysteresis'] if old.get(k, 0) >= 4-j else 0))
                       for j, limit in enumerate(cfg['distances']))
            candidates.append((d, k, want))
        # Reserve all visible silhouettes before allocating any optional detail.
        tris, bytes_used = base
        for _, k, _ in candidates:
            nt, nb = cost(index[k], 0)
            tris += nt
            bytes_used += nb
        require(tris <= cfg['triangles'] and bytes_used <= max_bytes,
                f"Step {i} cannot fit even LOD0 ({tris} triangles, {bytes_used} estimated bytes). "
                "Reduce far distance, split the view, simplify source geometry or remeasure the budget.")
        previous_lod, old = old, {}
        view = []
        for d, k, want in sorted(candidates):
            item = index[k]
            t0, b0 = cost(item, 0)
            for lod in range(want, -1, -1):
                nt, nb = cost(item, lod)
                if tris+nt-t0 <= cfg['triangles'] and bytes_used+nb-b0 <= max_bytes:
                    break
            tris += nt-t0
            bytes_used += nb-b0
            old[k] = lod
            reduced += int(lod != want)
            view.append(dict(id=k, lod=lod, requested=want))
        # LOD0 uses the outer envelope. Warn when a coarse proxy would close an actual passage.
        for k in sorted(old.keys() | previous_lod.keys()):
            if old.get(k, 1) and previous_lod.get(k, 1):
                continue
            for b in objects[k]['buildings']:
                if b.get('sections') and not b.get('landmark'):
                    base_y = b.get('ground', 0)
                    if max(eye[1], prev[1]) >= base_y and min(eye[1], prev[1]) <= base_y+b['height']:
                        if blocked(prev, eye, dict(b, sections=[])) and not blocked(prev, eye, b):
                            issues.append(dict(step=i, id=b['id'], reason='LOD0 closes passage'))
        frame.update(visible=view, triangles=tris, estimatedBytes=bytes_used, prefetch=[])
    # Reserve future blocks, including a finer version of a currently visible block.
    for i, frame in enumerate(frames):
        seen = {(a['id'], a['lod']) for a in frame['visible']}
        j = i+1
        while j < len(frames) and frames[j]['time'] <= frame['time'] + cfg['lead']:
            for entry in frames[j]['visible']:
                k, lod = entry['id'], entry['lod']
                if (k, lod) in seen:
                    continue
                seen.add((k, lod))
                nt, nb = cost(index[k], lod)
                if frame['triangles']+nt <= cfg['triangles'] and frame['estimatedBytes']+nb <= max_bytes:
                    frame['triangles'] += nt
                    frame['estimatedBytes'] += nb
                    frame['prefetch'].append(dict(id=k, lod=lod))
            j += 1
    summary = dict(steps=len(frames), reduced=reduced, collisions=issues,
                   groundTriangles=base[0], groundEstimatedBytes=base[1],
                   peakEstimatedBytes=max(f['estimatedBytes'] for f in frames),
                   peakTriangles=max(f['triangles'] for f in frames),
                   peakVisible=max(len(f['visible']) for f in frames),
                   peakResident=max(len(f['visible'])+len(f['prefetch']) for f in frames))
    return dict(schema='astra-flight/1', citySha256=city_hash, steps=frames, summary=summary, **cfg)
