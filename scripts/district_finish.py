"""Camera-scale district finishes, in metres. Run inside Blender on a copy."""
import math
import random

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


class Graph:
    """Small shader helpers local to an isolated lookdev material."""
    def __init__(self, graph):
        self.g = graph
        self.g.nodes.clear()
        self.count = 0

    def node(self, kind):
        n = self.g.nodes.new('ShaderNode' + kind)
        n.location = ((self.count % 7) * 285, -(self.count // 7) * 450)
        self.count += 1
        return n

    def plug(self, value, socket):
        if isinstance(value, tuple) and len(value) == 3:
            if socket.type == 'RGBA':
                value = (*value, 1)
        if isinstance(value, bpy.types.NodeSocket):
            self.g.links.new(value, socket)
        else:
            socket.default_value = value

    def calc(self, mode, a, b):
        n = self.node('Math')
        n.operation = mode
        self.plug(a, n.inputs[0])
        self.plug(b, n.inputs[1])
        return n.outputs[0]

    def scale(self, a, b):
        n = self.node('VectorMath')
        n.operation = 'MULTIPLY'
        self.plug(a, n.inputs[0])
        self.plug(b, n.inputs[1])
        return n.outputs[0]

    def remap(self, fac, lo, hi, left=0, right=1):
        n = self.node('MapRange')
        for i, value in enumerate((fac, lo, hi, left, right)):
            self.plug(value, n.inputs[i])
        return n.outputs[0]

    def blend(self, fac, a, b):
        n = self.node('MixRGB')
        for i, value in enumerate((fac, a, b)):
            self.plug(value, n.inputs[i])
        return n.outputs[0]

    def noise(self, vec, scale, detail=4, distortion=0):
        n = self.node('TexNoise')
        for key, v in zip(('Vector', 'Scale', 'Detail', 'Distortion'), (vec, scale, detail, distortion)):
            self.plug(v, n.inputs[key])
        return n.outputs['Fac']

    def xyz(self, vec):
        n = self.node('SeparateXYZ')
        self.plug(vec, n.inputs[0])
        return tuple(n.outputs)

    def vector(self, x, y, z):
        n = self.node('CombineXYZ')
        for i, v in enumerate((x, y, z)):
            self.plug(v, n.inputs[i])
        return n.outputs[0]


# Single scattering approximation restricted to camera rays. Does not contaminate irradiance.
HAZE = (.245, .385, .57)


class Finish(Graph):
    def __init__(self, name):
        self.mat = bpy.data.materials.new(name)
        self.mat.use_nodes = True
        super().__init__(self.mat.node_tree)
        self.geo = self.node('NewGeometry')
        self.pos = self.geo.outputs['Position']
        self.bsdf = self.node('BsdfPrincipled')
        self.camera = self.node('CameraData')

    def bump(self, height, distance, strength=.6):
        n = self.node('Bump')
        n.inputs['Strength'].default_value = strength
        n.inputs['Distance'].default_value = distance
        self.plug(height, n.inputs['Height'])
        self.plug(n.outputs[0], self.bsdf.inputs['Normal'])

    def complete(self, color, rough=.5, metal=0, haze=.00029):
        for prop, val in zip(('Base Color', 'Roughness', 'Metallic'), (color, rough, metal)):
            self.plug(val, self.bsdf.inputs[prop])
        distance = self.camera.outputs['View Distance']
        tau = self.calc('MULTIPLY', distance, -haze*.45)
        density = self.calc('SUBTRACT', 1, self.calc('EXPONENT', tau, 0))
        amount = self.calc('MULTIPLY', self.node('LightPath').outputs['Is Camera Ray'], density)
        emission = self.node('Emission')
        self.plug(HAZE, emission.inputs[0])
        mix = self.node('MixShader')
        self.plug(amount, mix.inputs[0])
        self.plug(self.bsdf.outputs[0], mix.inputs[1])
        self.plug(emission.outputs[0], mix.inputs[2])
        self.plug(mix.outputs[0], self.node('OutputMaterial').inputs['Surface'])
        # Prevent Cycles wasting samples on the camera-only aerial perspective.
        if hasattr(self.mat.cycles, 'emission_sampling'):
            self.mat.cycles.emission_sampling = 'NONE'
        return self.mat


def sky(scene):
    """Overcast patches on a warm summer sky. No volumetric grid or HDR required."""
    graph = Graph(scene.world.node_tree)
    p = graph.node('TexCoord').outputs['Generated']
    x, y, z = graph.xyz(p)
    height = graph.remap(z, -.03, .26)
    c = graph.blend(height, (.63, .78, .98), (.046, .204, .54))
    cloud = graph.noise(graph.scale(p, (2.4, 2.4, 13.)), 1.6, 8, .31)
    c = graph.blend(graph.remap(cloud, .475, .66, 0, .91), c, (1.8, 1.67, 1.51))
    c = graph.blend(graph.remap(z, -.32, -.015, 1, 0), c, (.06, .07, .08))
    bg = graph.node('Background')
    graph.plug(c, bg.inputs[0])
    graph.plug(graph.blend(graph.node('LightPath').outputs['Is Camera Ray'],
                           (.69,)*3, (1.27,)*3), bg.inputs['Strength'])
    graph.plug(bg.outputs[0], graph.node('OutputWorld').inputs['Surface'])
    for o in scene.objects:
        if o.type == 'LIGHT' and o.data.type == 'SUN':
            o.data.color = (1., .68, .39)
            o.data.energy = 4.7
            o.data.angle = math.radians(1.2)
            o.rotation_euler = Vector((.225, 1, -.385)).to_track_quat('-Z', 'Y').to_euler()


def rippled_sea():
    g = Finish('Tidal ripples')
    waves = g.noise(g.scale(g.pos, (.29, 1., 1.)), .21, 4.5, .36)
    g.bump(waves, 1.28, .92)
    colour = g.blend(g.remap(g.noise(g.pos, .006), .24, .73),
                     (.008, .032, .051), (.008, .085, .107))
    g.bsdf.inputs['IOR'].default_value = 1.333
    gloss = g.remap(g.noise(g.pos,.017),.27,.7,.085,.25)
    return g.complete(colour, gloss, .06, .000097)


def weather(name, dark, light, scale, rough=.8, metal=0, haze=.00024):
    g = Finish(name)
    f = g.remap(g.noise(g.pos, scale, 6), .29, .71)
    return g.complete(g.blend(f, dark, light), rough, metal, haze)


def facade(name, wall, glass_a, glass_b, width, height, frame, curtain):
    """Project a modular bay along each face's tangent. No per-window mesh arrays."""
    g = Finish(name)
    x, y, z = g.xyz(g.node('TexCoord').outputs['Object'])
    a, b, _ = g.xyz(g.geo.outputs['Normal'])
    u = g.calc('SUBTRACT', g.calc('MULTIPLY', a, y), g.calc('MULTIPLY', b, x))
    uv = g.vector(g.calc('DIVIDE', u, width), g.calc('DIVIDE', z, height), 0)
    brick = g.node('TexBrick')
    brick.offset = 0
    props = {'Vector':uv, 'Color1':glass_a, 'Color2':glass_b, 'Mortar':wall,
             'Scale':1, 'Brick Width':1, 'Row Height':1, 'Mortar Size':frame, 'Mortar Smooth':.55}
    for key, val in props.items():
        g.plug(val, brick.inputs[key])
    mask = brick.outputs['Fac']
    # Smooth vertical variation breaks up broad highlights on glazing.
    if curtain:
        f = g.noise(g.scale(g.pos, (.35, .35, .075)), 1, 2)
        g.bump(f, .025, .34)
        g.bsdf.inputs['Coat Weight'].default_value = .35
        g.bsdf.inputs['Coat Roughness'].default_value = .12
    colour = brick.outputs['Color']
    return g.complete(colour, g.remap(mask, 0, 1, .182 if curtain else .24, .58),
                      g.remap(mask, 0, 1, .72 if curtain else .44, .11), .00011 if curtain else .00027)


class Batch:
    """Static detail batched by purpose. Local coordinate axes stay orthogonal."""
    def __init__(self):
        self.points, self.faces, self.slot = [], [], []
        self.materials = {}

    def box(self, center, axis, width, depth, height, mat):
        p = Vector(center)
        i = len(self.points)
        u = Vector((axis[0], axis[1], 0)).normalized()*width*.5
        v = Vector((-axis[1], axis[0], 0)).normalized()*depth*.5
        w = Vector((0, 0, height*.5))
        self.points.extend(p+a*u+b*v+c*w for c in (-1, 1) for a, b in ((-1,-1),(1,-1),(1,1),(-1,1)))
        for face in ((3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)):
            self.add(tuple(i+j for j in face), mat)

    def add(self, face, mat):
        self.faces.append(face)
        self.slot.append(self.materials.setdefault(mat, len(self.materials)))

    def link(self, collection, name):
        if not self.faces:
            return
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(self.points, [], self.faces)
        for mat in self.materials:
            mesh.materials.append(mat)
        mesh.polygons.foreach_set('material_index', self.slot)
        mesh.update()
        o = bpy.data.objects.new(name, mesh)
        collection.objects.link(o)
        return o


def strip_windows(o, alloy, shadow, batch, spacing=2.5, rise=4.4, hero=False):
    """Add physical curtain-wall fins and slab edges to selected vertical quad facades."""
    for f in o.data.polygons:
        if f.normal.z**2 > .001 or len(f.vertices) != 4 or f.area < 24:
            continue
        points = sorted((o.matrix_world @ o.data.vertices[k].co for k in f.vertices), key=lambda p:p.z)
        left, right = points[:2]
        h = points[-1].z-left.z
        u = (right-left).normalized()
        v = o.matrix_world.to_3x3() @ f.normal
        width = (right-left).length
        if width < 2.8 or h < 4:
            continue
        edge = .44 if hero else .37
        cols = max(1, round(width/spacing))
        for i in range(cols+1):
            size = edge if i%4==0 else edge*.24
            mid = left.lerp(right, i/cols) + v*.19 + Vector((0,0,h/2))
            batch.box(mid, u, size, .55, h, alloy)
        # Interval groups on the tower are representative, not floor records.
        if hero and width>20 and h>60:
            for level in [3., 7., 11., 15.]:
                mid = (left+right)/2 + v*.47 + Vector((0,0,level))
                batch.box(mid, u, width*.82, .17, 1.68, shadow)
                batch.box(mid+Vector((0,0,1.2)), u, width*.82, .25, .39, alloy)
        floors = max(1, round(h/rise))
        for j in range(floors):
            mid = (left+right)/2 + v*.035 + Vector((0,0,h*j/floors+.08))
            batch.box(mid, u, width, .13, .24 if hero else .47, shadow)
        if points[-1].z>20:
            cap = (left+right)/2 + v*.08 + Vector((0,0,h+.31))
            batch.box(cap,u,width,.42,.87,alloy)


def architecture(scene, collection, exceptions):
    palettes = [
        ((.53,.48,.41), (.066,.089,.11), (.127,.149,.161)),
        ((.56,.53,.48), (.135,.173,.19), (.21,.237,.24)),
        ((.33,.32,.29), (.044,.083,.089), (.092,.127,.13)),
        ((.43,.35,.29), (.065,.083,.115), (.155,.139,.13)),
        ((.31,.29,.27), (.048,.075,.12), (.073,.116,.14)),
    ]
    homes = [facade('Apartment %d'%i, *p, 3.2+i*.1, 3.16, .116, False) for i,p in enumerate(palettes)]
    offices = [
        facade('Silver curtain', (.13,.16,.19), (.22,.52,.76), (.29,.63,.95), 2.2,4.4,.029,True),
        facade('Office blue', (.21,.22,.22), (.072,.225,.25), (.17,.318,.394), 1.8,3.5,.045,True),
        facade('Office bronze', (.29,.27,.23), (.106,.10,.101), (.145,.148,.165), 2.3,3.36,.08,True)]
    roof = weather('Roof',(.128,.131,.122),(.189,.185,.164),1.12)
    alloy = weather('Fins',(.31,.32,.34),(.65,.65,.64),.2,.23,.69,.00012)
    shadow = weather('Spandrel',(.017,.038,.072),(.04,.068,.12),.4,.25,.5,.00012)
    batch = Batch()
    rng = random.Random(144)
    main = {}
    for o in scene.objects:
        uid = o.get('astra_id')
        if not uid:
            continue
        mesh = o.data
        mesh.materials.clear()
        style = exceptions.get(uid)
        if style is not None:
            wall = offices[style]
            main[uid] = style
            strip_windows(o, alloy, shadow, batch, 1.95 if style==0 else 3.8,
                          4.4 if style==0 else 3.4, style==0)
        else:
            wall = rng.choice(homes)
        mesh.materials.append(wall)
        mesh.materials.append(roof)
        for face in mesh.polygons:
            face.material_index = int(abs(face.normal.z)>.75)
            if face.normal.z>.92 and face.area>135 and o.dimensions.z>18 and (
                    o.location-scene.camera.location).length<1700:
                p = o.matrix_world@face.center
                batch.box(p+Vector((0,0,1.6)), (1,0), 6, 4, 3.2, roof)
                batch.box(p+Vector((0,0,3.3)), (1,0), 5, 3, .3, roof)
                if face.area>450:
                    for side in (-1,1):
                        batch.box(p+Vector((0,side*4,1.1)), (1,0), 5.2, 2.1, 2.2, shadow)
                        batch.box(p+Vector((0,side*4,2.3)), (1,0), 5.6, 2.4, .24, roof)
    for o in scene.objects:
        if o.parent and o.parent.get('astra_id') and o.name.startswith('Facade '):
            o.hide_render = True
            o.hide_viewport = True
    batch.link(collection, 'Curtain walls and rooftop housings')
    return dict(featured=main, detailFaces=len(batch.faces))


def finish(scene, exceptions):
    """Use on an Astra city shot copy. Do not run on unknown local edits."""
    if scene.get('astra_finish') or 'astra_city_sha256' not in scene:
        raise ValueError('Load an untreated Astra city shot')
    if not scene.camera or not scene.world or not scene.world.node_tree:
        raise ValueError('Missing camera or environment')
    if not set(exceptions).issubset({ob.get('astra_id') for ob in scene.objects if ob.get('astra_id')}):
        raise ValueError('Unknown priority building')
    if any(type(n) is not int or n not in (0,1,2) for n in exceptions.values()):
        raise ValueError('Invalid curtain type')
    sky(scene)
    group = bpy.data.collections.new('Astra · inferred finish')
    scene.collection.children.link(group)
    report = architecture(scene, group, exceptions)
    sea = rippled_sea()
    road = weather('Paving',(.038,.04,.04),(.18,.16,.15),.43)
    grass = weather('Canopy ground',(.019,.031,.012),(.118,.155,.057),.065,.92,0,.000265)
    for o in scene.objects:
        if o.type != 'MESH' or o.get('astra_id'):
            continue
        material = {'Water':sea, 'Ground':grass, 'Roads':road}.get(o.name.split('.')[0])
        if material:
            o.data.materials[0] = material
            if material == grass:
                o.data.polygons.foreach_set('use_smooth', [True]*len(o.data.polygons))
    scene['astra_finish'] = 'illustrative, no field measurements'
    return group, report


def proximity(scene, center, radius):
    """First surface, before planting and marking. Trees avoid roads and buildings."""
    points, faces, tags = [], [], []
    for o in scene.objects:
        if o.type != 'MESH' or o.hide_render:
            continue
        if o.get('astra_id'):
            if (o.location-center).length > radius+o.dimensions.length:
                continue
            role = 'Building'
        else:
            role = o.name.split('.')[0]
            if role not in ('Ground', 'Water', 'Roads'):
                continue
        base = len(points)
        mat = o.matrix_world
        points.extend(mat@v.co for v in o.data.vertices)
        for t in o.data.loop_triangles:
            faces.append(tuple(base+j for j in t.vertices))
            tags.append(role)
    tree = BVHTree.FromPolygons(points, faces, all_triangles=True)

    def height(p):
        loc, _, i, _ = tree.ray_cast((p[0],p[1],3000), (0,0,-1))
        return (loc.z, tags[i]) if loc is not None else (0, None)

    return height


def shrubs(batch, center, size, mat, rng):
    # Irregular low-poly silhouette, several interlocking canopies per group.
    n = len(batch.points)
    m = 6
    for j, (z, radius) in enumerate(((-.84,.34),(-.29,.94),(.40,.85),(.87,.41))):
        for k in range(m):
            a = k*2*math.pi/m + j*.44
            r = radius*rng.uniform(.75,1.22)
            batch.points.append(center + size*Vector((math.cos(a)*r, math.sin(a)*r, z+rng.uniform(-.18,.18))))
            if j:
                lo = n+m*(j-1)
                i, u = lo+k, lo+(k+1)%m
                batch.add((i,u,u+m,i+m), mat)
    batch.add(tuple(n+j for j in reversed(range(m))), mat)
    batch.add(tuple(n+3*m+j for j in range(m)), mat)


def ribbon(batch, p, q, width, height, mat):
    u = q-p
    v = Vector((-u.y,u.x,0)).normalized()*width/2
    if v.length == 0:
        return
    b = Vector((0,0,height))
    start = len(batch.points)
    batch.points.extend((p-v,p+v,q+v,q-v,p-v-b,p+v-b,q+v-b,q-v-b))
    for f in ((3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)):
        batch.add(tuple(start+i for i in f), mat)


def context(scene, collection, data, center, radius=1170, seed=983, tree_limit=7000, garden_zones=()):
    """Add local ground-level context from OpenCities half-metre XY data.

    Only for matching centre and natural scale, in the eastern/northern XY convention.
    """
    center = Vector(center)
    if not math.isfinite(radius) or radius <= 0 or type(tree_limit) is not int or tree_limit < 0 or len(center) != 3:
        raise ValueError('Invalid context extent')
    rng = random.Random(seed)
    height = proximity(scene, center, radius)
    roads, plant, shore = Batch(), Batch(), Batch()
    kerb = weather('Concrete kerb', (.21,.19,.16), (.53,.5,.44), .53)
    stripe = weather('Paint', (.39,.35,.28), (.73,.69,.66), .59)
    pavement = weather('Elevated asphalt', (.045,.048,.044), (.143,.14,.14), .31)
    trees = [weather('Canopy', (.008,.019,.01), col, .78, .91, 0, .00014)
             for col in ((.062,.109,.034),(.107,.15,.038),(.035,.081,.034),(.175,.18,.095))]
    cars = [weather('Car paint', tuple(v*.69 for v in col), col, .23, .21, .42)
            for col in ((.013,.018,.024),(.53,.52,.49),(.11,.14,.15),(.51,.033,.022))]
    windscreen = weather('Windshield', (.025,.032,.034),(.072,.093,.104),.15,.18,.45)
    count = dict(decks=0, green=0, cars=0, trees=0, seawall=0, posts=0)
    offset = Vector((0,0,1))

    def near(p):
        return (p.x-center.x)**2+(p.y-center.y)**2 < radius**2

    def plant_at(p, size):
        if count['trees'] >= tree_limit:
            return
        z, kind = height(p)
        if kind != 'Ground':
            return
        # The stem touches the sampled terrain even at the waterline.
        c = Vector((p.x,p.y,z))
        plant.box(c+offset*size*.8,(1,0),.42,.42,1.9*size,pavement)
        shrubs(plant,c+offset*size*1.75,size,rng.choice(trees),rng)
        count['trees'] += 1

    def line(values):
        return [Vector((x*.5,y*.5,0)) for x,y in zip(values[::2],values[1::2])]

    def on_road(p):
        z, kind = height(p)
        return Vector((p.x,p.y,z+.04)) if kind=='Roads' else None

    # Optional inferred planting on specified empty patches, kept separate from source maps.
    for x0,y0,x1,y1 in garden_zones:
        if not all(math.isfinite(v) for v in (x0,y0,x1,y1)) or x1<=x0 or y1<=y0:
            raise ValueError('Invalid planting extent')
        for _ in range(min(tree_limit, int((x1-x0)*(y1-y0)/71))):
            x,y = rng.uniform(x0,x1),rng.uniform(y0,y1)
            edge = min(x-x0, y-y0, x1-x, y1-y)
            band = y-y0 - (y1-y0)*(.5+.1*math.sin(6.72*(x-x0)/(x1-x0)+1.4))
            if (abs(band)>6 and edge>rng.uniform(2,35) and
                    math.sin(y*.085+math.sin(x*.018))+math.sin(x*.14+math.sin(y*.056))>-.42):
                plant_at(Vector((x,y,0)),rng.uniform(2.5,6.9))
        # Narrow walking lanes that follow the DEM.
        for j in range(3):
            last = None
            for k in range(85):
                x = x0 + (x1-x0)*k/84
                y = y0+(y1-y0)*(.21+.29*j+.1*math.sin(k*.08+j*1.4))
                z,kind = height((x,y))
                if kind!='Ground':
                    last = None
                    continue
                p = Vector((x,y,z+.12))
                if last is not None:
                    ribbon(shore,last,p,3.7,.16,kerb)
                last = p
    for w, *coords in data.get('roads', []):
        if w < 4:
            continue
        path = line(coords)
        for p,q in zip(path,path[1:]):
            if not (near(p) or near(q)):
                continue
            u = q-p
            length = u.length
            if length < 1:
                continue
            u.normalize()
            v = Vector((-u.y,u.x,0))
            n = math.ceil(length/8)
            for j in range(n):
                a,b = p.lerp(q,j/n),p.lerp(q,(j+1)/n)
                for side in (-1,1):
                    d = v*side*(w/2-.28)
                    left,right = on_road(a+d),on_road(b+d)
                    if left and right:
                        ribbon(roads,left+offset*.14,right+offset*.14,.31,.21,kerb)
                    if w>6 and rng.random()<.19:
                        plant_at(a+v*side*(w/2+rng.uniform(2,7)),rng.uniform(2,4.4))
                if w>6:
                    left,right = on_road(a),on_road(a.lerp(b,.55))
                    if left and right:
                        ribbon(roads,left,right,.24,.045,stripe)
                if length/n>5 and rng.random()<.27:
                    c = on_road(a.lerp(b,.5)+v*w*rng.choice((.23,-.23)))
                    if c:
                        roads.box(c+offset*.53,u,4.3,1.76,1.04,rng.choice(cars))
                        roads.box(c+offset*1.3,u,2.4,1.66,.57,windscreen)
                        count['cars'] += 1
    for w, *coords in data.get('decks', []):
        if w < 2:
            continue
        path = [Vector((x*.5,y*.5,z*.5)) for x,y,z in zip(coords[::3],coords[1::3],coords[2::3])]
        used = False
        for p,q in zip(path,path[1:]):
            if near(p) or near(q):
                ribbon(roads,p,q,w,1.35,pavement)
                v = Vector((p.y-q.y,q.x-p.x,0)).normalized()
                for side in (-1,1):
                    shift = v*side*(w/2-.2) + offset*.69
                    ribbon(roads,p+shift,q+shift,.49,1.9,kerb)
                used = True
        count['decks'] += int(used)
    for x,y,z,angle,w in data.get('posts', []):
        p = Vector((x*.5,y*.5,z*.5))
        if not near(p):
            continue
        base, kind = height(p)
        h = p.z-base
        if kind and h>.5:
            roads.box(p-offset*h/2,(math.cos(angle),math.sin(angle)), 1.85,min(w*.6,5),h,kerb)
            count['posts'] += 1
    for coords in data.get('land', []):
        path = line(coords)
        for a,b in zip(path,path[1:]+path[:1]):
            if near(a) or near(b):
                if (a-b).length>2:
                    u = (b-a).normalized()
                    v = Vector((-u.y,u.x,0))
                    for k in range(1,math.ceil((b-a).length/11)):
                        p = a+u*11*k
                        for side in (-1,1):
                            plant_at(p+side*v*rng.uniform(8,21),rng.uniform(2.7,5.0))
                    for k in range(math.ceil((b-a).length/2.8)):
                        mid = a+u*(2.8*k)
                        shore.box(mid+offset*rng.uniform(.27,.62), u,3.1,rng.uniform(5.7,10.),rng.uniform(.7,1.7),pavement)
                ribbon(shore,a+offset*2,b+offset*2,5,2.3,kerb)
                ribbon(shore,a+offset*2.62,b+offset*2.62,.48,.73,stripe)
                count['seawall'] += 1

    # Scanline fill avoids a dependency on GIS libraries in Blender.
    for coords in data.get('green', []):
        poly = line(coords)
        if not any(map(near,poly)):
            continue
        count['green'] += 1
        step = rng.uniform(5.5,9)
        y = max(center.y-radius, min(p.y for p in poly)) + step/2
        end = min(center.y+radius, max(p.y for p in poly))
        while y < end and count['trees'] < tree_limit:
            xs = sorted(a.x+(y-a.y)*(b.x-a.x)/(b.y-a.y)
                        for a,b in zip(poly,poly[1:]+poly[:1]) if (a.y<=y<b.y or b.y<=y<a.y))
            for x1,x2 in zip(xs[::2],xs[1::2]):
                x = max(x1, center.x-radius) + rng.random()*step
                while x < min(x2,center.x+radius) and count['trees'] < tree_limit:
                    xy = Vector((x,y+rng.uniform(-.38,.38)*step,0))
                    if near(xy):
                        plant_at(xy,rng.uniform(1.8,5.6))
                    x += step*rng.uniform(.7,1.2)
            y += step
    for batch,name in ((roads,'Street details'),(plant,'Canopies'),(shore,'Tidewall')):
        batch.link(collection,name)
    return count


def backdrop(collection, folder, tile_ids, longitude, latitude, zoom=11):
    """Distant relief only. Mapzen Terrarium RGB, entirely outside urban detail."""
    import numpy as np
    material = weather('Hillside',(.019,.031,.012),(.118,.155,.057),.065,.92,0,.000265)
    union = {}
    resolution = 2**zoom
    for i, j in tile_ids:
        path = folder / f'{i}-{j}.png'
        if not path.is_file():
            raise ValueError('Missing terrain tile '+path.name)
        img = bpy.data.images.load(str(path), check_existing=False)
        try:
            if tuple(img.size) != (256,256):
                raise ValueError('Expected 256 × 256 Terrarium tiles')
            img.colorspace_settings.name = 'Non-Color'
            a = np.empty(256*256*4, np.float32)
            img.pixels.foreach_get(a)
            rgb = np.rint(a.reshape(256,256,4)[::-1,:,:3]*255)
            heights = rgb @ np.array([256.,1.,1./256.]) - 32768.
            # Some coast tiles contain isolated +/-2 km spikes. Apply only
            # to distant display geometry, never change the original DEM.
            pads = np.pad(heights, 1, mode='edge')
            median = np.median(np.stack([pads[jj:jj+256,ii:ii+256]
                                         for jj in range(3) for ii in range(3)]),axis=0)
            heights = np.where(np.abs(heights-median)>80.,median,heights)
        finally:
            bpy.data.images.remove(img)
        for v in range(256):
            gy = j*256+v
            deg = math.degrees(math.atan(math.sinh(math.pi*(1-2*(gy+.5)/256/resolution))))
            north = (deg-latitude)*111320
            if not -12100 < north < 17900:
                continue
            for u in range(256):
                gx = i*256+u
                east = ((gx+.5)/256/resolution*360-180-longitude)*111320*math.cos(math.radians(latitude))
                d = max(abs(east),abs(north))
                if 3800 < d < 17900:
                    elevation = float(heights[v,u])
                    # Sink the near edge under the existing DEM. Keep distant sea below the original.
                    blend = min(1,(d-3800)/1550)
                    union[gx,gy] = (east,north,max(-2,elevation)*blend-8*(1-blend))
    geom = Batch()
    ix = {k:i for i,k in enumerate(union)}
    geom.points.extend(union.values())
    for x,y in union:
        if (x+1,y) in ix and (x,y+1) in ix and (x+1,y+1) in ix:
            geom.add((ix[x,y],ix[x,y+1],ix[x+1,y+1],ix[x+1,y]), material)
    if not geom.faces:
        raise ValueError('DEM has no faces in the elevation window')
    o = geom.link(collection,'Terrarium · beyond the city')
    o.data.polygons.foreach_set('use_smooth',[True]*len(geom.faces))
    return len(geom.faces)


def ferries(collection, berth_list):
    """Small inferred distant vessels at nominated clear open-water positions."""
    batch = Batch()
    white = weather('Enamel', (.69,.69,.65), (.9,.93,.94), .2, .27)
    red = weather('Antifouling', (.24,.022,.015), (.38,.044,.025), .3)
    bridge = weather('Bridge glazing', (.031,.055,.067), (.046,.08,.13), .3, .15, .54)
    for x,y,bearing,size in berth_list:
        if size <= 0 or not all(map(math.isfinite, (x,y,bearing,size))):
            raise ValueError('Invalid vessel location or scale')
        c = Vector((x,y,.04))
        d = Vector((math.cos(bearing),math.sin(bearing),0))
        s = Vector((-d.y,d.x,0))
        h = Vector((0,0,1))

        def p(i,j,k):
            return c+size*(i*d+j*s+k*h)
        n = len(batch.points)
        for level,scale in ((0,.86),(1.25,1),(2.25,1)):
            for i,j in ((-10,-2.85),(4,-3.),(8,-2.1),(10,0),(8,2.1),(4,3.),(-10,2.85)):
                batch.points.append(p(i*scale,j*scale,level))
        for i in range(7):
            j = (i+1)%7
            for base,mat in ((n,red),(n+7,white)):
                batch.add((base+i,base+j,base+j+7,base+i+7),mat)
        batch.add(tuple(n+14+i for i in range(7)),white)
        batch.box(p(-.7,0,3.05),d,size*14,size*5.3,size*1.65,bridge)
        batch.box(p(-.65,0,4.),d,size*14.45,size*5.35,size*.46,white)
        batch.box(p(2,0,4.9),d,size*5,size*4.8,size*1.35,bridge)
        batch.box(p(2,0,5.68),d,size*5.5,size*5.2,size*.31,white)
        batch.box(p(0,0,6.8),d,size*.25,size*.25,size*2.4,white)
        for i in (-7,-3,1,5):
            batch.box(p(i,0,3),d,.27*size,5.42*size,1.9*size,white)
    batch.link(collection,'Harbour craft · illustrative')
    return len(berth_list)


def lobby(collection, tower, seating=32, transition=115):
    """Photo-guided, inferred splay at the foot of the segmented tower."""
    if not math.isfinite(seating) or not math.isfinite(transition) or seating>=transition:
        raise ValueError('Tower lobby levels must ascend')
    fins = weather('Edge fins',(.38,.45,.48),(.67,.71,.73),.41,.27,.62,.000115)
    dark = weather('Service louvre',(.022,.041,.056),(.036,.06,.073),.41,.41,.33,.000115)
    panel = facade('Flared glazing',(.15,.17,.24),(.192,.421,.526),(.237,.47,.64),2.4,4.2,.035,True)
    batch = Batch()
    for f in tower.data.polygons:
        if len(f.vertices)!=4 or abs(f.normal.z)>.001:
            continue
        pts = sorted((tower.matrix_world@tower.data.vertices[i].co for i in f.vertices),key=lambda v:v.z)
        if not pts[0].z<transition<pts[-1].z or (pts[0]-pts[1]).length<25:
            continue
        u = (pts[1]-pts[0]).normalized()
        n = tower.matrix_world.to_3x3() @ f.normal
        middle = (pts[0]+pts[1])*.5
        pairs = []
        for j in range(25):
            t = j/24
            center = Vector((middle.x,middle.y,transition*(1-t)+seating*t)) + n*(.45+1.89*t+10*t**5)
            half = .5*(pts[1]-pts[0]).length - 8*t**2
            pairs.append((center-u*half,center+u*half))
            if j==0:
                continue
            a,b = pairs[-2]
            c,d = pairs[-1]
            i = len(batch.points)
            batch.points.extend((a,b,d,c))
            face = (i,i+1,i+2,i+3)
            batch.add(face if (b-a).cross(d-a).dot(n)>0 else face[::-1], panel)
            for fraction in (0,.166,.333,.5,.667,.834,1):
                lo,hi = c.lerp(d,fraction),a.lerp(b,fraction)
                batch.box((hi+lo)/2+n*.07,u,.16,.26,(hi-lo).length,fins)
            batch.box((a+b)*.5+n*.13,u,half*2,.36,.28,fins)
            if j in (17,18,19,20):
                batch.box((a+b)*.5+n*.36,u,half*1.7,.47,1.32,dark)
    if not batch.faces:
        raise ValueError('Expected a broad elevation crossing the lobby transition')
    batch.link(collection,'Tower foot · estimated profile')
    return len(batch.faces)
