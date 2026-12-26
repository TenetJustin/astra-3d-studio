// Camera-compensated anti-aliasing of world-stationary detail. Each input is
// an original RGB sample, never a previous filter result. Moving spray or
// highlights are rejected when the reprojected neighbourhood disagrees.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

using RGB=std::array<float,3>;
float error(RGB a,RGB b){
    return std::max({std::abs(a[0]-b[0]),std::abs(a[1]-b[1]),std::abs(a[2]-b[2])});
}
float mask(float delta,float lo,float hi){
    float f=std::clamp((hi-delta)/(hi-lo),0.f,1.f);
    return f*f*(3-2*f);
}

int main(int argc,char** argv)try{
    // Arguments: w h deltaX deltaY firstIndex lastIndex rgbStack destination
    if(argc!=9)throw std::runtime_error("Use scripts/surf_finish_temporal.py");
    int w=std::stoi(argv[1]),h=std::stoi(argv[2]),first=std::stoi(argv[5]),last=std::stoi(argv[6]);
    float dx=std::stof(argv[3]),dy=std::stof(argv[4]);
    if(w<16||w>8192||h<16||h>8192||first< -2||first>0||last<0||last>2||
       !std::isfinite(dx)||!std::isfinite(dy))throw std::runtime_error("Bad dimensions");
    int pixels=w*h;
    std::vector<uint8_t> input(size_t(3)*pixels*(last-first+1)),output(size_t(3)*pixels);
    std::ifstream src(argv[7],std::ios::binary);
    if(!src.read(reinterpret_cast<char*>(input.data()),input.size())||src.peek()!=EOF)
        throw std::runtime_error("Incomplete stack");
    std::copy_n(input.data()-3*first*pixels,3*pixels,output.data());
    auto point=[&](int x,int y,int d)->RGB{
        size_t i=3*((d-first)*pixels+y*w+x);
        return {float(input[i]),float(input[i+1]),float(input[i+2])};
    };
    // A 3x3 patch residual at the nearest four diagonals rejects false matches
    // between fast foam and similarly coloured dry sediment. Subpixel alignment
    // is exact for stationary geometry under the v1 orthographic camera.
    struct Shift {int i,j; float a,b;};
    std::array<Shift,5> shifts{};
    for(int d=first;d<=last;d++){
        float x=std::clamp(d*dx,-float(w),float(w)),y=std::clamp(d*dy,-float(h),float(h));
        int i=int(std::floor(x)),j=int(std::floor(y));
        shifts[d+2]={i,j,x-i,y-j};
    }
    // Three rows per time sample. Reuse diagonals instead of bilinearly
    // sampling the same neighbour five times for each overlapping patch.
    std::vector<float> residual(5*3*w);
    std::vector<RGB> aligned(5*3*w);
    for(int row=0;row<h;row++){
        for(int d=first;d<=last;d++){
            if(!d)continue;
            auto s=shifts[d+2];
            int j=row+s.j;
            if(j<0||j>=h-1)continue;
            int base=(3*(d+2)+row%3)*w;
            for(int x=std::max(0,-s.i);x<std::min(w,w-1-s.i);x++){
                int i=x+s.i;
                RGB a=point(i,j,d),b=point(i+1,j,d),c=point(i,j+1,d),e=point(i+1,j+1,d);
                for(int k=0;k<3;k++)
                    a[k]=(1-s.b)*((1-s.a)*a[k]+s.a*b[k])+s.b*((1-s.a)*c[k]+s.a*e[k]);
                aligned[base+x]=a;
                residual[base+x]=error(point(x,row,0),a);
            }
        }
        if(row<2)continue;
        int y=row-1;
        for(int x=1;x<w-1;x++){
            RGB acc=point(x,y,0);
            float total=1;
            for(int d=first;d<=last;d++){
                if(!d)continue;
                auto s=shifts[d+2];
                if(x+s.i<1 || x+s.i>=w-2 || y+s.j<1 || y+s.j>=h-2)continue;
                int base=3*(d+2)*w+x;
                int i=base+(y%3)*w,prev=base+((y-1)%3)*w,next=base+((y+1)%3)*w;
                float e=residual[prev-1]+residual[prev+1]+residual[next-1]+residual[next+1];
                float weight=mask(residual[i],12,28)*mask(e*.25f,9,24);
                // The admitted display-referred samples are locally similar.
                for(int k=0;k<3;k++)acc[k]+=aligned[i][k]*weight;
                total+=weight;
            }
            for(int k=0;k<3;k++)output[3*(y*w+x)+k]=uint8_t(std::round(acc[k]/total));
        }
    }
    std::ofstream dst(argv[8],std::ios::binary);
    if(!dst.write(reinterpret_cast<const char*>(output.data()),output.size()))
        throw std::runtime_error("Could not write temporal sample");
    return 0;
}catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
