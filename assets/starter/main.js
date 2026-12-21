import * as T from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import site from './site.json';
import { footprintShape } from './footprint.js';

const $ = id => document.getElementById(id);
document.title = $('title').textContent = site.title;
const unit = site.unit === 'm' ? '米' : '模型单位';
$('unit').textContent = unit + '　/　拖动旋转，滚轮或双指缩放';
const canvas = $('view');
const gl = canvas.getContext('webgl2', { antialias: true });
if (!gl) {
  $('title').textContent = '请使用支持 WebGL 2 的浏览器打开模型';
  throw new Error('WebGL 2 unavailable');
}
const renderer = new T.WebGLRenderer({ canvas, context: gl });
renderer.setClearColor(0xf1f3ef);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = T.PCFSoftShadowMap;
// 几何和光源固定，旋转、缩放和点选时可复用阴影。
renderer.shadowMap.autoUpdate = false;
renderer.shadowMap.needsUpdate = true;
const scene = new T.Scene();
const model = new T.Group();
scene.add(model);

// 先用双精度平移，再写入 GPU 顶点数组。东为 +X，南为 +Z。
const bounds = new T.Box2();
for (const p of site.boundary) for (const [x,z] of p.outer) bounds.expandByPoint({x,y:z});
const center = bounds.getCenter(new T.Vector2());
const size = bounds.getSize(new T.Vector2());
let span = Math.max(size.x, size.y);
for (const item of [...site.trees, ...site.buildings]) span = Math.max(span, item.height);
const scale = 100 / span;
const X = x => (x - center.x) * scale;
const Z = z => (z - center.y) * scale;
const paint = color => new T.MeshStandardMaterial({ color });
function volume(p, material, bottom, top = bottom) {
  const shape = footprintShape(p, X, Z);
  const geometry = top > bottom
    ? new T.ExtrudeGeometry(shape, { depth:top - bottom, bevelEnabled:false })
    : new T.ShapeGeometry(shape);
  const mesh = new T.Mesh(geometry, material);
  mesh.rotation.x = -Math.PI / 2;
  mesh.position.y = bottom;
  mesh.receiveShadow = true;
  model.add(mesh);
  return mesh;
}

const land = [paint(0xc3d3ac), paint(0xd4cdbd)];
const water = paint(0x75bfc1), path = paint(0xede3ce);
for (const p of site.boundary) volume(p, land, -1.6, 0);
for (const p of site.water) volume(p, water, .012);
for (const p of site.roads) volume(p, path, .024);

const buildings = [];
const white = paint(0xfffcf5), active = paint(0xf4b273);
const pick = $('pick');
for (const b of site.buildings) {
  pick.add(new Option(b.name, b.id));
  const lift = (b.clearance ?? 0) * scale;
  function block(p, low, high) {
    const mesh = volume(p, white, low, high);
    mesh.castShadow = true;
    mesh.userData.building = b;
    buildings.push(mesh);
  }
  for (const base of b.base ?? []) block(base, 0, lift);
  block(b, lift, b.height * scale);
}

// 树干、树冠各用一次实例化绘制。
function grove(geometry, color, radius, height, mid) {
  if (!site.trees.length) return;
  const mesh = new T.InstancedMesh(geometry, paint(color), site.trees.length);
  const obj = new T.Object3D();
  site.trees.forEach((tree,i) => {
    const h = tree.height * scale;
    obj.position.set(X(tree.x), h * mid, Z(tree.z));
    obj.scale.set(h * radius, h * height, h * radius);
    obj.rotation.y = i * 2.4;
    obj.updateMatrix();
    mesh.setMatrixAt(i, obj.matrix);
  });
  mesh.castShadow = mesh.receiveShadow = true;
  model.add(mesh);
}
grove(new T.CylinderGeometry(.7,1,1,7), 0x937759, .045, .45, .225);
grove(new T.IcosahedronGeometry(1,1), 0x659775, .295, .36, .64);

const sun = new T.DirectionalLight(0xfff3d9, 2.25);
sun.position.set(-92,147,72);
sun.castShadow = true;
sun.shadow.mapSize.set(2048,2048);
Object.assign(sun.shadow.camera, { left:-105, right:105, top:105, bottom:-105, near:1, far:310 });
sun.shadow.camera.updateProjectionMatrix();
sun.shadow.normalBias = .035;
sun.shadow.bias = -.00018;
scene.add(sun, new T.HemisphereLight(0xf6fdff, 0xe3ded7, 1.96));

const camera = new T.OrthographicCamera(-1,1,1,-1,.1,500);
const controls = new OrbitControls(camera, canvas);
controls.maxPolarAngle = Math.PI * .48;
controls.minZoom = .35;
controls.maxZoom = 35;
controls.screenSpacePanning = false;
const render = () => renderer.render(scene, camera);
const box = new T.Box3().setFromObject(model);
function fit() {
  camera.updateMatrixWorld();
  const extent = box.clone().applyMatrix4(camera.matrixWorldInverse).getSize(new T.Vector3());
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const px = Math.max(extent.x / (w * .9), extent.y / (h * .71));
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.setSize(w,h,false);
  camera.right = w * px / 2;
  camera.left = -camera.right;
  camera.top = h * px / 2;
  camera.bottom = -camera.top;
  camera.updateProjectionMatrix();
  render();
}
function frame(top) {
  box.getCenter(controls.target);
  camera.position.set(...(top ? [0,1,.00001] : [ .52,1.22,1.1 ]))
    .setLength(215).add(controls.target);
  camera.zoom = 1;
  controls.update();
  fit();
}
frame(false);
controls.addEventListener('change', render);
window.addEventListener('resize', fit);
$('top').onclick = () => frame(true);
$('reset').onclick = () => { select(); frame(false); };

const sources = new Map(site.sources.map(s => [s.id, s.ref]));
function select(b) {
  for (const mesh of buildings) mesh.material = mesh.userData.building === b ? active : white;
  pick.value = b?.id ?? '';
  $('evidence').hidden = !b;
  if (b) {
    $('level').textContent = b.level + '　/　高 ' + b.height + ' ' + unit;
    $('name').textContent = b.name;
    $('note').textContent = b.note;
    $('sources').textContent = b.sourceIds.map(id => sources.get(id) ?? id).join('\n') || '暂无来源';
  }
  render();
}
pick.onchange = () => select(site.buildings.find(b => b.id === pick.value));
const ray = new T.Raycaster();
let down;
canvas.addEventListener('pointerdown', e => { down = e.isPrimary && e.button === 0 ? e : null; });
canvas.addEventListener('pointerup', e => {
  if (!down || Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) > 5) return;
  const r = canvas.getBoundingClientRect();
  ray.setFromCamera({ x:2*(e.clientX-r.left)/r.width-1, y:1-2*(e.clientY-r.top)/r.height }, camera);
  select(ray.intersectObjects(buildings, false)[0]?.object.userData.building);
});
document.body.dataset.ready = '1';
