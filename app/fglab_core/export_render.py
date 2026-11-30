"""Tiled PNG rendering through the existing Core backend / CPU reserve."""
import ctypes as ct
import numpy as np
from PIL import Image

class OutputTarget:
    def __init__(self,resources,width,height):
        self.r=resources;self.g=resources.gl;self.fbo=self.texture=0;self.bytes=0;g=self.g;size=width*height*4;resources.reserve(size)
        try:
            self.bytes=size;resources.external+=size;self.texture=resources.new('Textures');g.glBindTexture(0x0de1,self.texture);g.glTexImage2D(0x0de1,0,0x8058,width,height,0,0x1908,0x1401,None);g.glTexParameteri(0x0de1,0x2801,0x2600);g.glTexParameteri(0x0de1,0x2800,0x2600);self.fbo=resources.new('Framebuffers');g.glBindFramebuffer(0x8d40,self.fbo);g.glFramebufferTexture2D(0x8d40,0x8ce0,0x0de1,self.texture,0)
            if g.glCheckFramebufferStatus(0x8d40)!=0x8cd5:raise OSError('Неполный выходной framebuffer.')
            g.check('offscreen output')
        except Exception:self.close();raise
        finally:g.glBindFramebuffer(0x8d40,0)
    def close(self):
        if not self.r.deleted:
            self.g.glBindFramebuffer(0x8d40,0);self.r.delete('Framebuffers',self.fbo);self.r.delete('Textures',self.texture);self.r.external=max(0,self.r.external-self.bytes)
        self.bytes=0;self.fbo=self.texture=0

class TiledImage:
    """One bounded tile per Tk callback; the GUI remains responsive to cancel."""
    def __init__(self,scene,size,scale=1,supersampling=1,tile=768):
        from .geometry_memory import require_memory
        self.scene=scene;self.width,self.height=[int(round(v*scale)) for v in size];self.ss=int(supersampling);self.fullw=self.width*self.ss;self.fullh=self.height*self.ss
        require_memory(self.fullw*self.fullh*8,'Экспорт изображения 3D')
        self.tile=min(tile,scene.targets.max_size,self.fullw,self.fullh);self.image=Image.new('RGB',(self.fullw,self.fullh),'white');self.target=OutputTarget(scene.resources,self.tile,self.tile);self.old=scene.camera.snapshot();self.center=scene.camera.center.copy();self.half=scene.camera.half_height;self.rotation=scene.camera.rotation();self.old_hide=getattr(scene,'hide_annotations',False);self.old_scale=scene.render_scale;self.size=size;self.scale=scale;self.x=self.y=0;self.closed=False
    def step(self):
        s=self.scene;side=self.tile;step=2*self.half/self.fullh;s.camera.half_height=self.half*side/self.fullh;s.camera.center=self.center+self.rotation.T@np.array([(self.x+side/2-self.fullw/2)*step,-(self.y+side/2-self.fullh/2)*step,0]);s.hide_annotations=True;s.render_scale=float(self.scale*self.ss)
        try:
            s.draw(side,side,output_fbo=self.target.fbo);tile=Image.fromarray(s.pixels()).convert('RGB');self.image.paste(tile.crop((0,0,min(side,self.fullw-self.x),min(side,self.fullh-self.y))),(self.x,self.y));self.x+=side
        finally:s.camera.restore(self.old);s.hide_annotations=self.old_hide;s.render_scale=self.old_scale
        if self.x>=self.fullw:self.x=0;self.y+=side
        return self.y>=self.fullh
    def finish(self):
        self.close();image=self.image.resize((self.width,self.height),Image.Resampling.LANCZOS) if self.ss>1 else self.image
        from .view_export import decorate_gl
        decorate_gl(image,self.scene,self.scale);return image
    def close(self):
        if self.closed:return
        self.closed=True;self.scene.camera.restore(self.old);self.scene.hide_annotations=self.old_hide;self.scene.render_scale=self.old_scale;self.target.close()

def atomic_image(path,render,cancel):
    """Publish only a complete, uncancelled image, including overwrite cases."""
    from pathlib import Path
    import uuid
    path=Path(path);temporary=path.with_name('.'+path.stem+'-'+uuid.uuid4().hex+path.suffix)
    try:
        if cancel.is_set():return
        render(temporary)
        if not cancel.is_set():temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)

def cpu_image(document,camera,size,scale):
    from types import SimpleNamespace
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from .scene import MolecularScene
    from .scene_snapshot import apply
    from .camera import Camera
    from .view_input import camera_projection
    from .view_layers import WorldLines
    from .annotations import AtomLabels
    from .geometry_memory import require_memory
    from .plot_export import RENDER_LOCK
    require_memory(int(size[0]*size[1]*scale*scale*12),'CPU PNG')
    with RENDER_LOCK:
        figure=Figure(figsize=(size[0]/100,size[1]/100),dpi=100*scale,facecolor='white');axis=figure.add_subplot(111,projection='3d');axis.set_axis_off();figure.subplots_adjust(0,0,1,1);c=Camera();c.restore(camera);axis._fglab_camera=c;axis.get_proj=lambda:camera_projection(c,axis);axis.apply_aspect=lambda position=None:axis._set_position(axis.get_position(original=True),which='active');scene=MolecularScene();scene.camera=c;apply(scene,document,restore_camera=False);axis.add_artist(scene);labels=AtomLabels(scene);labels.indices=list(range(len(scene.guest_xyz))) if document['style']['numbering'] else document['selected'] if document['style']['selection_labels'] else [];labels.selected=document['selected'];axis.add_artist(labels)
        owner=SimpleNamespace(camera=c,world_lines=document['world_lines'],world_labels=document['world_labels']);axis.add_artist(WorldLines(owner));canvas=FigureCanvasAgg(figure);canvas.draw();return Image.fromarray(np.asarray(canvas.buffer_rgba()).copy())
