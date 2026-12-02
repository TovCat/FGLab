"""Viewport-only normal, lighting and capped-cylinder geometry helpers."""
import numpy as np

# CrystalExplorer commit cbab1fa..., isosurface_parameters.h. OCC --separation
# accepts angstrom and converts to bohr internally, not the other way around.
CE_RESOLUTIONS={'Very Low':1.5,'Low':.8,'Medium':.5,'High':.2,'Very High':.15,'Unreasonably High':.05}
DEFAULT_BLUR_A=.2
MAX_BLUR_A=2.


def triangle_normals(triangles):
    """Area-weighted smooth normals; weld for lighting only, never move vertices."""
    tri=np.asarray(triangles,float).reshape(-1,3,3)
    if not len(tri):return tri.copy()
    _,inverse=np.unique(np.round(tri.reshape(-1,3),7),axis=0,return_inverse=True)
    faces=inverse.reshape(-1,3);cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]);n=np.zeros((int(inverse.max())+1,3))
    for i in range(3):np.add.at(n,faces[:,i],cross)
    n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-30)
    return n[faces]


def lit_colors(colors,normals,rotation,settings=None):
    """Two-sided diffuse light plus restrained Blinn highlights, camera-fixed."""
    colors=np.asarray(colors).copy()
    if normals is None:return colors
    normal=np.asarray(normals)@np.asarray(rotation).T
    valid=np.linalg.norm(normal,axis=-1)>1e-8
    normal=np.where((normal[...,2]<0)[...,None],-normal,normal)
    settings=settings or {};light=np.array(settings.get('direction',[.35,.45,1.]));light/=np.linalg.norm(light)
    halfway=light+[0,0,1];halfway/=np.linalg.norm(halfway)
    diffuse=np.clip(normal@light,0,1);shine=np.clip(normal@halfway,0,1)**44*.22
    shaded=np.clip(colors[...,:3]*(settings.get('ambient',.55)+.45*settings.get('brightness',1.)*diffuse[...,None])+shine[...,None],0,1)
    colors[...,:3]=np.where(valid[...,None],shaded,colors[...,:3])
    return colors


def cylinder_mesh(lines,radii,colors,detail=24):
    """Capped cylinders, radii in angstrom; cached by callers outside draw()."""
    triangles=[];normals=[];rgba=[];angles=np.arange(detail)*2*np.pi/detail
    for (a,b),radius,color in zip(np.asarray(lines,float).reshape(-1,2,3),radii,colors):
        axis=b-a;length=np.linalg.norm(axis)
        if length<1e-10 or radius<=0:continue
        axis/=length;u=np.cross(axis,[0,0,1] if abs(axis[2])<.9 else [0,1,0]);u/=np.linalg.norm(u);v=np.cross(axis,u)
        radial=np.cos(angles)[:,None]*u+np.sin(angles)[:,None]*v;next_r=np.roll(radial,-1,axis=0)
        x=a+radius*radial;y=b+radius*radial;xx=a+radius*next_r;yy=b+radius*next_r
        tri=np.r_[np.stack([x,xx,yy],axis=1),np.stack([x,yy,y],axis=1),np.stack([np.tile(a,(detail,1)),xx,x],axis=1),np.stack([np.tile(b,(detail,1)),y,yy],axis=1)]
        normal=np.r_[np.stack([radial,next_r,next_r],axis=1),np.stack([radial,next_r,radial],axis=1),np.tile(-axis,(detail,3,1)),np.tile(axis,(detail,3,1))]
        triangles.append(tri);normals.append(normal);rgba.append(np.tile(color,(len(tri),3,1)))
    if not triangles:return np.empty((0,3,3)),np.empty((0,3,4)),np.empty((0,3,3))
    return np.concatenate(triangles),np.concatenate(rgba),np.concatenate(normals)


def arrow_mesh(endpoints,detail=24,color=(.655,.165,.847,1.),*,shaft_radius=None):
    """Thin capped cylinder and closed cone, all dimensions in world units."""
    a,b=np.asarray(endpoints,float);direction=b-a;length=np.linalg.norm(direction)
    empty=(np.empty((0,3,3)),np.empty((0,3,4)),np.empty((0,3,3)))
    if not np.isfinite([a,b]).all() or length<1e-10:return empty
    u=direction/length;head=min(.45,length*.25);radius=min(.045,length*.022) if shaft_radius is None else float(shaft_radius);cone_radius=radius*2.8;base=b-u*head
    tri,rgba,normals=cylinder_mesh([[a,base]],[radius],[color],detail)
    v=np.cross(u,[0,0,1] if abs(u[2])<.9 else [0,1,0]);v/=np.linalg.norm(v);w=np.cross(u,v);angles=np.arange(detail)*2*np.pi/detail;radial=np.cos(angles)[:,None]*v+np.sin(angles)[:,None]*w;ring=base+cone_radius*radial;following=np.roll(ring,-1,axis=0);side=radial*head+u*cone_radius;side/=np.linalg.norm(side,axis=1)[:,None];sn=np.roll(side,-1,axis=0);tipnorm=side+sn;tipnorm/=np.linalg.norm(tipnorm,axis=1)[:,None]
    cone=np.r_[np.stack([ring,following,np.tile(b,(detail,1))],axis=1),np.stack([np.tile(base,(detail,1)),following,ring],axis=1)];cn=np.r_[np.stack([side,sn,tipnorm],axis=1),np.tile(-u,(detail,3,1))]
    return np.r_[tri,cone],np.r_[rgba,np.tile(color,(len(cone),3,1))],np.r_[normals,cn]
