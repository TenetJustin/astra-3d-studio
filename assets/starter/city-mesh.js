// All features in a tile share indexed buffers and a material. No external textures.
import * as T from 'three';

export const levels = ['#8c9fba','#4b9fba','#75cca4','#fec36d','#f07854'];
const palette = ['#d9caba','#c8b497','#e6dfd2','#a1b2b9','#e2d3be','#c2cbc9','#c09e82'];

export function ground(grid, x, z) {
  if (!grid) return 0;
  const {x0,z0,cols,rows,values,step} = grid;
  const u=(x-x0)/step, v=(z-z0)/step;
  if (u<0 || v<0 || u>cols-1 || v>rows-1) return 0;
  const i=Math.min(cols-2,Math.floor(u)), j=Math.min(rows-2,Math.floor(v));
  const k=j*cols+i, a=u-i,b=v-j;
  return a+b<=1 ? values[k]*(1-a-b)+values[k+1]*a+values[k+cols]*b
    :values[k+cols+1]*(a+b-1)+values[k+cols]*(1-a)+values[k+1]*(1-b);
}

export function surface(grid, boundary, material) {
  if (!grid) return meshFor({buildings:[],roads:[],water:[],trees:[]},0,material,null,boundary);
  const {cols,rows,x0,z0,step,values}=grid;
  const g=new T.PlaneGeometry((cols-1)*step,(rows-1)*step,cols-1,rows-1);
  g.rotateX(-Math.PI/2);
  const color=new T.Color('#81977a'), colors=[];
  values.forEach((v,i)=>{
    g.attributes.position.setXYZ(i,x0+(i%cols)*step,v,z0+Math.floor(i/cols)*step);
    colors.push(...color.toArray());
  });
  g.computeVertexNormals();
  g.setAttribute('color',new T.Float32BufferAttribute(colors,3));
  g.setAttribute('pane',new T.Float32BufferAttribute(new Float32Array(values.length*3),3));
  const mesh=new T.Mesh(g,material);
  mesh.receiveShadow=true;
  return mesh;
}

export function cityMaterial() {
  const mat=new T.MeshLambertMaterial({vertexColors:true,side:T.DoubleSide});
  mat.onBeforeCompile = shader=>{
    shader.vertexShader = 'attribute vec3 pane; varying vec3 vPane; varying vec3 vLoc;\n'+
      shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\nvPane=pane; vLoc=position;');
    shader.fragmentShader = 'varying vec3 vPane; varying vec3 vLoc;\n'+shader.fragmentShader.replace(
      '#include <color_fragment>', `#include <color_fragment>
      if (vPane.z>0.5) {
        vec2 cell=fract(vPane.xy);
        vec2 dist=min(cell,1.0-cell);
        vec2 aa=max(fwidth(vPane.xy),vec2(.002));
        vec2 seam=smoothstep(vec2(.09,.14)-aa,vec2(.09,.14)+aa,dist);
        float mask=seam.x*seam.y;
        float farFade=1.0-smoothstep(.32,1.35,max(aa.x,aa.y));
        float tint=fract(sin(dot(floor(vPane.xy),vec2(33.3,73.5)))*233.7);
        vec3 glass=mix(vec3(.045,.104,.146),vec3(.31,.49,.58),clamp(vLoc.y/330.0,0.,1.));
        glass*=1.0+farFade*(.45*tint-.23);
        if(vPane.z>2.5) glass*=1.-.4*(1.-smoothstep(.00,.035+aa.x,abs(cell.x-.5)))*farFade;
        diffuseColor.rgb=mix(diffuseColor.rgb,glass,mix(.56,mask,farFade));
      } else if(vPane.z<-.5) {
        float ripples=sin(vLoc.z*.78+sin(vLoc.x*.15))*sin(vLoc.z*1.6+vLoc.x*.24);
        float soft=.6*sin(vLoc.x*.013+sin(vLoc.z*.027))*cos(vLoc.z*.019+vLoc.x*.007)
          + .4*sin(vLoc.z*.043+sin(vLoc.x*.06));
        diffuseColor.rgb=mix(vec3(.034,.195,.24),vec3(.19,.38,.42),.5+.13*soft+.02*ripples);
        diffuseColor.rgb+=vec3(.016,.045,.041)*ripples*(1.-smoothstep(.35,2.,fwidth(vLoc.z)));
      }`);
  };
  return mat;
}

export function meshFor(data,lod,material,grid,land=[]) {
  const pos=[], rgb=[], pane=[], indices=[], features=[];
  function vertex(x,y,z,c,u=0,v=0,s=0) {
    pos.push(x,y,z); rgb.push(c.r,c.g,c.b); pane.push(u,v,s);
  }
  function flat(p,y,color,kind=0,drape=false) {
    const shape = ring => ring.map(a=>new T.Vector2(...a));
    const triangles=T.ShapeUtils.triangulateShape(shape(p.outer),p.holes.map(shape));
    const n=pos.length/3;
    for(const ring of [p.outer,...p.holes]) for(const [x,z] of ring)
      vertex(x,y+(drape?ground(grid,x,z):0),z,color,0,0,kind);
    for(const [i,j,k] of triangles) indices.push(n+i,n+k,n+j);
  }
  function wall(a,b,y,h,c,cols=0,floors=0,detail=0) {
    const n=pos.length/3;
    vertex(a[0],y,a[1],c,0,0,detail); vertex(b[0],y,b[1],c,cols,0,detail);
    vertex(b[0],h,b[1],c,cols,floors,detail); vertex(a[0],h,a[1],c,0,floors,detail);
    indices.push(n,n+1,n+2,n,n+2,n+3);
  }
  function volume(p,y,h,paint,detail,b,base=false) {
    flat(p,h,paint.clone().multiplyScalar(.88));
    if(y>0 && !base) flat(p,y,paint.clone().multiplyScalar(.56));
    const floors=base?0:Math.max(1, (p===b && b.floors)||Math.round((h-y)/3.25));
    const glazing=detail>=1 && h-y>2.4 && !base;
    for (const ring of [p.outer,...p.holes]) {
      const winding=T.ShapeUtils.isClockWise(ring.map(a=>new T.Vector2(...a)))?-1:1;
      for(let i=0;i<ring.length;i++) {
        const a=ring[i], q=ring[(i+1)%ring.length], dx=q[0]-a[0], dz=q[1]-a[1];
        const len=Math.hypot(dx,dz), cols=Math.max(1,Math.floor(len/(b.facade?.bay||3.5)));
        const windows=glazing && len>=2;
        wall(a,q,y,h,paint,cols,floors,windows?detail:0);
        if(!windows || detail<2 || ring!==p.outer) continue;
        const trim=paint.clone().multiplyScalar(.72);
        const shift=(u,d)=>[a[0]+dx*u+dz/len*d*winding,a[1]+dz*u-dx/len*d*winding];
        for(let f=1;f<=floors;f++) {
          const top=y+(h-y)*f/floors;
          wall(shift(0,.05),shift(1,.05),top-.16,top,trim);
          if(detail<3) continue;
          for(let k=0;k<cols;k++) {
            const u=k/cols, v=(k+1)/cols;
            wall(shift(u,.06),shift(u+.045/cols,.06),top-(h-y)/floors,top,trim);
            if(detail<4 || !b.facade?.balconies || f===floors) continue;
            const l=u+.06/cols,r=v-.06/cols;
            flat({outer:[shift(l,0),shift(r,0),shift(r,.94),shift(l,.94)],holes:[]},top,trim);
            wall(shift(l,.94),shift(r,.94),top-.12,top+.14,trim);
            wall(shift(l,.94),shift(r,.94),top+.16,top+.99,new T.Color('#687e85'));
          }
        }
      }
    }
  }
  for(const p of land) flat(p,-.03,new T.Color('#9daf8e'));
  for(const p of data.water) flat(p,(p.elevation??0)+.025,new T.Color('#4f939d'),-1,p.elevation==null);
  for(const p of data.roads) flat(p,.054,new T.Color('#94928d'),0,true);
  for(const t of data.trees) {
    const {x,z,height:h}=t,y=ground(grid,x,z);
    for(const [r,bottom,top,c] of [[.029,0,.52,'#836952'],[.27,.38,1,'#47705a']]) {
      const ring=Array.from({length:6},(_,i)=>[x+Math.cos(i*1.0472)*r*h,z+Math.sin(i*1.0472)*r*h]);
      const color=new T.Color(c);
      for(let i=0;i<6;i++) {
        const a=ring[i],b=ring[(i+1)%6];
        if(bottom===0) wall(a,b,y,y+h*top,color);
        else {
          const n=pos.length/3;
          vertex(a[0],y+h*bottom,a[1],color);vertex(b[0],y+h*bottom,b[1],color);
          vertex(x,y+h*top,z,color);indices.push(n,n+1,n+2);
        }
      }
    }
  }
  for(const b of data.buildings) {
    const start=indices.length/3, y=b.ground??0, detail=Math.min(4,lod+Number(!!b.landmark));
    let seed=0;
    for(const char of b.id) seed=(seed*31+char.charCodeAt(0))>>>0;
    const color=new T.Color(b.color||(b.height>95?'#9eaeb5':palette[seed%palette.length]));
    if(detail && b.sections?.length) {
      for(const s of b.sections) volume(s,y+s.bottom,y+s.top,
        /^#[0-9a-f]{6}$/i.test(s.wall)?new T.Color(s.wall):color,detail,b);
    } else {
      for(const p of b.base||[]) volume(p,y,y+b.clearance,color,0,b,true);
      volume(b,y+(b.clearance||0),y+b.height,color,detail,b);
    }
    features.push({start,end:indices.length/3,id:b.id,name:b.name,height:b.height,
      note:b.note,level:b.level,method:b.evidence?.height?.method,sourceIds:b.sourceIds});
  }
  const geom=new T.BufferGeometry();
  for(const [k,v] of Object.entries({position:pos,color:rgb,pane}))
    geom.setAttribute(k,new T.Float32BufferAttribute(v,3));
  geom.setIndex(indices);
  geom.computeVertexNormals();
  const mesh=new T.Mesh(geom,material);
  mesh.userData.features=features;
  mesh.castShadow=true;mesh.receiveShadow=true;
  return mesh;
}
