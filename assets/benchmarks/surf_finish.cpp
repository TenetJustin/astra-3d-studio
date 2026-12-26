// A second, linear-light material pass for Astra's orthographic coastal G-buffer.
// Inputs are the original state and 10-channel visibility solution. The separate
// RGB output cannot modify the depth, normals, clay, or advection vectors.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <thread>
#include <vector>

using std::min;
using std::max;

struct V {
    float x,y,z;
    V operator+(V b) const {return {x+b.x,y+b.y,z+b.z};}
    V operator-(V b) const {return {x-b.x,y-b.y,z-b.z};}
    V operator*(float b) const {return {x*b,y*b,z*b};}
    V operator*(V b) const {return {x*b.x,y*b.y,z*b.z};}
};
float dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
V unit(V a){return a*(1.f/std::sqrt(max(dot(a,a),1e-20f)));}
float sat(float v){return min(1.f,max(0.f,v));}
float smooth(float a,float b,float x){x=sat((x-a)/(b-a));return x*x*(3-2*x);}
template<typename T>T mix(T a,T b,float f){return a+(b-a)*f;}
float hash(int x,int y){
    uint32_t h=uint32_t(x)*1597334677u+uint32_t(y)*3812015801u;
    h=(h^(h>>16))*0x7feb352du; h=(h^(h>>15))*0x846ca68bu;
    return float(h^(h>>16))*(1.f/4294967296.f);
}
float noise(float x,float y){
    int a=int(std::floor(x)),b=int(std::floor(y));
    float u=smooth(0,1,x-a),v=smooth(0,1,y-b);
    return mix(mix(hash(a,b),hash(a+1,b),u),mix(hash(a,b+1),hash(a+1,b+1),u),v);
}
float cloud(float x,float y){
    return .47f*noise(x,y)+.29f*noise(y*2.4f,-x*2.4f)+.16f*noise(x*5.7f,y*5.7f)+.08f*noise(y*12,x*12);
}
float display(float light){
    float a=max(0.f,light);
    float v=sat((a*(2.51f*a+.03f))/(a*(2.43f*a+.59f)+.14f));
    return v<=.0031308f?12.92f*v:1.055f*std::pow(v,1/2.4f)-.055f;
}
V refract(V n,V eye,float ior){
    float c=dot(n,eye),k=std::sqrt(1-sat(1-c*c)/(ior*ior));
    return n*(c/ior-k)-eye*(1/ior);
}
float fresnel(float cosine,float ior){
    float a=(1-ior)/(1+ior);
    return a*a+(1-a*a)*std::pow(1-sat(cosine),5.f);
}
template<typename T>std::vector<T> load(const char* path,int size){
    std::vector<T> data(size);
    std::ifstream f(path,std::ios::binary);
    if(!f.read(reinterpret_cast<char*>(data.data()),size*sizeof(T))||f.peek()!=EOF)
        throw std::runtime_error("Bad raster or field size");
    return data;
}
struct Cell {float bed,surface,foam,wet,u,v,rock;};
struct Hit {V base;float clay,depth;V n;float dx,dy;};
static_assert(sizeof(Cell)==28 && sizeof(Hit)==40 && sizeof(V)==12);

struct Config {
    V eye,right,up,center,sun,atten;
    float t,pixel,energy,ior,foam,exposure;
};
struct Field {
    int n;
    float dx;
    std::vector<Cell> data;
    Field(const char* src,int side):n(side),dx(40.f/(n-1)),data(load<Cell>(src,n*n)){}
    float get(float x,float y,float Cell::*member) const{
        float a=std::clamp((x+20)/dx,0.f,float(n-1)),b=std::clamp((y+5)/dx,0.f,float(n-1));
        int i=min(int(a),n-2),j=min(int(b),n-2);
        auto r=&data[j*n+i];
        return mix(mix(r[0].*member,r[1].*member,a-i),mix(r[n].*member,r[n+1].*member,a-i),b-j);
    }
    float bed(float x,float y)const{
        // Same diagonal as the source triangles. Bilinear interpolation would
        // invent a thin layer of water on convex, completely dry rock facets.
        float a=std::clamp((x+20)/dx,0.f,float(n-1)),b=std::clamp((y+5)/dx,0.f,float(n-1));
        int i=min(int(a),n-2),j=min(int(b),n-2);
        float u=a-i,v=b-j;
        auto q=&data[j*n+i];
        return q[0].bed*max(0.f,1-u-v)+q[1].bed*min(u,1-v)
             +q[n].bed*min(v,1-u)+q[n+1].bed*max(0.f,u+v-1);
    }
    float top(float x,float y)const{return max(bed(x,y),get(x,y,&Cell::surface));}
    V normal(float x,float y)const{
        return unit({top(x-dx,y)-top(x+dx,y),top(x,y-dx)-top(x,y+dx),2*dx});
    }
    float shadow(V p,V light,float &shell)const{
        float visibility=1;
        for(float d=.09f;d<5.f;d=d*1.46f+.04f){
            V a=p+light*d;
            float floor=bed(a.x,a.y);
            visibility=min(visibility,smooth(-.054f,.066f,a.z-floor+.047f));
            float above=get(a.x,a.y,&Cell::surface)-a.z;
            shell=min(shell,smooth(.16f,-.13f,above));
        }
        return visibility;
    }
};

// Refract parallel rays into a bounded irradiance atlas. Bilinear splatting
// conserves the deposited energy except at the boundary of the simulated area.
struct Focus {
    int n;
    float scale;
    std::vector<float> intensity;
    Focus(const Field& f,const Config& c):n(min(1360,3*(f.n-1)+1)),scale((n-1)/40.f),intensity(n*n){
        for(int j=0;j<n;j++)for(int i=0;i<n;i++){
            float x=i/scale-20,y=j/scale-5;
            float h=f.top(x,y)-f.bed(x,y);
            if(h<=.002f || h>3.5f) continue;
            // Subgrid wind waves modulate the optical normal only.
            V slope={noise(x*4.2f,y*3.4f+2*c.t)-.5f,
                     noise(x*3.4f-c.t,y*4.1f+3*c.t)-.5f,0};
            V N=unit(f.normal(x,y)+slope*.204f),ray=refract(N,c.sun,c.ior);
            float dist=min(6.f,h/max(.32f,-ray.z));
            float a=i+ray.x*dist*scale,b=j+ray.y*dist*scale;
            if(a<0 || b<0 || a>=n-1 || b>=n-1) continue;
            int u=int(a),v=int(b);
            float q=a-u,r=b-v;
            float power=(1-.85f*f.get(x,y,&Cell::foam))*sat(dot(N,c.sun)/max(.12f,c.sun.z));
            auto p=&intensity[v*n+u];
            p[0]+=power*(1-q)*(1-r); p[1]+=power*q*(1-r);
            p[n]+=power*(1-q)*r; p[n+1]+=power*q*r;
        }
    }
    float sample(float x,float y)const{
        float a=std::clamp((x+20)*scale,0.f,float(n-1)),b=std::clamp((y+5)*scale,0.f,float(n-1));
        int u=min(int(a),n-2),v=min(int(b),n-2);
        auto p=&intensity[v*n+u];
        return mix(mix(p[0],p[1],a-u),mix(p[n],p[n+1],a-u),b-v);
    }
};

V shade(const Field& f,const Focus& focus,const Config& c,V p,V N){
    const float x=p.x,y=p.y,t=c.t;
    const V L=c.sun,H=unit(c.eye+L),direct={1,.87f,.69f},sky={.28f,.43f,.58f};
    float depth=max(0.f,p.z-f.bed(x,y)),wet=f.get(x,y,&Cell::wet);
    float submerged=smooth(.001f,.036f,depth),rock=f.get(x,y,&Cell::rock);
    float shell=1.f,visibility=f.shadow(p,L,shell),light=c.energy*visibility;
    float vx=f.get(x,y,&Cell::u),vy=f.get(x,y,&Cell::v);
    float speed=std::sqrt(vx*vx+vy*vy);
    float foam=f.get(x,y,&Cell::foam);
    float swash=smooth(.04f,.9f,speed);
    // Fixed rock and beach variation. Water micro-slopes have travelling phase.
    float strata=cloud(2*x-.97f*y+1.8f*p.z,2*y+p.z*4.f);
    float sediment=cloud(.93f*x,.8f*y);
    float grain=noise(32*x,32*y);
    V rough={noise(x*18,y*18)-.5f,noise(y*19,-x*19)-.5f,0};
    V ripple={noise(5*x+1.1f*t,10*y+4*t)-.5f,noise(10*x,16*y+4.7f*t)-.5f,0};
    ripple=ripple+V{noise(13*x,24*y+5*t)-.5f,noise(12*y+5*t,15*x)-.5f,0}*.55f;
    V normal=unit(N+rough*((.055f+.38f*rock)*(1-submerged))+ripple*((.18f+.087f*swash)*submerged));
    float sun=max(0.f,dot(normal,L))*light;

    V ray=refract(normal,c.eye,c.ior);
    float path=min(8.f,depth/max(.25f,-ray.z));
    V bed=p+ray*path;
    float bx=bed.x,by=bed.y;
    float amount=f.get(bx,by,&Cell::rock);
    float sandFine=noise(bx*24,by*24);
    float band=cloud(bx*.61f,by*1.47f);
    float bevel=smooth(.32f,.92f,strata+.12f*(grain-.5f));
    float ridge=std::abs(cloud(2*x+strata,3*y+3*p.z)-.5f);
    float fissure=1-smooth(.005f,.061f,ridge);
    V stone=mix(V{.057f,.041f,.028f},V{.32f,.238f,.16f},bevel)
           *(.69f+.47f*grain+.28f*sediment)*(1-.29f*fissure);
    V sand=mix(V{.43f,.246f,.129f},V{.81f,.63f,.39f},band)
          *(.69f+.34f*sandFine+.20f*cloud(3*bx,6*by));
    V albedo=mix(sand,stone,amount)*(1-.56f*wet);
    float shelf=cloud(.37f*bx+.6f*band,.44f*by);
    albedo=albedo*(.55f+.45f*smooth(.22f,.57f,shelf));
    float focusLight=mix(1.f,min(3.5f,focus.sample(bx,by)),.59f*smooth(.03f,.37f,depth));
    float bedCos=mix(sun,light*max(.04f,L.z),submerged*(1-amount));
    V bottom=albedo*(direct*(bedCos*focusLight)+sky*(.32f+.49f*amount));
    float travel=path+depth/max(.46f,L.z);
    V trans={std::exp(-travel*c.atten.x),std::exp(-travel*c.atten.y),std::exp(-travel*c.atten.z)};
    V scatter=mix(V{.004f,.15f,.174f},V{.001f,.022f,.052f},smooth(.08f,1.7f,depth));
    float face=smooth(.975f,.60f,N.z)*smooth(.12f,.55f,depth);
    scatter=scatter*(.18f+.68f*sun+.26f*sediment)*(.54f+.46f*shell)+V{.007f,.125f,.119f}*(face*light*sat(.2f-dot(N,L)));
    V reflection=normal*(2*dot(c.eye,normal))-c.eye;
    V horizon=mix(V{1.44f,1.14f,.91f},V{.18f,.318f,.68f},smooth(.02f,.90f,reflection.z));
    float F=fresnel(dot(c.eye,normal),c.ior);
    float hl=sat(dot(normal,H));
    float shine=(.059f*std::pow(hl,58.f)+1.92f*std::pow(hl,1150.f))*sun;
    V refl=horizon*F+direct*shine;
    V water=(scatter+(bottom-scatter)*trans)*(1-F)+refl;
    V dry=bottom+refl*(.025f+.53f*wet*wet);
    dry=dry+sky*(.086f*wet*(1-rock)*smooth(.53f,1.f,wet));
    V color=mix(dry,water,submerged);

    // Aerated plume over submerged samples. Convolve only the foam density,
    // retaining the true surface normal and depth of the original simulation.
    if(submerged>.001f && c.foam>0){
        auto ring=[&](float d){
            return (f.get(x-d,y,&Cell::foam)+f.get(x+d,y,&Cell::foam)
                   +f.get(x,y-d,&Cell::foam)+f.get(x,y+d,&Cell::foam))*.25f;
        };
        float a=ring(.11f),b=ring(.215f);
        float base=.30f*foam+.42f*a+.28f*b;
        if(base>.001f){
            // Blended flow phases keep cell detail moving without a sudden UV reset.
            float phase=t*2.f-std::floor(t*2.f);
            float offset=phase<.5f?phase+.5f:phase-.5f;
            auto bubble=[&](float age){
                float u=x-vx*(age-.5f)*.26f,v=y-vy*(age-.5f)*.26f;
                float bend=cloud(u*3.1f,v*4.2f);
                float curl=cloud(v*5+2.4f*bend,-u*6+3*bend);
                float lace=cloud(u*12+2.5f*curl,v*14+2.2f*bend);
                return V{bend,curl,lace};
            };
            V detail=mix(bubble(offset),bubble(phase),smooth(0,.5f,min(phase,1-phase)));
            float waviness=detail.x-.5f,cell=detail.y-.5f,pores=detail.z-.5f;
            float optical=c.foam*(base*1.11f+.17f*face+.09f*swash);
            float web=smooth(.107f,.013f,std::abs(cell+.4f*pores));
            float micro=smooth(.22f,.84f,optical+.95f*waviness+.76f*cell+1.08f*pores+.23f*web);
            float dilation=smooth(.002f,.198f,base);
            float cover=dilation*sat(micro*.65f+optical*.44f+.18f*web)*submerged;
            float haze=sat(c.foam*base*1.7f);
            V plume=V{.09f,.297f,.354f}*(.45f+.58f*sun);
            color=mix(color,plume,haze*.68f);
            float lit=sat(.097f+dot(normal,L)+.75f*cell)*light*(.17f+.83f*shell);
            V milk=(direct*(.070f+1.02f*lit)+sky*.38f)
                *(.95f+.91f*waviness+.52f*cell+.79f*pores);
            color=mix(color,milk,cover);
        }
    }
    color=color*c.exposure;
    return {display(color.x),display(color.y),display(color.z)};
}

int main(int argc,char** argv)try{
    if(argc!=24)throw std::runtime_error("Use scripts/surf_finish.py");
    int side=std::stoi(argv[4]),w=std::stoi(argv[5]),h=std::stoi(argv[6]),threads=std::stoi(argv[7]);
    if(side<8||side>2048||w<1||w>8192||h<1||h>8192||threads<1||threads>128)
        throw std::runtime_error("Invalid bounds");
    auto f=[&](int i){return std::stof(argv[i]);};
    const float rad=.01745329252f,t=f(8),yaw=f(12)*rad,tilt=f(13)*rad;
    V right={std::cos(yaw),std::sin(yaw),0},forward={-right.y,right.x,0},Z={0,0,1};
    float az=f(15)*rad,el=f(16)*rad;
    Config c{Z*std::cos(tilt)-forward*std::sin(tilt),right,forward*std::cos(tilt)+Z*std::sin(tilt),
        {f(9)+t*f(14),f(10),0},{std::cos(az)*std::cos(el),std::sin(az)*std::cos(el),std::sin(el)},
        {f(18),f(19),f(20)},t,f(11)/w,f(17),f(21),f(22),f(23)};
    const Field field(argv[1],side);
    const auto hits=load<Hit>(argv[2],w*h);
    const Focus focus(field,c);
    std::vector<V> output(w*h);
    auto task=[&](int j){
        for(int y=j;y<h;y+=threads)for(int x=0;x<w;x++){
            const Hit& a=hits[y*w+x];
            V world=c.center+c.right*((x+.5f-w*.5f)*c.pixel)+c.up*((h*.5f-y-.5f)*c.pixel)+c.eye*(40-a.depth);
            output[y*w+x]=shade(field,focus,c,world,a.n);
        }
    };
    std::vector<std::thread> pool;
    for(int i=1;i<threads;i++)pool.emplace_back(task,i);
    task(0);
    for(auto& t:pool)t.join();
    std::ofstream dst(argv[3],std::ios::binary);
    if(!dst.write(reinterpret_cast<const char*>(output.data()),output.size()*sizeof(V)))
        throw std::runtime_error("Could not write RGB");
    return 0;
}catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
