"""CPU-only scene snapshots; never copy an OpenGL handle, Tk widget or callback."""
from copy import deepcopy
import numpy as np
from .camera import Camera

def capture(scene,owner=None,size=None):
    from .geometry_memory import require_memory
    seen=set()
    def bytes_of(value):
        if id(value) in seen:return 0
        seen.add(id(value))
        if isinstance(value,np.ndarray):return value.nbytes
        if isinstance(value,(list,tuple)):return sum(bytes_of(x) for x in value)
        if isinstance(value,dict):return sum(bytes_of(x) for x in value.values())
        return 0
    require_memory(sum(bytes_of(v) for v in vars(scene).values() if isinstance(v,(np.ndarray,list,tuple,dict)))*3,'Снимок 3D-сцены')
    camera=getattr(scene,'camera',None) or getattr(owner,'camera',None)
    if camera is None and getattr(scene,'axes',None) is not None:camera=getattr(scene.axes,'_fglab_camera',None)
    if camera is None:raise ValueError('Холст не содержит камеру FGLab.')
    d={'camera':camera.snapshot(),'size':tuple(size or (getattr(scene,'width',640),getattr(scene,'height',480))),'style':{k:deepcopy(getattr(scene,k,default)) for k,default in [('front_surface_only',False),('seamless_surface',False),('molecule_style','ball_stick'),('atom_scale',1.),('hide_hydrogens',False),('atom_colors',None),('sphere_detail',24),('bond_detail',12),('numbering',False),('selection_labels',True)]}}
    for group in ('host','guest'):
        elements=list(getattr(scene,group+'_elements',[]));xyz=np.array(getattr(scene,group+'_xyz',np.empty((0,3))),copy=True);bonds=np.array(getattr(scene,group+'_bonds',np.empty((0,2),int)),copy=True);d[group]=(elements,xyz,bonds)
    d['parts']=deepcopy(getattr(scene,'part_inputs',[]));d['pose']=np.array(getattr(scene,'pose',np.eye(4)),copy=True);d['selected']=list(getattr(scene,'selected',[]));d['host_selected']=list(getattr(scene,'host_selected',[]));d['outlines']=deepcopy(getattr(scene,'outlines',[]));d['light']=deepcopy(getattr(scene,'light_settings',{'direction':[.35,.45,1.],'ambient':.55,'brightness':1.}))
    if hasattr(scene,'isosurfaces'):
        d['isosurfaces']=deepcopy(scene.isosurfaces);d['iso_normals']=deepcopy(scene.iso_normals);d['mesh']=deepcopy(scene.custom_mesh);d['normals']=deepcopy(scene.custom_normals);d['vector_mesh']=deepcopy(scene.vector_mesh);d['dipole']=deepcopy(scene.dipole)
    else:
        d['isosurfaces']=[];d['iso_normals']=None;d['mesh']=(np.array(scene.planes,copy=True),np.array(scene.plane_vertex_colors if scene.plane_vertex_colors is not None else scene.plane_colors,copy=True));d['normals']=deepcopy(scene.plane_normals);d['vector_mesh']=tuple(np.array(x,copy=True) for x in (scene.vector_tri,scene.vector_colors,scene.vector_normals));d['dipole']=deepcopy(getattr(owner,'dipole',None))
        d['style']['numbering']=bool(getattr(getattr(owner,'numbering',None),'get',lambda:False)());d['style']['selection_labels']=getattr(owner,'selection_labels',True)
    d['aa']=int(getattr(getattr(scene,'aa',None),'level',4));d['surface_style']=getattr(scene,'surface_style','solid');d['cylinders']=deepcopy(getattr(scene,'cylinder_input',(np.empty((0,2,3)),np.empty(0),np.empty((0,4)))))
    d['world_lines']=deepcopy(getattr(scene,'world_lines',getattr(owner,'world_lines',None)));d['world_labels']=deepcopy(getattr(scene,'world_labels',getattr(owner,'world_labels',[])))
    layer=getattr(owner,'surface_scalar',None);d['scalar']=None
    if layer and d['mesh'] is not None:
        t=np.asarray(layer['triangles']);current=d['mesh'][0];origin=np.asarray(getattr(owner,'origin',[0,0,0]))
        if t.shape==current.shape and np.allclose(t-origin,current):
            from uuid import uuid4
            if 'probe_key' not in layer:layer['probe_key']=uuid4().hex
            d['scalar']={'values':np.array(layer['values'],copy=True),'style':deepcopy(layer['style']),
                         'units':layer.get('units',''),'probe_key':(layer['probe_key'],tuple(origin))}
    probe=getattr(owner,'surface_probe',None)
    if probe is not None and d['mesh'] is not None:
        d['probe']=deepcopy(probe)
    provider=getattr(owner,'complete_export_scene',None)
    if provider:provider(d)
    return d

def prepare(document, sigma=0.0, cancel=None, *, detached=False):
    """Heavy normal/index/scalar work happens before entering the GL context."""
    from .render_mesh import triangle_normals
    from .surface_mesh import vertex_rgba
    from .gl_buffers import Mesh
    from .surface_diffusion import smooth
    from .scalar_colors import rgba
    if cancel is not None and cancel.is_set():raise InterruptedError('Снимок отменён.')
    # Derived arrays are rebuilt below. Never copy stale mesh packets.
    source = {k:v for k,v in document.items() if k not in ('combined','prepared')}
    d = source if detached else deepcopy(source)
    tri = []
    col = []
    norm = []
    offset = 0
    for t, c in d['isosurfaces']:
        if not len(t):
            continue
        tri.append(t)
        col.append(np.tile(c, (len(t), 3, 1)))
        norm.append(triangle_normals(t) if d['iso_normals'] is None else d['iso_normals'][offset:offset + len(t)])
        offset += len(t)
    if d['mesh'] is not None:
        t, c = d['mesh']
        c = vertex_rgba(c, len(t))
        if sigma and d['scalar'] is not None:
            values = smooth(t, d['scalar']['values'], sigma, preserve_seams=True)
            c = rgba(values, d['scalar']['style'], 1.0)
            c[..., 3] = vertex_rgba(d['mesh'][1], len(t))[..., 3]
            d['mesh'] = (t, c)
        tri.append(t)
        col.append(c)
        norm.append(triangle_normals(t) if d['normals'] is None else d['normals'])
    t = tri[0] if len(tri) == 1 else np.concatenate(tri) if tri else np.empty((0, 3, 3))
    c = col[0] if len(col) == 1 else np.concatenate(col) if col else np.empty((0, 3, 4))
    n = norm[0] if len(norm) == 1 else np.concatenate(norm) if norm else np.empty((0, 3, 3))
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Снимок отменён.')
    d['combined'] = (t, c, n)
    opaque = np.all(c[..., 3] >= 0.999, axis=1)
    # A whole pass needs no boolean-index copy. Preserve original primitive order.
    all_faces, no_faces = slice(None), slice(0, 0)
    if not opaque.any(): groups = (no_faces, all_faces)
    elif opaque.all(): groups = (all_faces, no_faces)
    else: groups = (opaque, ~opaque)
    d['prepared'] = [Mesh.prepare(t[g].reshape(-1,3), c[g].reshape(-1,4), n[g].reshape(-1,3)) for g in groups]
    return d

def apply(scene,d,*,restore_camera=True):
    scene.front_surface_only=bool(d['style'].get('front_surface_only',False))
    for key,value in d['style'].items():setattr(scene,key,deepcopy(value))
    scene.light_settings=deepcopy(d['light']);scene.set_host(*d['host'],outlines=d['outlines'])
    if hasattr(scene,'set_guest_parts') and d['parts']:scene.set_guest_parts(d['parts'],selected=d['selected'])
    else:
        elements,xyz,bonds=d['guest'];xyz=xyz@d['pose'][:3,:3].T+d['pose'][:3,3] if not hasattr(scene,'pose') else xyz;scene.set_guest(elements,xyz,bonds,selected=d['selected'])
    if hasattr(scene,'pose') and not d['parts']:scene.pose=d['pose'].copy()
    scene.host_selected=deepcopy(d['host_selected'])
    if hasattr(scene,'set_host_selection'):scene.set_host_selection(d['host_selected'])
    t,c,n=d['combined']
    if hasattr(scene,'custom_mesh'):
        scene.set_isosurfaces([],[])
        scene.isosurfaces=deepcopy(d['isosurfaces']);scene.iso_normals=deepcopy(d['iso_normals'])
        from .camera import bounds_corners
        layer_bounds = [bounds_corners(a) for a, _ in d['isosurfaces'] if len(a)]
        scene._iso_bounds = bounds_corners(np.concatenate(layer_bounds) if layer_bounds else [])
        scene.custom_mesh=d['mesh'];scene.custom_normals=d['normals'];scene.surface_style=d['surface_style'];scene._surface_prepared=d['prepared'] if d['surface_style']!='wireframe' else None;scene.vector_mesh=d['vector_mesh'];scene.dipole=d['dipole']
    else:
        scene.set_colored_surface(t,c,n,d['surface_style']);scene.set_vectors(d['vector_mesh']);scene.set_dipole(d['dipole'])
    scene.set_cylinders(*d['cylinders']);scene.world_lines=deepcopy(d['world_lines']);scene.world_labels=deepcopy(d['world_labels'])
    if restore_camera:
        if not hasattr(scene,'camera'):scene.camera=Camera()
        scene.camera.restore(d['camera'])
