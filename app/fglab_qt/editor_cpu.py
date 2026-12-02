# Derived from geometry_editor/cpu_drawing.py; default rendering unchanged.
"""Depth-sorted CPU viewport, optionally supersampled before Tk upload."""
from functools import lru_cache
import numpy as np
from fglab_core.colors import PALETTE
from fglab_core.molecular_style import atom_radii

@lru_cache(maxsize=24)
def font(size):
    from PIL import ImageFont
    from matplotlib import font_manager
    return ImageFont.truetype(font_manager.findfont('DejaVu Sans'),max(1,int(size)))


def picture(m,camera,lines,colors,width,height,selected=(),numbering=True,preview=None,factor=2,atom_colors=None,world_labels=(),dipole=None,world_vectors=(),molecule_style='ball_stick',atom_scale=1.,hide_hydrogens=False,world_axes=False):
    from PIL import Image,ImageDraw,ImageColor
    image=Image.new('RGB',(width*factor,height*factor),'white');draw=ImageDraw.Draw(image)
    if not m.atoms and not world_axes:return image.resize((width,height),Image.Resampling.LANCZOS) if factor>1 else image
    xy,z=camera.project(m.xyz,width,height);scale=height/(2*camera.half_height);radii=atom_radii(m.elements,molecule_style,atom_scale)*scale;objects=[];selected=set(selected)
    point=lambda p:tuple(float(x)*factor for x in p)
    box=lambda x,y,r:tuple(v*factor for v in (x-r,y-r,x+r,y+r))
    if len(lines):
        samples=np.linspace(lines[:,0,:],lines[:,1,:],5,axis=1)
        projected,depth=camera.project(samples.reshape(-1,3),width,height)
        projected=projected.reshape(-1,5,2);depth=depth.reshape(-1,5)
    else:projected=depth=()
    for p,d,color in zip(projected,depth,colors):
        for i in range(4):objects.append((float((d[i]+d[i+1])/2),'bond',(p[i],p[i+1],color)))
    for i,a in enumerate(m.atoms):
        if not hide_hydrogens or a.element!='H':objects.append((z[i],'atom',(i,a)))
    for endpoints in ([dipole] if dipole is not None else [])+list(world_vectors):
        from fglab_core.dipole_display import mesh
        from fglab_core.render_mesh import lit_colors,arrow_mesh
        tri,rgba,normals=(mesh if endpoints is dipole else arrow_mesh)(endpoints)
        rgba=lit_colors(rgba,normals,camera.rotation())
        for face,color in zip(tri,rgba):
            projected,depth=camera.project(face,width,height)
            objects.append((float(np.mean(depth)),'arrow',(projected,tuple(int(v*255) for v in color.mean(axis=0)[:3]))))
    if world_axes:
        from .world_axes import layers,AXIS_COLORS
        (segments,_,_),marks=layers(camera.half_height)
        projected,depth=camera.project(np.linspace(segments[:,0],segments[:,1],17,axis=1).reshape(-1,3),width,height)
        for points,z,color in zip(projected.reshape(3,17,2),depth.reshape(3,17),AXIS_COLORS):
            for i in range(16):objects.append(((z[i]+z[i+1])/2,'axis',(points[i],points[i+1],color)))
        world_labels=(*world_labels,*marks)
    for _,kind,data in sorted(objects,key=lambda item:item[0]):
        if kind=='arrow':
            projected,color=data;draw.polygon([point(p) for p in projected],fill=color)
        elif kind=='axis':
            p,q,color=data;draw.line((point(p),point(q)),fill=color,width=2*factor)
        elif kind=='bond':
            p,q,color=data;radius=max(2,scale*.095)/2;draw.line((point(p),point(q)),fill=color,width=max(1,round(radius*2*factor)))
            for x,y in (p,q):draw.ellipse(box(x,y,radius),fill=color)
        else:
            i,a=data;x,y=xy[i];r=max(3,radii[i]);active=a.id in selected
            if molecule_style=='wire':
                if numbering or active:draw.text(point((x+5,y-5)),f'{a.element}{a.id}',fill='#263c48',font=font(10*factor),anchor='ls')
                continue
            if active:draw.ellipse(box(x,y,r+4),outline='#168b88',width=2*factor)
            color=(atom_colors[i] if atom_colors is not None and len(atom_colors)==len(m.atoms) and atom_colors[i] is not None else PALETTE.get(a.element,'#a174c2'));draw.ellipse(box(x,y,r),fill=color,outline='#445b66',width=max(1,round(.7*factor)))
            light=tuple(round(v*.65+255*.35) for v in ImageColor.getrgb(color));draw.ellipse(tuple(v*factor for v in (x-r*.65,y-r*.72,x+r*.25,y+r*.18)),fill=light)
            if a.frozen:draw.rectangle(tuple(v*factor for v in (x+r-5,y-r-4,x+r+3,y-r+4)),fill='#c98e28',outline='white',width=factor)
            if numbering or active:draw.text(point((x+r+5,y-r-5)),f'{a.element}{a.id}'+(f'({a.charge:+d})' if a.charge else ''),fill='#263c48',font=font(10*factor),anchor='ls')
    if preview is not None:
        pts,_=camera.project(preview,width,height);delta=pts[1]-pts[0];length=np.linalg.norm(delta)
        for start in np.arange(0,length,8):
            a=pts[0]+delta*start/max(length,1e-9);b=pts[0]+delta*min(start+5,length)/max(length,1e-9);draw.line((point(a),point(b)),fill='#168b88',width=2*factor)
    for position,text,color in world_labels:
        projected,_=camera.project([position],width,height)
        draw.text(point(projected[0]+[6,-8]),text,fill=color,font=font(10*factor),anchor='ls')
    return image.resize((width,height),Image.Resampling.LANCZOS) if factor>1 else image
