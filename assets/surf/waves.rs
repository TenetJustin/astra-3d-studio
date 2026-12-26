// CPU surf study. Build with rustc -O waves.rs -o waves. See references/waves.md.
use std::{env, fs, io::{self, Write}, path::Path, thread};
use std::f32::consts::TAU;

const G: f32 = 9.81;
const DRY: f32 = 0.0005;

fn ramp(a: f32, b: f32, x: f32) -> f32 {
    let t = ((x-a)/(b-a)).clamp(0., 1.);
    t*t*(3.-2.*t)
}

fn hash(x: i32, y: i32, seed: u32) -> f32 {
    let mut z = (x as u32).wrapping_mul(0x1f123bb5) ^ (y as u32).wrapping_mul(0x5f356495) ^ seed;
    z = (z ^ (z>>16)).wrapping_mul(0x7feb352d);
    z = (z ^ (z>>15)).wrapping_mul(0x846ca68b);
    (z ^ (z>>16)) as f32 * (2./4294967296.) - 1.
}

fn noise(x: f32, y: f32, seed: u32) -> f32 {
    let (i, j) = (x.floor() as i32, y.floor() as i32);
    let (a, b) = (ramp(0.,1.,x-i as f32), ramp(0.,1.,y-j as f32));
    let row = |j| (1.-a)*hash(i,j,seed) + a*hash(i+1,j,seed);
    (1.-b)*row(j) + b*row(j+1)
}

#[derive(Clone, Copy, Default)]
struct Ground { z: f32, rock: f32 }

fn ground(x: f32, y: f32, seed: u32) -> Ground {
    let coast = 0.54 + 0.044*x + 0.56*(0.34*x).sin() + 0.33*(0.81*x+1.).sin();
    let sand = -0.12*(y-coast) + 0.05*noise(x*0.39,y*0.4,seed)
        + 0.014*noise(x*1.4,y*1.6,seed) + 0.12*ramp(3.,0.,(y-6.-(0.6*x).sin()).abs());
    let mut z = sand;
    // Mutually intersecting faceted outcrops: center, radii, crest, azimuth.
    let rocks: &[(f32,f32,f32,f32,f32,f32)] = &[
        (-7.21,4.20,2.06,1.40,1.16,0.40), (-5.73,4.64,1.26,0.84,0.65,0.80),
        (-7.53,3.06,1.28,0.93,0.58,0.32), (-8.90,4.31,0.89,1.14,0.63,0.22),
        (-6.02,3.56,0.72,0.53,0.33,0.36), (-4.18,4.81,0.66,0.57,0.25,0.75),
        (-9.23,2.86,0.73,0.53,0.30,0.21), (-8.10,5.86,0.97,0.68,0.36,0.49),
        (-6.67,2.24,0.72,0.57,0.25,0.53), (-6.06,2.31,0.42,0.26,0.14,0.76),
        (-4.85,3.13,0.38,0.44,0.03,0.61), (-3.44,4.82,0.25,0.38,0.012,0.06),
        (9.43,7.38,1.78,0.94,0.83,-0.39), (10.68,7.13,1.1,0.79,0.62,0.22),
        (8.21,8.08,0.84,0.55,0.42,0.33), (10.83,6.18,0.7,0.6,0.24,-0.28),
        (8.63,6.90,0.76,0.54,0.36,-0.32), (7.12,7.92,0.57,0.43,0.21,-0.62),
        (-12.5,9.4,1.37,0.72,0.54,0.33), (-11.52,9.82,0.88,0.57,0.21,0.27),
        // Lower intertidal shelf and isolated fragments.
        (-5.79,0.40,0.87,0.55,0.52,0.62), (-6.48,0.16,0.43,0.49,0.42,0.23),
        (-5.34,0.94,0.45,0.37,0.24,0.84), (-5.01,0.44,0.49,0.38,0.33,0.43),
        (-6.25,-0.42,0.34,0.43,0.37,0.59), (-4.85,-0.29,0.26,0.21,0.21,0.29),
        (-4.69,0.67,0.16,0.21,0.15,0.54), (-5.97,-0.23,0.16,0.24,0.34,0.48),
        (-3.18,-1.09,0.42,0.36,0.36,0.23), (-3.64,-1.16,0.18,0.28,0.31,0.28),
        (-2.99,-0.80,0.19,0.13,0.24,0.57), (-2.59,-1.02,0.15,0.24,0.30,0.21),
        (-3.21,-1.65,0.22,0.18,0.33,0.39), (-1.55,-1.96,0.18,0.26,0.38,0.35),
        (5.64,2.02,0.46,0.56,0.29,-0.51), (6.10,2.33,0.33,0.47,0.18,0.71),
        (5.59,1.36,0.22,0.29,0.12,0.18), (6.31,1.72,0.32,0.23,0.04,-0.52),
    ];
    for &(cx,cy,rx,ry,top,theta) in rocks {
        let (dx,dy) = (x-cx,y-cy);
        if dx*dx+dy*dy > 3.5*(rx*rx+ry*ry) { continue; }
        let (s,c) = theta.sin_cos();
        let (a,b) = ((c*dx+s*dy)/rx, (c*dy-s*dx)/ry);
        let r = a.abs().max(b.abs()).max((0.84*a+0.61*b).abs()).max((0.65*a-0.78*b).abs());
        let cap = top + (0.17*a + 0.13*b - 0.16*(a+0.28*b).abs())*rx;
        let rim = top + (0.39-r)*(top-sand+0.18)*1.40;
        let chips = (0.103*noise(2.1*x,2.6*y,seed) + 0.046*noise(6.*x,5.7*y,seed)
            - 0.098*ramp(0.75,1.,(8.4*x-5.7*y).sin())) * (0.4+rx.min(1.)*0.7);
        z = z.max(rim.min(cap)+chips);
    }
    Ground { z, rock:ramp(0.012,0.115,z-sand) }
}

#[derive(Clone,Copy,Default)]
struct Water { h:f32, u:f32, v:f32 }

#[derive(Clone,Copy,Default)]
struct Flux { mass:f32, x:f32, y:f32, pressure:f32 }

// Local Lax-Friedrichs flux with hydrostatic reconstruction. The left and
// right pressure corrections cancel the bed source term for a lake at rest.
#[inline(always)]
fn face(a:Water, b:Water, dz:f32, along_x:bool) -> Flux {
    let l = (a.h-dz.max(0.)).max(0.);
    let r = (b.h+dz.min(0.)).max(0.);
    let (u,v) = if along_x {(a.u,b.u)} else {(a.v,b.v)};
    let c = (u.abs()+(G*l).sqrt()).max(v.abs()+(G*r).sqrt());
    let left = 0.5*l*(u+c);
    let right = 0.5*r*(v-c);
    Flux {mass:left+right, x:left*a.u+right*b.u, y:left*a.v+right*b.v,
          pressure:0.25*G*(r-l)*(r+l)}
}

fn rows<T:Send, F:Fn(usize,&mut [T])+Sync>(buf:&mut[T], n:usize, threads:usize, f:F) {
    let chunk = ((buf.len()/n + threads-1)/threads)*n;
    if threads == 1 { f(0,buf); return; }
    thread::scope(|scope| {
        for (i,part) in buf.chunks_mut(chunk).enumerate() {
            let job = &f;
            scope.spawn(move || job(i*chunk,part));
        }
    });
}

// Directional waves in the seaward forcing belt. Integrate k_y from the
// finite-depth dispersion relation omega² = g k tanh(k d), holding k_x fixed.
struct Band { omega:f32, amp:f32, kx:f32, phase:Vec<f32>, speed:Vec<f32> }

fn spectrum(n:usize, dx:f32, seed:u32) -> Vec<Band> {
    let mut bands = Vec::new();
    for (i,&(period,amp,kx)) in [(3.48,0.455,0.082),(2.57,0.16,-0.161),
            (4.36,0.12,0.23),(1.84,0.082,0.46),(1.45,0.046,-0.57),
            (1.08,0.022,1.42)].iter().enumerate() {
        let omega = TAU/period;
        let mut band = Band{omega,amp,kx,phase:vec![0.;n],speed:vec![0.;n]};
        let mut phase = 2.4*hash(i as i32,83,seed);
        for j in 0..n {
            let depth = (0.12*(j as f32*dx-5.)).max(1.);
            let w = omega*omega/G;
            let mut k = w.max((w/depth).sqrt());
            for _ in 0..5 {
                let s = (k*depth).tanh();
                k -= (k*s-w)/(s+k*depth*(1.-s*s));
            }
            phase += (k*k-kx*kx).max(0.).sqrt()*dx;
            band.phase[j] = phase;
            band.speed[j] = omega/(k*depth);
        }
        bands.push(band);
    }
    bands
}

fn incoming(bands:&[Band], j:usize, x:f32, t:f32, z:f32) -> Water {
    let (mut eta,mut u,mut v) = (0.,0.,0.);
    for b in bands {
        let a = b.amp*(b.phase[j]+b.omega*t+b.kx*x).cos();
        eta += a;
        v -= a*b.speed[j];
        u -= a*b.kx*G/b.omega;
    }
    Water {h:(eta-z).max(0.),u,v:v+0.12}
}

struct Grid {
    n:usize, dx:f32, live:usize, threads:usize, seed:u32,
    bed:Vec<Ground>, bands:Vec<Band>,
}

impl Grid {
    fn step(&self, src:&[Water], dst:&mut[Water], t:f32, dt:f32) {
        let n = self.n;
        let k = dt/self.dx;
        let bed = &self.bed;
        rows(dst,n,self.threads, |off,part| {
            let mut south = vec![Flux::default();n];
            for (row,line) in part.chunks_exact_mut(n).enumerate() {
                let from = off+row*n;
                let j = from/n;
                let y = j as f32*self.dx-5.;
                let blend = ramp(10.3,15.,y)*dt*4.;
                let mut west = Flux::default();
                for i in 0..n {
                    let p = from+i;
                    let a = src[p];
                    let z = bed[p].z;
                    let q = if i+1<n {p+1} else {p};
                    let r = if p+n<src.len() {p+n} else {p};
                    let east = face(a,src[q],bed[q].z-z,true);
                    let north = face(a,src[r],bed[r].z-z,false);
                    if i==0 { west = face(a,a,0.,true); }
                    let prev = if row>0 {south[i]} else if p>=n {
                        face(src[p-n],a,z-bed[p-n].z,false)
                    } else { Flux::default() };
                    let h = (a.h+k*(west.mass-east.mass+prev.mass-north.mass)).max(0.);
                    let mut next = Water::default();
                    if h > DRY {
                        let drag = dt*(0.015+0.065*bed[p].rock)*(a.u*a.u+a.v*a.v).sqrt();
                        let inv = 1./(h+drag);
                        next.h = h;
                        next.u = ((a.h*a.u+k*(west.x-east.x+prev.x-north.x-west.pressure-east.pressure))*inv).clamp(-4.,4.);
                        next.v = ((a.h*a.v+k*(west.y-east.y+prev.y-north.y-prev.pressure-north.pressure))*inv).clamp(-4.,4.);
                    }
                    if blend>0. {
                        let wave = incoming(&self.bands,j,i as f32*self.dx-20.,t,z);
                        next.h += blend*(wave.h-next.h);
                        next.u += blend*(wave.u-next.u);
                        next.v += blend*(wave.v-next.v);
                    }
                    line[i]=next;
                    west=east;
                    south[i]=north;
                }
            }
        });
    }
}

fn sample(a:&[f32], n:usize, x:f32, y:f32) -> f32 {
    let x=x.clamp(0.,(n-1) as f32);
    let y=y.clamp(0.,(a.len()/n-1) as f32);
    let (i,j)=(x as usize,y as usize);
    let (fx,fy)=(x.fract(),y.fract());
    let p=j*n+i;
    let q=if i+1<n {p+1} else {p};
    let dy=if p+n<a.len() {n} else {0};
    (1.-fy)*(a[p]*(1.-fx)+a[q]*fx)+fy*(a[p+dy]*(1.-fx)+a[q+dy]*fx)
}

impl Grid {
    fn froth(&self, water:&[Water], src:&[f32], dst:&mut[f32], wet:&mut[f32], t:f32,dt:f32) {
        let n=self.n;
        let k=dt/self.dx;
        rows(dst,n,self.threads,|off,part| {
            for (i,out) in part.iter_mut().enumerate() {
                let p=off+i;
                let a=water[p];
                if a.h<=DRY { *out=0.; continue; }
                let (col,row)=(p%n,p/n);
                let x=col as f32*self.dx-20.;
                let y=row as f32*self.dx-5.;
                let l=water[if col==0 {p} else {p-1}];
                let r=water[if col==n-1 {p} else {p+1}];
                let b=water[if row==0 {p} else {p-n}];
                let f=water[if p+n>=water.len() {p} else {p+n}];
                let comp = (l.u-r.u+b.v-f.v)*(0.5/self.dx);
                let curl = ((l.v-r.v)-(b.u-f.u)).abs()*(0.5/self.dx);
                let speed=(a.u*a.u+a.v*a.v).sqrt();
                let shallow = ramp(1.85,0.65,a.h);
                let bore=ramp(0.36,1.72,comp)*shallow;
                let rock=ramp(0.6,2.6,curl)*ramp(0.32,1.8,speed);
                let edge=ramp(0.118,0.014,a.h)*ramp(0.35,1.3,-a.v);
                let wind=noise(1.78*x+0.55*t,2.45*y+3.2*t,self.seed);
                let swirl=noise(3.7*x-0.6*t,4.2*y+3.7*t,self.seed);
                let previous=sample(src,n,col as f32-k*(a.u+0.45*wind),row as f32-k*(a.v+0.4*swirl));
                let source=(9.*bore+4.5*rock+5.*edge)*(1.+0.7*wind+0.28*swirl);
                let shelter=0.92 + 0.55*wind+0.29*swirl;
                *out=(previous*(1.-dt*shelter)+(1.-previous)*(dt*source).min(1.)).clamp(0.,1.);
            }
        });
        let fade=(-dt*0.13).exp();
        for (a,m) in water.iter().zip(wet.iter_mut()) {
            *m=(*m*fade).max(ramp(0.,0.012,a.h));
        }
    }

    fn output(&self,water:&[Water],foam:&[f32],wet:&[f32],t:f32, bytes:&mut[[u8;28]]) {
        let n=self.n;
        rows(bytes,n,self.threads,|off,part| {
            for (i,out) in part.iter_mut().enumerate() {
                let p=off+i;
                let j=p/n;
                let x=(p%n) as f32*self.dx-20.;
                let y=j as f32*self.dx-5.;
                let b=self.bed[p];
                let mut a=incoming(&self.bands,j,x,t,b.z);
                let blend=ramp(15.,12.,y);
                let mut froth=0.;
                let mut moisture=1.;
                if p<water.len() {
                    let v=water[p];
                    a.h+=blend*(v.h-a.h);
                    a.u+=blend*(v.u-a.u);
                    a.v+=blend*(v.v-a.v);
                    froth=foam[p]*blend;
                    moisture=wet[p];
                }
                let turbulent=noise(2.1*x+0.35*t,2.7*y+3.*t,self.seed);
                let tiny=noise(5.6*x-0.63*t,6.3*y+5.7*t,self.seed);
                let ripple=0.012*(7.8*y+3.1*x+8.5*t+1.4*turbulent).sin()
                    +0.009*(13.7*y-6.9*x+12.2*t+1.6*tiny).sin()
                    +0.019*(4.85*y-1.3*x+6.9*t+0.8*turbulent).sin();
                let surface=if a.h<=0.004 {b.z-0.02} else {
                    b.z+a.h+ramp(0.,0.18,a.h)*ripple + ramp(0.,0.04,a.h)*froth*(0.025+0.018*tiny)
                };
                let cover=ramp(0.075,0.79,froth*(1.+0.69*turbulent+0.57*tiny))*ramp(0.004,0.013,a.h);
                for (dst,v) in out.chunks_exact_mut(4).zip([b.z,surface,cover,moisture,a.u,a.v,b.rock].iter()) {
                    dst.copy_from_slice(&v.to_le_bytes());
                }
            }
        });
    }
}

fn run() -> io::Result<()> {
    let args:Vec<_>=env::args().collect();
    let error=|| io::Error::new(io::ErrorKind::InvalidInput,
        "usage: waves OUT_DIR N FRAMES FPS THREADS SEED (N=32..2048, FPS=1..240, threads=1..256)");
    if args.len()!=7 { return Err(error()); }
    let out=Path::new(&args[1]);
    let parse=|i:usize| args[i].parse::<usize>().map_err(|_|error());
    let (n,frames,fps,threads)=(parse(2)?,parse(3)?,parse(4)?,parse(5)?);
    let seed=args[6].parse::<u32>().map_err(|_|error())?;
    if !(32..=2048).contains(&n) || !(1..=999999).contains(&frames)
        || !(1..=240).contains(&fps) || !(1..=256).contains(&threads) {return Err(error());}
    if fs::read_dir(out)?.next().is_some() {
        return Err(io::Error::new(io::ErrorKind::AlreadyExists, "OUT_DIR must be empty"));
    }
    let dx=40./(n-1) as f32;
    let live=((20./dx).ceil() as usize+1).min(n);
    let mut grid=Grid{n,dx,live,threads,seed,bed:vec![Ground::default();n*n],bands:spectrum(n,dx,seed)};
    rows(&mut grid.bed,n,threads,|off,chunk|{
        for (i,b) in chunk.iter_mut().enumerate() {
            *b=ground(((off+i)%n) as f32*dx-20., ((off+i)/n) as f32*dx-5., seed);
        }
    });
    let mut state:Vec<_>=grid.bed.iter().take(n*grid.live).map(|g|Water{h:(-g.z).max(0.),u:0.,v:0.}).collect();
    let mut temp=state.clone();
    let mut foam=vec![0.;state.len()];
    let mut back=foam.clone();
    let mut wet=foam.clone();
    let mut bytes=vec![[0u8;28];n*n];
    let rate=fps*((30+fps-1)/fps);
    let stride=rate/fps;
    let substeps=(21./(dx*rate as f32)).ceil() as usize;
    let dt=1./(rate*substeps) as f32;
    for tick in -(10*rate as i64)..=((frames-1)*stride) as i64 {
        let t=tick as f32/rate as f32;
        for sub in 0..substeps {
            grid.step(&state,&mut temp,t-(substeps-1-sub) as f32*dt,dt);
            std::mem::swap(&mut state,&mut temp);
        }
        grid.froth(&state,&foam,&mut back,&mut wet,t,1./rate as f32);
        std::mem::swap(&mut foam,&mut back);
        if tick>=0 && tick as usize%stride==0 {
            grid.output(&state,&foam,&wet,t,&mut bytes);
            let index=tick as usize/stride+1;
            let path=out.join(format!("frame-{:06}.f32",index));
            let mut file=fs::OpenOptions::new().write(true).create_new(true).open(path)?;
            file.write_all(bytes.as_flattened())?;
        }
    }
    Ok(())
}

fn main() {
    if let Err(e)=run() { eprintln!("waves: {}",e); std::process::exit(1); }
}
