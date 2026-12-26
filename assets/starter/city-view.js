import * as T from 'three';
import { cityMaterial, levels, meshFor, surface } from './city-mesh.js';

const $=id=>document.getElementById(id);
const {city,plan,chunks,count,streaming,visualShore}=JSON.parse($('payload').textContent);
$('payload').remove();
const steps=plan.steps, last=steps.length-1, index=new Map(city.tiles.map(t=>[t.id,t]));
$('name').textContent=document.title=city.title;
$('seek').max=last;
$('notes').textContent='沿选定路线巡检。建筑高度依据 '+JSON.stringify(city.heightMethods)+
  '。窗格、颜色、光照为程序示意。检查眼点与建筑及已知地面碰撞。分块预算为估算，缓冲区字节不含贴图、阴影和运行时开销。';
if(visualShore) $('notes').textContent+=' 本场景应用了近岸高程视觉修正，修正后地形不可用于测绘。';
const refs=new Map();
for(const s of city.sources) {
  refs.set(s.id,s.name||s.ref);
  const line=document.createElement('div');
  line.textContent=[s.name,s.ref,s.license].filter(Boolean).join(' · ');
  $('sources').append(line);
}
const links=new Set();
for(const s of city.sources) {
  if(!/^https?:\/\//i.test(s.ref) || links.has(s.ref)) continue;
  links.add(s.ref);
  const a=document.createElement('a');
  a.href=s.ref; a.rel='noreferrer'; a.target='_blank'; a.textContent=s.name==='shapeSource'?'地标来源 '+links.size:s.name||s.id;
  $('credits').append(a);
}
if(city.sources.some(s=>s.license?.includes('ODbL'))) {
  const a=document.createElement('a');
  a.href='https://opendatacommons.org/licenses/odbl/1-0/';
  a.target='_blank'; a.rel='noreferrer'; a.textContent='地图衍生数据 · ODbL 1.0';
  $('credits').append(a);
}
const canvas=$('view'), renderer=new T.WebGLRenderer({canvas,logarithmicDepthBuffer:true,antialias:true,powerPreference:'high-performance'});
const scene=new T.Scene(), camera=new T.PerspectiveCamera(48,plan.aspect,.18,plan.far);
const air=new T.Color('#d7e2e6');
const ramp=document.createElement('canvas');
ramp.width=2; ramp.height=512;
const ctx=ramp.getContext('2d'), gradient=ctx.createLinearGradient(0,0,0,512);
gradient.addColorStop(0,'#81acc8');
gradient.addColorStop(.41,'#e3e8e5');
gradient.addColorStop(1,'#d7e2e6');
ctx.fillStyle=gradient; ctx.fillRect(0,0,2,512);
scene.background=new T.CanvasTexture(ramp);
scene.background.colorSpace=T.SRGBColorSpace;
scene.fog=new T.FogExp2(air,1.05/plan.far);
const sky=new T.HemisphereLight(0xf3faff,0x9cabc6,1.63);
const sun=new T.DirectionalLight(0xffe5c3,2.61);
scene.add(sky,sun,sun.target);
renderer.shadowMap.enabled=true;
renderer.shadowMap.type=T.PCFSoftShadowMap;
renderer.shadowMap.autoUpdate=false;
sun.castShadow=true;
const span=Math.min(810,plan.far*.39);
sun.shadow.mapSize.set(1536,1536);
Object.assign(sun.shadow.camera,{left:-span,right:span,top:span,bottom:-span,near:1,far:6*span});
sun.shadow.camera.updateProjectionMatrix();
sun.shadow.bias=-.00025;
sun.shadow.normalBias=span*.00042;
const material=cityMaterial(), palette=levels.map(color=>new T.MeshBasicMaterial({color,side:T.DoubleSide}));
const ground=surface(city.terrain,city.boundary,material);
ground.castShadow=false; scene.add(ground);
const resident=new Map(), key=a=>a.id+':'+a.lod;
let current=0, wanted=0, busy=false, playing=false, debug=false, failure=false;
function resize() {
  const w=$('stage').clientWidth;
  renderer.setPixelRatio(Math.min(devicePixelRatio,1.6,2048/w));
  renderer.setSize(w,Math.round(w/plan.aspect),false);
  if(resident.size) renderer.render(scene,camera);
}
resize();
window.addEventListener('resize',resize);
function position(i,t=0) {
  const a=steps[i], b=steps[Math.min(last,i+1)];
  const tween=k=>new T.Vector3(...a[k]).lerp(new T.Vector3(...b[k]),t);
  camera.position.copy(tween('eye')); camera.lookAt(tween('target'));
  camera.fov=T.MathUtils.lerp(a.fov,b.fov,t);
  camera.updateProjectionMatrix();
}
async function readTile(id) {
  if(!streaming) return JSON.parse(chunks[id]);
  const r=await fetch('./tiles/'+id+'.json');
  if(!r.ok) throw new Error('读取分块失败 '+id);
  const buf=await r.arrayBuffer();
  if(!crypto.subtle) throw new Error('流式模式需要 HTTPS 或 localhost');
  const sum=new Uint8Array(await crypto.subtle.digest('SHA-256',buf));
  if(Array.from(sum,x=>x.toString(16).padStart(2,'0')).join('')!==index.get(id).sha256)
    throw new Error('分块校验失败 '+id);
  return JSON.parse(new TextDecoder().decode(buf));
}
async function prepare(step) {
  const needed=[...step.visible,...step.prefetch], visible=new Set(step.visible.map(key));
  const keep=new Set(needed.map(key));
  for (const [k,m] of resident) if(!keep.has(k)) {
    scene.remove(m); m.geometry.dispose(); resident.delete(k);
  }
  // Bounded concurrency. A tile with a different LOD is its own disposable GPU resource.
  const todo=needed.filter(e=>!resident.has(key(e)));
  async function worker() {
    while(todo.length) {
      const e=todo.shift(), data=await readTile(e.id);
      if(data.id!==e.id) throw new Error('错配分块 '+e.id);
      const m=meshFor(data,e.lod,material,city.terrain);
      m.userData.lod=e.lod;
      m.visible=false;
      resident.set(key(e),m); scene.add(m);
    }
  }
  await Promise.all(Array.from({length:6},worker));
  let buffers=ground.geometry.index.array.byteLength, triangles=ground.geometry.index.count/3;
  for(const a of Object.values(ground.geometry.attributes)) buffers+=a.array.byteLength;
  for(const [k,m] of resident) {
    m.visible=visible.has(k);
    m.material=debug?palette[m.userData.lod]:material;
    buffers+=m.geometry.index.array.byteLength;
    for(const a of Object.values(m.geometry.attributes)) buffers+=a.array.byteLength;
    triangles+=m.geometry.index.count/3;
  }
  if(buffers>plan.memoryMiB*1048576 || triangles>plan.triangles)
    throw new Error('实际几何缓冲或三角形数量超出预算，请重新规划');
  return {buffers,triangles};
}

const waitFrame=()=>new Promise(resolve=>requestAnimationFrame(resolve));
async function show(n) {
  wanted=Math.max(0,Math.min(last,n));
  if(busy || failure) return;
  busy=true; document.body.dataset.ready='0';
  try {
    do {
      current=wanted;
      const s=steps[current], {buffers,triangles}=await prepare(s);
      position(current);
      sun.target.position.set(...s.target);
      sun.position.copy(sun.target.position).add(new T.Vector3(-1.75,1.85,.85).multiplyScalar(span));
      renderer.shadowMap.needsUpdate=true;
      renderer.render(scene,camera);
      $('load').hidden=true;
      $('seek').value=current;
      $('time').textContent=s.time.toFixed(2)+' s / '+steps[last].time.toFixed(1)+' s';
      $('stats').textContent='可见 '+s.visible.length+' / '+count+' 块　预载 '+s.prefetch.length+' 组';
      $('budget').textContent='几何缓冲 '+(buffers/1048576).toFixed(2)+' MiB　'+triangles.toLocaleString()+' 三角形';
      const collision=plan.summary.collisions.find(c=>c.step===current);
      $('hint').textContent=collision?'碰撞警告 · '+collision.id:
        debug?'远 → 近　灰蓝 / 蓝 / 绿 / 金 / 橙':'点击建筑查看来源　·　← → 逐步检查';
      document.body.dataset.step=current;
      document.body.dataset.resident=resident.size;
      document.body.dataset.bytes=buffers;
      document.body.dataset.triangles=triangles;
    } while(current!==wanted);
    document.body.dataset.ready='1';
  } catch(e) {
    failure=true; stop();
    $('load').hidden=false;
    $('load').textContent=String(e);
    console.error(e);
  } finally { busy=false; }
}
function stop() { playing=false; $('play').textContent='播放'; }
function seek(n) { stop(); $('pick').hidden=true; return show(n); }
$('back').onclick=()=>seek(wanted-1);
$('next').onclick=()=>seek(wanted+1);
$('seek').oninput=e=>seek(Number(e.target.value));
$('mode').onclick=()=>{
  debug=!debug; $('mode').textContent=debug?'恢复材质':'细节分级';
  seek(wanted);
};
window.addEventListener('keydown',e=>{
  if(e.target.tagName==='INPUT') return;
  if(e.key==='ArrowLeft') seek(wanted-1);
  if(e.key==='ArrowRight') seek(wanted+1);
});
$('play').onclick=async()=>{
  if(playing) return stop();
  if(busy || failure) return;
  if(current===last) await show(0);
  playing=true; $('play').textContent='暂停'; $('pick').hidden=true;
  while(playing && current<last) {
    const start=performance.now(), interval=(steps[current+1].time-steps[current].time)*1000;
    for(let t=0;t<1 && playing;) {
      const now=await waitFrame();
      if(!playing) break;
      t=Math.min(1,(now-start)/interval);
      position(current,t); renderer.render(scene,camera);
    }
    if(playing) await show(current+1);
  }
  stop();
};
$('pick').onclick=()=>{$('pick').hidden=true;};
canvas.addEventListener('click',e=>{
  if(busy) return;
  stop();
  const p=canvas.getBoundingClientRect(), ray=new T.Raycaster();
  ray.setFromCamera({x:2*(e.clientX-p.left)/p.width-1,y:1-2*(e.clientY-p.top)/p.height},camera);
  const hit=ray.intersectObjects([...resident.values()].filter(m=>m.visible),false)[0];
  const f=hit?.object.userData.features.find(a=>a.start<=hit.faceIndex && hit.faceIndex<a.end);
  $('pick').hidden=!f;
  if(f) $('pick').textContent=[f.name+' · '+f.id, f.height.toFixed(1)+' m　'+f.level+'　'+(f.method||''),
    f.note,...f.sourceIds.map(id=>refs.get(id))].join('\n');
});
show(0);
