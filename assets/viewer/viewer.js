import * as T from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
const status=document.querySelector('output');
async function run(){
 const renderer=new T.WebGLRenderer({antialias:true});
 document.body.appendChild(renderer.domElement);
 renderer.setPixelRatio(Math.min(2,devicePixelRatio));
 renderer.toneMapping=T.ACESFilmicToneMapping;
 const scene=new T.Scene(),camera=new T.PerspectiveCamera(38,1,.01,1000);
 scene.background=new T.Color(0xe8ecee);
 const room=new RoomEnvironment(),gen=new T.PMREMGenerator(renderer);
 scene.environment=gen.fromScene(room,.04).texture;room.dispose();gen.dispose();
 const ctrl=new OrbitControls(camera,renderer.domElement);
 const raw=atob(document.querySelector('#model').textContent);
 const gltf=await new GLTFLoader().parseAsync(Uint8Array.from(raw,c=>c.charCodeAt(0)).buffer,'');
 scene.add(gltf.scene);
 const subject=FOCUS?gltf.scene.getObjectByName(FOCUS):gltf.scene;
 if(!subject) throw Error('找不到指定的取景对象');
 const bounds=new T.Box3().setFromObject(subject,true).getBoundingSphere(new T.Sphere());
 if(!(bounds.radius>0))throw Error("空模型");
 const draw=()=>renderer.render(scene,camera);
 function reset(){
   const r=bounds.radius;
   camera.near=r/1000;camera.far=100*r;
   camera.position.set(1,.7,1.3).setLength(1.1*r/Math.sin(Math.atan(Math.tan(camera.fov*Math.PI/360)*Math.min(1,camera.aspect)))).add(bounds.center);
   ctrl.target.copy(bounds.center);ctrl.maxDistance=r*40;ctrl.minDistance=r*.025;
   camera.updateProjectionMatrix();ctrl.update();draw();
 }
 function resize(){renderer.setSize(innerWidth,innerHeight);camera.aspect=innerWidth/innerHeight;camera.updateProjectionMatrix();draw()}
 window.addEventListener('resize',resize);ctrl.addEventListener('change',draw);
 resize();reset();document.querySelector('#reset').onclick=reset;
 const ui=name=>document.getElementById(name);
 const mixer=new T.AnimationMixer(gltf.scene);
 const clips=gltf.animations.filter(c=>c.duration>0);
 const targets=[];
 gltf.scene.traverse(obj=>{
   for(const [name,index] of Object.entries(obj.morphTargetDictionary||{})){
     const label=(obj.name||obj.parent?.name||'网格')+' · '+name;
     ui('morph').add(new Option(label,targets.length));
     targets.push({weights:obj.morphTargetInfluences,index});
   }
 });
 let playing=false,last=0,id=0,action;
 function updateUI(){
   if(action){
     ui('seek').value=action.time/action.getClip().duration;
     ui('time').textContent=action.time.toFixed(2)+' s';
   }
   if(targets.length){
     const {weights,index}=targets[ui('morph').selectedIndex];
     const value=weights[index];
     ui('weight').min=Math.min(0,value);
     ui('weight').max=Math.max(1,value);
     ui('weight').value=value;
     ui('percent').textContent=Math.round(value*100)+'%';
   }
 }
 function tick(now){
   const dt=Math.min(.1,(now-last)/1000);last=now;
   if(playing){mixer.update(dt);updateUI()}
   ctrl.update(dt);draw();id=requestAnimationFrame(tick);
 }
 function sync(){
   cancelAnimationFrame(id);
   ui('play').textContent=playing?'暂停动画':'播放动画';
   if(playing||ctrl.autoRotate){last=performance.now();id=requestAnimationFrame(tick)}
 }
 ui('rotate').onclick=e=>{
   ctrl.autoRotate=!ctrl.autoRotate;
   e.target.textContent=ctrl.autoRotate?'停止旋转':'旋转';sync();
 };
 if(clips.length){
   ui('animation').hidden=ui('play').hidden=false;
   clips.forEach((clip,i)=>ui('clip').add(new Option(clip.name||('动作 '+(i+1)),i)));
   ui('clip').onchange=()=>{
     mixer.stopAllAction();
     action=mixer.clipAction(clips[ui('clip').selectedIndex]).reset().play();
     mixer.update(0);updateUI();draw();
   };
   ui('clip').onchange();
   ui('seek').oninput=()=>{
     playing=false;sync();
     action.time=+ui('seek').value*action.getClip().duration;
     mixer.update(0);updateUI();draw();
   };
   ui('play').onclick=()=>{playing=!playing;sync()};
 }
 if(targets.length){
   ui('expressions').hidden=false;
   ui('morph').onchange=updateUI;
   ui('weight').oninput=()=>{
     playing=false;sync();
     const {weights,index}=targets[ui('morph').selectedIndex];
     weights[index]=+ui('weight').value;
     updateUI();draw();
   };
   updateUI();
 }
 status.textContent='拖动旋转 · 滚轮或双指缩放';document.body.dataset.ready='1';
}
run().catch(e=>{status.textContent='请检查 WebGL 2 和模型资源 · '+e.message;console.error(e)});
