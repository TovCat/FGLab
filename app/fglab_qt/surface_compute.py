"""Detached preparation of original slab/pose/potential data for Qt."""
from collections import OrderedDict
from concurrent.futures import CancelledError
from pathlib import Path
from threading import RLock
import copy
import numpy as np
from fglab_core.models import Settings,BOHR
from fglab_core.scene_snapshot import prepare

def check(cancel):
    if cancel.is_set():raise CancelledError()

class SurfaceCache:
    def __init__(self):self.crystals=OrderedDict();self.surfaces=OrderedDict();self.lock=RLock()
    def crystal(self,settings,cancel):
        from fglab_core.crystal import read_crystal
        check(cancel);path=Path(settings.cif);s=path.stat();key=(str(path.resolve()),s.st_mtime_ns,s.st_size,settings.block,settings.bond_scale)
        with self.lock:
            if key not in self.crystals:self.crystals[key]=read_crystal(path,settings.block,settings.bond_scale)
            value=self.crystals[key];self.crystals.move_to_end(key)
            while len(self.crystals)>2:self.crystals.popitem(last=False)
        check(cancel);return key,value
    def docking(self,settings,repeats,cancel):
        from fglab_core.docking import build_surface
        from scipy.spatial import cKDTree
        ck,crystal=self.crystal(settings,cancel);key=(ck,settings.surface,settings.side,settings.layers,(settings.h,settings.k,settings.l),settings.termination,settings.termination_mode)
        with self.lock:
            surface=self.surfaces.get(key)
            if surface is None:
                surface=build_surface(settings.cif,settings.surface,settings.side,settings.layers,settings.bond_scale,settings.block,(settings.h,settings.k,settings.l),settings.termination,settings.termination_mode,crystal=crystal);self.surfaces[key]=surface
                while len(self.surfaces)>4 or sum(v.xyz.nbytes+v.bonds.nbytes+len(v.elements)*120 for v in self.surfaces.values())>32*1024**2:self.surfaces.popitem(last=False)
            else:self.surfaces.move_to_end(key)
        check(cancel);tiled=surface.tiled(*repeats);check(cancel)
        return surface,crystal,tiled,cKDTree(tiled[1])

def docking_scene(surface,tiled,guest=None,pose=None,guest_bonds=None,selected=()):
    from fglab_core.scene import MolecularScene
    from fglab_core.scene_snapshot import capture
    from fglab_core.camera import Camera
    scene=MolecularScene();scene.camera=Camera();elements,xyz,bonds=tiled
    # This caller supplies the actual repeat border, independently of molecule extents.
    scene.set_host(elements,xyz,bonds,[])
    if guest is not None:scene.set_guest(guest.elements,pose.transformed(guest),guest_bonds,selected)
    return prepare(capture(scene),detached=True)

def cell_outlines(surface,repeats):
    v1,v2=surface.lattice*np.asarray(repeats)[:,None];border=np.array([[0,0],v1,v1+v2,v2,[0,0]])
    out=[(np.column_stack([border,np.zeros(5)]),'#176e79')]
    if surface.face=='hkl' and abs(surface.cut_plane_z_a)>1e-8:out.append((np.column_stack([border,np.full(5,surface.cut_plane_z_a)]),'#c68625'))
    return out

def with_outlines(document,outlines):
    # Exactly the host-cell polyline representation consumed by MolecularScene.
    document=copy.copy(document);document['outlines']=outlines
    return document

def potential_scene(cache,settings,repeats,data,stored,relief,alpha,cancel):
    from fglab_core.potential_geometry import slab_geometry,plane_mesh
    from fglab_core.potential_cache import identity
    from fglab_core.scene import MolecularScene
    from fglab_core.scene_snapshot import capture
    from fglab_core.camera import Camera
    from .original_surface import compatible_geometry
    _,crystal=cache.crystal(settings,cancel);molecule,bonds,slab=slab_geometry(crystal,settings,*repeats);check(cancel);live=identity(settings.to_dict(),crystal=crystal)
    scene=MolecularScene();scene.camera=Camera();scene.set_guest(molecule.elements,molecule.xyz,bonds,[]);scene.selection_labels=False
    matches=data is not None and stored is not None and compatible_geometry(live,stored)
    probe=None
    if matches:
        frame=np.asarray(data.summary.get('surface_frame_columns',slab.frame));height=float(data.summary.get('probe_z_a',slab.probe_z*BOHR));tri,colors,normals,samples=plane_mesh(data,frame,height,*repeats,relief,alpha,vertex_samples=True);scene.set_colored_surface(tri,colors,normals)
        probe={'values':samples,'units':'В'}
    check(cancel);document=capture(scene);document['probe']=probe
    return prepare(document,detached=True),crystal,slab,live,matches

def read_potential(store,folder,cancel,view=None):
    from fglab_core.maps import PotentialMap
    from fglab_core.potential_cache import stored_identity
    data=PotentialMap.load(folder);check(cancel)
    if not Path(folder).resolve().is_relative_to(store.root):
        from fglab_core.orca_policy import reject_removed_backend
        reject_removed_backend(data.summary)
    path=import_result_directory(store,folder,cancel);values=copy.deepcopy(data.summary.get('settings',{}));snapshot=path/'input.cif'
    if snapshot.is_file():
        import hashlib
        digest=hashlib.sha256(snapshot.read_bytes()).hexdigest();owned=next((r['path'] for r in store.geometries() if r['sha256']==digest),None);values['cif']=str(owned or store.import_input(snapshot))
    elif Path(values.get('cif','')).is_file():values['cif']=str(store.import_input(values['cif']))
    try:stored=stored_identity(path)
    except (OSError,ValueError,KeyError):stored=None
    current=(data.x,data.y,data.original)
    if view:
        from fglab_core.models import integer_value
        defaults={'m':values.get('repeats_x',1),'n':values.get('repeats_y',1),'nx':len(data.x),'ny':len(data.y)};parameters=[integer_value(view.get(k,v),k) for k,v in defaults.items()];current=data.expanded(*parameters)
    check(cancel);return path,data,stored,values,current

def import_result_directory(store,folder,cancel):
    """Same staged-copy/path rules as Qt molecule imports; publish atomically."""
    import os,json,shutil,uuid
    from fglab_core.project_store import atomic_json,paths
    from fglab_core.projects import project_name
    folder=Path(folder).resolve()
    if folder.is_relative_to(store.root):return folder
    staging=store.job()/'import-pending';target=store.root/'results'/(project_name('',folder.name)+'-'+uuid.uuid4().hex[:8])
    def copy_file(source,destination):
        with open(source,'rb') as reader,open(destination,'wb') as writer:
            while True:
                check(cancel);chunk=reader.read(1024*1024)
                if not chunk:break
                writer.write(chunk)
        shutil.copystat(source,destination);return destination
    try:
        check(cancel);shutil.copytree(folder,staging,copy_function=copy_file)
        for file in staging.rglob('*.json'):
            check(cancel)
            try:
                original=json.loads(file.read_text(encoding='utf8'));updated=paths(original,folder,target)
                if updated!=original:atomic_json(file,updated)
            except (ValueError,UnicodeError):continue
        check(cancel);os.replace(staging,target);return target
    finally:
        if staging.exists():shutil.rmtree(staging)
        try:staging.parent.rmdir()
        except OSError:pass
