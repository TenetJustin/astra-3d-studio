// One height-field raster for all outputs. Units: metres, seconds, linear RGB until display.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <thread>
#include <vector>

using std::max;
using std::min;
using std::vector;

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
    return .53f*noise(x,y)+.27f*noise(y*2.4f,-x*2.4f)+.14f*noise(x*5.7f,y*5.7f)+.06f*noise(y*12,x*12);
}
float display(float l){
    l=max(0.f,l);
    float v=sat((l*(2.51f*l+.03f))/(l*(2.43f*l+.59f)+.14f));
    return v<=.0031308f?12.92f*v:1.055f*std::pow(v,1/2.4f)-.055f;
}

struct Cell {float bed,surf,foam,wet,u,v,rock;};
float top(const Cell& a){return max(a.bed,a.surf);}
struct Grid {
    int n;
    float dx;
    vector<Cell> c;
    Grid(const char* path,int count):n(count),dx(40.f/(n-1)),c(n*n){
        std::ifstream in(path,std::ios::binary);
        if(!in.read(reinterpret_cast<char*>(c.data()),c.size()*sizeof(Cell))||in.peek()!=EOF)
            throw std::runtime_error("Bad field size");
    }
    const Cell& at(int x,int y) const {return c[min(n-1,max(0,y))*n+min(n-1,max(0,x))];}
    float sample(float x,float y,bool bed=false) const {
        float u=std::clamp((x+20)/dx,0.f,float(n-1)),v=std::clamp((y+5)/dx,0.f,float(n-1));
        int i=min(int(u),n-2),j=min(int(v),n-2);
        auto z=[&](int a,int b){const auto& p=c[(j+b)*n+i+a];return bed?p.bed:top(p);};
        return mix(mix(z(0,0),z(1,0),u-i),mix(z(0,1),z(1,1),u-i),v-j);
    }
};

struct Camera {
    V right,up,eye;
    float scale,x,y,drift;
    int w,h;
    V project(V p,float t) const {
        V q=p-V{x+t*drift,y,0};
        return {.5f*w+dot(q,right)*scale,.5f*h-dot(q,up)*scale,40-dot(q,eye)};
    }
};
struct Vertex {V screen,world,normal,flow;};
struct Pixel {V beauty;float clay,depth;V normal;float mx,my;};
static_assert(sizeof(Cell)==28 && sizeof(Pixel)==40);
struct Light {V sun,atten; float energy,ior,foam,exposure;};

V shade(const Grid& g,const Camera& cam,const Light& light,V p,V N,float t,float water,
        float wet,float rock,float foam,float& clay){
    float x=p.x,y=p.y;
    const V L=light.sun,eye=cam.eye,H=unit(L+eye);
    float visibility=1.f;
    for(float d=.14f;d<6;d=d*1.48f+.04f){
        float sx=x+d*L.x,sy=y+d*L.y,rayZ=p.z+d*L.z;
        float dz=rayZ-g.sample(sx,sy);
        float lit=smooth(-.05f,.025f,dz+.018f);
        // Translucent crests scatter light into the trough. Solid rocks stay opaque.
        if(lit<1.f){
            float clear=smooth(0.f,.13f,rayZ-g.sample(sx,sy,true));
            lit=mix(lit,1.f,.62f*clear*std::exp(min(0.f,dz)*1.7f));
        }
        visibility=min(visibility,lit);
    }
    clay=display(.12f+.31f*max(dot(N,L),0.f)*visibility);
    float inundated=smooth(-.005f,.04f,water);
    float depth=max(0.f,water),ct=std::sqrt(1-sat(1-dot(eye,N)*dot(eye,N))/(light.ior*light.ior));
    // Approximate exit point on the bed with one Snell refraction step.
    float k=dot(eye,N)/light.ior-ct;
    V ray=N*k-eye*(1/light.ior);
    float path=min(8.f,depth/max(.25f,-ray.z));
    float bx=x+ray.x*path,by=y+ray.y*path;
    float grain=cloud(bx*6,by*6),grain2=noise(bx*39,by*39),band=cloud(bx*.75f,by*1.75f);
    float strata=cloud(x*1.8f+p.z*1.8f,y*2.f+p.z*5.f);
    V sand=mix(V{.32f,.18f,.087f},V{.77f,.57f,.34f},band)*(.66f+.40f*grain+.26f*grain2);
    float sandRipple=std::sin(49.f*by+6.f*band+1.6f*std::sin(bx*2.f+by));
    sand=sand*(1+.045f*sandRipple*(1-wet));
    V stone=mix(V{.035f,.028f,.023f},V{.39f,.255f,.137f},.85f*strata*strata+.22f*grain2);
    V bottom=mix(sand,stone,rock)*(1-.48f*wet);
    V ripple={noise(7*x,15*y+2*t)-.5f, noise(11*x,17*y+t)-.5f,0};
    V rough={noise(x*24,y*24)-.5f,noise(y*24,-x*24)-.5f,0};
    V micro=unit(N+ripple*(.19f*inundated)+rough*(.07f+.43f*rock*(1-inundated)));
    float sun=max(0.f,dot(micro,L))*light.energy*visibility;
    V direct={1,.814f,.56f},sky={.22f,.32f,.46f};
    float caustic=std::pow(sat(1-std::abs(cloud(bx*4,by*4+.7f*t)-.54f)*8),3.f);
    V bedLight=bottom*(direct*(sun*(1+caustic*inundated*.40f))+sky*(.4f+.65f*rock));
    float optical=path+depth/max(.48f,L.z);
    V trans={std::exp(-optical*light.atten.x),std::exp(-optical*light.atten.y),
             std::exp(-optical*light.atten.z)};
    V deep=mix(V{.004f,.155f,.19f},V{.001f,.027f,.058f},smooth(.18f,1.85f,depth));
    deep=deep*(.52f+.86f*sun+.2f*band);
    // Blue-green backscatter is strongest on steep, backlit water facing the lens.
    float face=smooth(.985f,.63f,N.z)*smooth(.18f,.55f,depth);
    float backlit=sat(-dot(N,L)+.25f)*light.energy;
    deep=deep+V{.018f,.16f,.14f}*(face*backlit*(.65f+.5f*grain));
    V waterLight=deep+(bedLight-deep)*trans;
    V reflect=micro*(2*dot(eye,micro))-eye;
    V horizon=mix(V{1.15f,.82f,.49f},V{.13f,.32f,.57f},smooth(.02f,.86f,reflect.z));
    float f0=(light.ior-1)/(light.ior+1);
    f0*=f0;
    float fresnel=f0+(1-f0)*std::pow(1-sat(dot(eye,micro)),5.f);
    float gloss=sat(dot(micro,H));
    float shine=(.052f*std::pow(gloss,55.f)+2.5f*std::pow(gloss,1250.f))*sun;
    V reflection=horizon*fresnel+direct*shine;
    V color=mix(bedLight+reflection*(.12f+.7f*wet),waterLight*(1-fresnel)+reflection,inundated);
    // Thin foam strands and pores are shading detail over the simulated foam field.
    float froth=cloud(x*4.2f,y*6.3f+.82f*t),bubbles=noise(x*34,y*34+2*t);
    float swirl=cloud(2*x,2*y+t);
    float pores=cloud(x*14+3.f*swirl,y*18+5*t);
    float aerated=.43f*face*smooth(.05f,.4f,foam);
    float cover=light.foam*(foam+aerated*(.17f+.29f*swirl));
    float lace=smooth(.32f,.7f,cover+(.48f-froth)*1.34f+.32f*(bubbles-.5f)+.94f*(pores-.5f));
    float bubblesMask=sat(cover*(.33f+.16f*aerated)+lace*(.87f-.1f*aerated))*smooth(.005f,.12f,cover);
    V milk=(direct*(.18f+.80f*sun)+sky*1.15f)*(.24f+.62f*swirl+.6f*pores+.32f*bubbles);
    color=mix(color,milk,bubblesMask)*light.exposure;
    return {display(color.x),display(color.y),display(color.z)};
}

float edge(V a,V b,V c){return (b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);}
constexpr int TILE=32;
int main(int argc,char** argv) try {
    // Arguments come from surf.py after range checking.
    if(argc!=25)throw std::runtime_error("Use scripts/surf.py render");
    int n=std::stoi(argv[4]),w=std::stoi(argv[5]),h=std::stoi(argv[6]),threads=std::stoi(argv[7]);
    if(n<8||n>2048||w<1||w>8192||h<1||h>8192||threads<1||threads>128)
        throw std::runtime_error("Invalid dimensions or thread budget");
    auto f=[&](int i){return std::stof(argv[i]);};
    const float rad=.01745329252f,t=f(8),dt=f(9),yaw=f(13)*rad,tilt=f(14)*rad;
    V right={std::cos(yaw),std::sin(yaw),0},forward={-right.y,right.x,0},Z={0,0,1};
    Camera cam{right,forward*std::cos(tilt)+Z*std::sin(tilt),
               Z*std::cos(tilt)-forward*std::sin(tilt),w/f(12),f(10),f(11),f(15),w,h};
    float az=f(16)*rad,el=f(17)*rad;
    Light light{{std::cos(az)*std::cos(el),std::sin(az)*std::cos(el),std::sin(el)},
                {f(19),f(20),f(21)},f(18),f(22),f(23),f(24)};
    const Grid g(argv[1],n),prev(argv[2],n);
    vector<Vertex> v(n*n);
    for(int j=0;j<n;j++)for(int i=0;i<n;i++){
        int k=j*n+i;
        const Cell& a=g.c[k];
        V p={i*g.dx-20,j*g.dx-5,top(a)};
        V normal=unit({top(g.at(i-1,j))-top(g.at(i+1,j)),top(g.at(i,j-1))-top(g.at(i,j+1)),2*g.dx});
        V screen=cam.project(p,t);
        float advect=dt*smooth(0,.05f,a.surf-a.bed);
        float x=p.x-advect*a.u,y=p.y-advect*a.v;
        V old=cam.project({x,y,prev.sample(x,y)},t-dt);
        v[k]={screen,p,normal,dt>0?screen-old:V{0,0,0}};
    }
    using Face=std::array<int,3>;
    int cols=(w+TILE-1)/TILE,rows=(h+TILE-1)/TILE;
    vector<vector<Face>> bins(cols*rows);
    auto add=[&](int i,int j,int k){
        V a=v[i].screen,b=v[j].screen,c=v[k].screen;
        int left=int(std::floor(std::min({a.x,b.x,c.x})/TILE));
        int topY=int(std::floor(std::min({a.y,b.y,c.y})/TILE));
        int last=int(std::floor(std::max({a.x,b.x,c.x})/TILE));
        int bottom=int(std::floor(std::max({a.y,b.y,c.y})/TILE));
        for(int ty=max(0,topY);ty<=min(rows-1,bottom);ty++)
            for(int tx=max(0,left);tx<=min(cols-1,last);tx++)bins[ty*cols+tx].push_back({i,j,k});
    };
    for(int y=0;y<n-1;y++)for(int x=0;x<n-1;x++){
        int i=y*n+x;add(i,i+1,i+n);add(i+1,i+n+1,i+n);
    }
    vector<Pixel> pixels(w*h);
    auto work=[&](int id){
        for(int bin=id;bin<cols*rows;bin+=threads){
            int x0=(bin%cols)*TILE,y0=(bin/cols)*TILE;
            for(auto tri:bins[bin]){
                auto& a=v[tri[0]];auto& b=v[tri[1]];auto& c=v[tri[2]];
                V A=a.screen,B=b.screen,C=c.screen;
                float area=edge(A,B,C);
                if(std::abs(area)<1e-7f)continue;
                int l=max(x0,int(std::min({A.x,B.x,C.x}))),r=min(min(x0+TILE,w)-1,int(std::max({A.x,B.x,C.x})));
                int u=max(y0,int(std::min({A.y,B.y,C.y}))),d=min(min(y0+TILE,h)-1,int(std::max({A.y,B.y,C.y})));
                for(int y=u;y<=d;y++)for(int x=l;x<=r;x++){
                    V q={x+.5f,y+.5f,0};
                    float i=edge(B,C,q)/area,j=edge(C,A,q)/area,k=1-i-j;
                    if(min(i,min(j,k))<-.00002f)continue;
                    float depth=A.z*i+B.z*j+C.z*k;
                    auto& px=pixels[y*w+x];
                    if(px.depth>0 && depth>=px.depth)continue;
                    V p=a.world*i+b.world*j+c.world*k;
                    V norm=unit(a.normal*i+b.normal*j+c.normal*k);
                    V flow=a.flow*i+b.flow*j+c.flow*k;
                    auto interp=[&](float Cell::*key){
                        return g.c[tri[0]].*key*i+g.c[tri[1]].*key*j+g.c[tri[2]].*key*k;
                    };
                    px.depth=depth; px.normal=norm;px.mx=flow.x;px.my=flow.y;
                    px.beauty=shade(g,cam,light,p,norm,t,interp(&Cell::surf)-interp(&Cell::bed),
                                    interp(&Cell::wet),interp(&Cell::rock),interp(&Cell::foam),px.clay);
                }
            }
        }
    };
    vector<std::thread> workers;
    for(int i=1;i<threads;i++)workers.emplace_back(work,i);
    work(0);
    for(auto& th:workers)th.join();
    for(const auto& p:pixels)if(!(p.depth>0))
        throw std::runtime_error("Camera sees outside grid. Reduce width, tilt or drift");
    std::ofstream dst(argv[3],std::ios::binary);
    if(!dst.write(reinterpret_cast<const char*>(pixels.data()),pixels.size()*sizeof(Pixel)))
        throw std::runtime_error("Cannot write passes");
    return 0;
} catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
