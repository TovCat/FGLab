"""Independent world-coordinate line layers for crystal axes and energy networks."""
import numpy as np
from matplotlib.artist import Artist
from matplotlib.colors import to_rgba

COLORS=('#c74d4d','#34876b','#397ec1')


def network_lines(summary):
    centers=np.asarray(summary['centers_a'],float);pairs=summary['pairs']
    maximum=max([abs(p['energy']['total_kjmol']) for p in pairs]+[1e-10]);lines=[];colors=[];widths=[]
    for pair in pairs:
        a=centers[pair['i']];e=pair['energy']['total_kjmol']
        lines.append([a,a+np.asarray(pair['displacement_a'])]);colors.append(to_rgba('#3579c2' if e<0 else '#d34b45'));widths.append(max(.5,8*np.sqrt(abs(e)/maximum)))
    return np.asarray(lines,float).reshape(-1,2,3),np.asarray(colors).reshape(-1,4),np.asarray(widths)


def crystal_axes(cell):
    """True direct lattice vectors in angstrom, from the cell origin."""
    cell=np.asarray(cell,float)
    return np.stack([np.zeros((3,3)),cell],axis=1),np.array([to_rgba(c) for c in COLORS]),np.full(3,2.),[(p,label,c) for p,label,c in zip(cell,'abc',COLORS)]


def sync_layers(owner):
    lines=[];colors=[];widths=[];labels=[];origin=np.asarray(getattr(owner,'origin',None) if getattr(owner,'origin',None) is not None else [0,0,0])
    network=getattr(owner,'network_layer',None)
    cylinders=(np.empty((0,2,3)),np.empty(0),np.empty((0,4)))
    if network is not None and getattr(owner,'crystal_context',None):
        from .network_display import cylinders as build
        l,r,c,energies=build(network,owner.crystal_context[0],getattr(owner,'visible_instances',[]),getattr(owner,'network_radius_scale',1.),getattr(owner,'network_component','total_kjmol'))
        cylinders=(l-origin,r,c);owner.network_energies=energies
    owner.cylinder_layer=cylinders
    cell=None
    if getattr(owner,'crystal_context',None):cell=owner.crystal_context[0].cell
    elif getattr(owner,'_crystal_cell',None) is not None:cell=owner._crystal_cell
    if cell is not None and getattr(owner,'show_crystal_axes',False):
        l,c,w,t=crystal_axes(cell);lines.extend(l-origin);colors.extend(c);widths.extend(w);labels=[(p-origin,name,color) for p,name,color in t]
    extra=getattr(owner,'extra_world_lines',None)
    if extra is not None:
        l,c,w=extra;lines.extend(np.asarray(l)-origin);colors.extend(c);widths.extend(w)
    labels.extend((np.asarray(p)-origin,text,color) for p,text,color in getattr(owner,'extra_world_labels',[]))
    owner.world_lines=(np.asarray(lines,float).reshape(-1,2,3),np.asarray(colors).reshape(-1,4),np.asarray(widths));owner.world_labels=labels
    if getattr(owner,'gl_view',None):
        owner.gl_view.scene.vector_mesh=getattr(owner,'vector_mesh',None);owner.gl_view.scene.world_lines=owner.world_lines;owner.gl_view.scene.world_labels=labels
        owner.gl_view.current();owner.gl_view.scene.set_cylinders(*cylinders)
    if hasattr(owner,'scene'):
        owner.scene.set_vectors(getattr(owner,'vector_mesh',None))
        owner.scene.set_cylinders(*cylinders)
    if hasattr(owner,'canvas') and not hasattr(owner,'world_artist'):
        axis=getattr(owner,'axis',None) or getattr(owner,'ax3',None)
        if axis is not None:owner.world_artist=WorldLines(owner);axis.add_artist(owner.world_artist)
    owner.redraw()


class WorldLines(Artist):
    def __init__(self,owner):super().__init__();self.owner=owner;self.set_zorder(4)
    def draw(self,renderer):
        from matplotlib.path import Path
        from matplotlib.transforms import IdentityTransform
        from matplotlib.font_manager import FontProperties
        layer=getattr(self.owner,'world_lines',None)
        if layer is None:return
        camera=self.owner.camera;box=self.axes.bbox
        def project(points):
            p,_=camera.project(points,box.width,box.height);p[:,0]+=box.x0;p[:,1]=box.y1-p[:,1];return p
        points,colors,widths=layer
        if len(points):
            pixels=project(points.reshape(-1,3)).reshape(-1,2,2)
            gc=renderer.new_gc();gc.set_clip_rectangle(box)
            for line,color,width in zip(pixels,colors,widths):gc.set_foreground(color);gc.set_linewidth(width);renderer.draw_path(gc,Path(line),IdentityTransform())
            gc.restore()
        for point,name,color in getattr(self.owner,'world_labels',[]):
            p=project(np.array([point]))[0]+[4,4];gc=renderer.new_gc();gc.set_clip_rectangle(box);gc.set_foreground(color)
            y=renderer.height-p[1] if renderer.flipy() else p[1]
            renderer.draw_text(gc,p[0],y,name,FontProperties(size=11,weight='bold'),0);gc.restore()
