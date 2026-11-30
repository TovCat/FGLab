"""GLSL 330 only. Lighting matches render_mesh.lit_colors (legacy palette)."""
MESH_VERTEX='''#version 330 core
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec4 color;
uniform mat4 projection, view, model, normal_model;
out vec3 N; out vec4 C; out float edge;
void main(){ mat4 mv=view*model; gl_Position=projection*(view*(model*vec4(position,1)));
 N=mat3(normal_model)*normal; C=color; edge=0; }
'''
INSTANCE_VERTEX='''#version 330 core
layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec4 color;
layout(location=3) in mat4 instance;
uniform mat4 projection, view, model, normal_model;
out vec3 N; out vec4 C; out float edge;
void main(){ mat4 mv=view*model*instance; gl_Position=projection*(view*(model*(instance*vec4(position,1))));
 vec3 scale2=vec3(dot(instance[0].xyz,instance[0].xyz),dot(instance[1].xyz,instance[1].xyz),dot(instance[2].xyz,instance[2].xyz));
 N=mat3(normal_model)*(mat3(instance)*(normal/max(scale2,vec3(1e-30)))); C=color; edge=0; }
'''
FRAGMENT='''#version 330 core
in vec3 N; in vec4 C; in float edge;
uniform int pass_kind, line_mode;
uniform vec3 light_direction;uniform float ambient_strength,diffuse_strength;
out vec4 output_color;
void main(){
 float alpha=C.a;
 if(line_mode!=0){ alpha*=1.0-smoothstep(1.0-fwidth(edge),1.0,abs(edge)); }
 if(alpha<=0.00001) discard;
 vec3 rgb=C.rgb;
 if(dot(N,N)>0.00000001){
  vec3 n=normalize(N); if(n.z<0) n=-n;
  vec3 light=normalize(light_direction); vec3 halfway=normalize(light+vec3(0,0,1));
  rgb=clamp(rgb*(ambient_strength+diffuse_strength*max(dot(n,light),0))+.22*pow(max(dot(n,halfway),0),44),0,1);
 }
 if(pass_kind==3){output_color=vec4(rgb,alpha);}
 else if(pass_kind==0){ if(alpha<.999) discard; output_color=vec4(rgb,1); }
 else {
  if(alpha>=.999) discard;
  if(pass_kind==1){
   float weight=clamp(pow(min(1.0,alpha*10.0)+.01,3.0)*10.0*pow(1.0-gl_FragCoord.z*.9,3.0),.0001,3.0);
   output_color=vec4(rgb*alpha,alpha)*weight;
  } else output_color=vec4(alpha);
 }
}
'''
LINE_VERTEX='''#version 330 core
layout(location=0) in vec3 position;
layout(location=1) in float width;
layout(location=2) in vec4 color;
uniform mat4 projection,view,model;
out vec4 line_color;out float line_width;
void main(){gl_Position=projection*view*model*vec4(position,1);line_color=color;line_width=width;}
'''
LINE_GEOMETRY='''#version 330 core
layout(lines) in;layout(triangle_strip,max_vertices=4) out;
in vec4 line_color[];in float line_width[];
out vec3 N;out vec4 C;out float edge;
uniform vec2 viewport;
void main(){
 vec4 a=gl_in[0].gl_Position,b=gl_in[1].gl_Position;
 vec2 direction=(b.xy/b.w-a.xy/a.w)*viewport;
 if(length(direction)<.000001) return;
 vec2 perp=normalize(vec2(-direction.y,direction.x));
 for(int i=0;i<4;i++){
  int endpoint=i/2;float side=(i%2==0)?-1.0:1.0;vec4 p=endpoint==0?a:b;
  float halfwidth=max(.5,line_width[endpoint]*.5)+.5;
  p.xy+=perp*side*halfwidth*2.0/viewport*p.w;
  gl_Position=p; N=vec3(0); C=line_color[endpoint];edge=side;EmitVertex();
 }EndPrimitive();
}
'''
SCREEN_VERTEX='''#version 330 core
out vec2 uv;
void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);uv=p;gl_Position=vec4(p*2-1,0,1);}
'''
COMPOSITE='''#version 330 core
uniform sampler2DMS opaque_tex,accum_tex,reveal_tex;
uniform int samples,use_oit;
out vec4 output_color;
void main(){
 ivec2 p=ivec2(gl_FragCoord.xy);vec3 result=vec3(0);
 for(int s=0;s<samples;s++){
  vec3 base=texelFetch(opaque_tex,p,s).rgb;
  if(use_oit==0){result+=base;continue;}
  vec4 accum=texelFetch(accum_tex,p,s);
  float reveal=clamp(texelFetch(reveal_tex,p,s).r,0,1);
  vec3 color=accum.rgb/max(accum.a,.00001);
  result+=color*(1-reveal)+base*reveal;
 }output_color=vec4(result/float(samples),1);
}
'''
LABEL_VERTEX='''#version 330 core
layout(location=0) in vec2 position;layout(location=1) in vec2 texcoord;
uniform vec2 viewport;out vec2 uv;
void main(){uv=texcoord;gl_Position=vec4(position/viewport*2-1,0,1);}
'''
LABEL_FRAGMENT='''#version 330 core
uniform sampler2D image;in vec2 uv;out vec4 output_color;
void main(){output_color=texture(image,uv);}
'''
