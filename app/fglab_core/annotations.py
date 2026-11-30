"""Screen-facing numeric labels, with atom occlusion tests shared by both views."""
import numpy as np
from matplotlib.artist import Artist
from matplotlib.font_manager import FontProperties
from matplotlib import patheffects

def label_candidates(pixels,indices,width,height,limit=160,selected=()):
    """Bound dense labels without changing atoms, meshes or picking identities."""
    pixels=np.asarray(pixels);selected=set(selected)
    ids=[int(i) for i in indices if 0<=i<len(pixels) and 8<=pixels[i,0]<=width-8 and 8<=pixels[i,1]<=height-8]
    ids.sort(key=lambda i:(i not in selected,i))
    return ids[:limit]

def visible_labels(pixels,depth,radii,indices):
    pixels=np.asarray(pixels);depth=np.asarray(depth);radii=np.asarray(radii)
    visible=[]
    for i in indices:
        d=np.linalg.norm(pixels-pixels[i],axis=1)
        hidden=(depth>depth[i]+1e-6)&(d<radii*.90)
        if not np.any(hidden):visible.append(i)
    return visible

def label_positions(pixels,indices,sizes):
    """Place readable labels near their atoms while avoiding text-text overlap."""
    occupied=[];result={}
    for i in indices:
        p=np.asarray(pixels[i]);w,h=sizes[i];best=None
        for radius in (0,12,22,34,48,62):
            for angle in np.arange(0,360,30) if radius else [0]:
                pos=p+radius*np.array([np.cos(np.deg2rad(angle)),np.sin(np.deg2rad(angle))]);box=(pos[0]-w/2-2,pos[1]-h/2-2,pos[0]+w/2+2,pos[1]+h/2+2)
                if any(box[0]<b[2] and box[2]>b[0] and box[1]<b[3] and box[3]>b[1] for b in occupied):continue
                best=(pos,box);break
            if best is not None:break
        if best is None:best=(p,(p[0]-w/2,p[1]-h/2,p[0]+w/2,p[1]+h/2))
        result[i]=best[0];occupied.append(best[1])
    return result

class AtomLabels(Artist):
    def __init__(self,scene):
        super().__init__();self.scene=scene;self.indices=[];self.selected=[];self.set_zorder(5)
    def draw(self,renderer):
        if not self.indices:return
        p,z=self.scene.project(self.scene.guest_xyz,self.axes.get_proj())
        radii=renderer.points_to_pixels(np.sqrt(self.scene.sizes[-len(p):]/np.pi))
        selected=set(self.selected);font=FontProperties(family='DejaVu Sans',size=11,weight='bold')
        relative=p-[self.axes.bbox.x0,self.axes.bbox.y0]
        candidates=label_candidates(relative,self.indices,self.axes.bbox.width,self.axes.bbox.height,selected=self.selected)
        ids=visible_labels(p,-z,radii,candidates)
        sizes={i:renderer.get_text_width_height_descent(str(i+1),font,False)[:2] for i in ids}
        positions=label_positions(p,ids,sizes)
        for i in ids:
            pos=positions[i]
            text=str(i+1);width,height,descent=renderer.get_text_width_height_descent(text,font,False)
            gc=renderer.new_gc();gc.set_foreground('#243747');gc.set_clip_rectangle(self.axes.bbox)
            effect=patheffects.withStroke(linewidth=3,foreground='#fff000' if i in selected else 'white')
            from matplotlib.patheffects import PathEffectRenderer
            r=PathEffectRenderer([effect,patheffects.Normal()],renderer)
            if np.linalg.norm(pos-p[i])>8:
                from matplotlib.path import Path
                from matplotlib.transforms import IdentityTransform
                gc.set_foreground('#8a9aa2');gc.set_linewidth(.6);renderer.draw_path(gc,Path([p[i],pos]),IdentityTransform());gc.set_foreground('#243747')
            y=pos[1]+height/2
            if renderer.flipy():y=renderer.height-y
            r.draw_text(gc,pos[0]-width/2,y,text,font,0,False);gc.restore()

def font_image(text,selected=False):
    from PIL import Image,ImageDraw,ImageFont
    import os
    candidates=[os.path.join(os.environ.get('WINDIR','C:/Windows'),'Fonts','segoeuib.ttf'),'/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']
    font=None
    for p in candidates:
        try:font=ImageFont.truetype(p,17);break
        except OSError:pass
    font=font or ImageFont.load_default()
    box=font.getbbox(text);w=box[2]-box[0]+8;h=box[3]-box[1]+8
    image=Image.new('RGBA',(w,h));draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((0,0,w-1,h-1),radius=4,fill=(255,240,0,245) if selected else (255,255,255,225))
    draw.text((4-box[0],4-box[1]),text,font=font,fill=(15,43,58,255))
    return np.ascontiguousarray(np.asarray(image)[::-1])

class OrientationAxes(Artist):
    """Screen-sized Cartesian triad; uses the same orientation on every backend."""
    def __init__(self,camera):
        super().__init__();self.camera=camera;self.set_zorder(9)
    def draw(self,renderer):
        from matplotlib.path import Path
        from matplotlib.transforms import IdentityTransform
        origin=np.array([self.axes.bbox.x0+38,self.axes.bbox.y0+38])
        rotation=self.camera.rotation();font=FontProperties(size=9,weight='bold')
        for i,(name,color) in enumerate(zip('XYZ',('#c74d4d','#34876b','#397ec1'))):
            end=origin+rotation[:2,i]*25
            gc=renderer.new_gc();gc.set_foreground(color);gc.set_linewidth(1.8);gc.set_clip_rectangle(self.axes.bbox)
            renderer.draw_path(gc,Path([origin,end]),IdentityTransform())
            pos=end+np.array([3,3]);y=renderer.height-pos[1] if renderer.flipy() else pos[1]
            renderer.draw_text(gc,pos[0],y,name,font,0);gc.restore()
