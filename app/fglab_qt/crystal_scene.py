"""Native morphology/surface geometry prepared away from the Qt event thread."""
import copy
import numpy as np
from matplotlib import colormaps
from matplotlib.colors import to_rgba
from fglab_core.scene_snapshot import prepare
from fglab_core.render_mesh import triangle_normals
from .scene_viewport import empty_document
from .original_crystal import hkl_key,morphology

def lines(segments,colors,widths):return (np.asarray(segments,float).reshape(-1,2,3),np.asarray([to_rgba(c) for c in colors],float).reshape(-1,4),np.asarray(widths,float))

def morphology_scene(crystal,summary,model,visual,selected,hovered,scope=None,cancel=None):
    from fglab_core.docking import find_bonds
    from fglab_core.crystal_geometry import geometry
    morph=morphology(summary,model) or {'facets':[]};faces=morph['facets'];d=empty_document();all_xyz=np.vstack([m.xyz for m in crystal.instances]);elements=[e for m in crystal.instances for e in crystal.species[m.species].elements];center=all_xyz.mean(0);scale=max(np.linalg.norm(crystal.cell,axis=1));show_atoms=visual['show_atoms']
    if scope and show_atoms:mol,bonds,_=geometry(crystal,**scope);d['guest']=(mol.elements,mol.xyz,bonds)
    else:d['guest']=(elements,all_xyz,find_bonds(elements,all_xyz) if show_atoms else np.empty((0,2),int))
    d['style']['molecule_style']='ball_stick' if show_atoms else 'wire';d['style']['selection_labels']=False
    families=sorted({f['family_id'] for f in faces});sars=[r['minimum'] for r in summary.get('rugosity',{}).values()];lo,hi=min(sars,default=1),max(sars,default=1);ae_values=[f['attachment_energy_kjmol'] for f in faces if 'attachment_energy_kjmol' in f];selected_face=next((f for f in faces if hkl_key(f['hkl'])==selected),None);selected_family=selected_face.get('family_id') if selected_face else None;polygons=[];tri=[];colors=[];tri_faces=[]
    for index,f in enumerate(faces):
        p=np.asarray(f['facet_vertices'])*scale+center;polygons.append(p);key=hkl_key(f['hkl']);sar=summary.get('rugosity',{}).get(key,{}).get('minimum');color=colormaps['tab20'](families.index(f['family_id'])%20)
        if visual['color_mode']=='Авто' and 'attachment_energy_kjmol' in f:color=colormaps['viridis']((f['attachment_energy_kjmol']-min(ae_values))/max(1e-12,max(ae_values)-min(ae_values)))
        elif visual['color_mode']=='SAR min' and sar is not None:color=colormaps['viridis']((sar-lo)/max(1e-10,hi-lo))
        if model=='bfdh':color=(.15,.45,.85,1.)
        rgba=list(color);rgba[3]=.55 if show_atoms else 1.
        if selected_face and key==selected:rgba=[1.,.05,.05,.55 if show_atoms else 1.]
        elif model!='bfdh' and f['family_id']==selected_family:rgba[:3]=np.asarray(rgba[:3])*.75+.25
        if model!='bfdh' and hovered==index and key!=selected:rgba[:3]=[1.,.72,.35]
        for k in range(1,len(p)-1):tri.append([p[0],p[k],p[k+1]]);colors.append(rgba);tri_faces.append(index)
    if visual['overlay_bfdh'] and model=='ae' and summary.get('bfdh_morphology'):
        for f in summary['bfdh_morphology']['facets']:
            p=np.asarray(f['facet_vertices'])*scale+center
            for k in range(1,len(p)-1):tri.append([p[0],p[k],p[k+1]]);colors.append([.2,.55,.95,.18]);tri_faces.append(-1)
    triangles=np.asarray(tri,float).reshape(-1,3,3);rgba=np.asarray(colors,float).reshape(-1,4);normals=triangle_normals(triangles);d['mesh']=(triangles,rgba);d['normals']=normals;d=prepare(d,cancel=cancel)
    return {'document':d,'polygons':polygons,'faces':copy.deepcopy(faces),'tri_faces':np.asarray(tri_faces),'triangles':triangles,'rgba':rgba,'normals':normals,'scale':scale,'cell':crystal.cell.copy(),'selected':selected,'visual':dict(visual),'cache':{}}

def morphology_frame(packet,camera):
    direction=camera.rotation()[2];tri=packet['triangles'];normals=packet['normals'];mask=np.einsum('ij,j->i',normals[:,0,:],direction)>1e-9;key=mask.tobytes();cache=packet['cache']
    if key not in cache:
        d=dict(packet['document']);d['mesh']=(tri[mask],packet['rgba'][mask]);d['normals']=normals[mask];cache[key]=prepare(d,detached=True)
        while len(cache)>4:cache.pop(next(iter(cache)))
    d=dict(cache[key]);segments=[];labels=[];faces=packet['faces'];visual=packet['visual'];selected=packet['selected'];front=[i for i,f in enumerate(faces) if np.dot(f['normal_cartesian'],direction)>1e-9]
    for i in front:
        polygon=packet['polygons'][i];hkl=hkl_key(faces[i]['hkl'])
        if visual['show_edges']:segments.extend([[p,polygon[(j+1)%len(polygon)]] for j,p in enumerate(polygon)])
        if visual['show_hkl'] or hkl==selected:labels.append((polygon.mean(0),hkl,'#203f4c'))
    count=len(segments)
    for i in front:
        if hkl_key(faces[i]['hkl'])==selected:
            point=packet['polygons'][i].mean(0);segments.append([point,point+np.asarray(faces[i]['normal_cartesian'])*packet['scale']*.3])
    colors=['#3b5062']*count+['#258a4c']*(len(segments)-count);widths=[1.]*count+[2.5]*(len(segments)-count)
    if visual['show_axes']:
        from fglab_core.view_layers import crystal_axes
        a,c,w,t=crystal_axes(packet['cell']);segments.extend(a);colors.extend(c);widths.extend(w);labels.extend(t)
    d['world_lines']=lines(segments,colors,widths);d['world_labels']=labels;return d,key

def surface_scene(crystal,folder,surface,key,index,repeats,mode,cancel=None):
    from fglab_core.crystal_cache import relative,valid_surface
    from fglab_core.docking import find_bonds
    from fglab_core.surfaces import miller_slab
    from fglab_core.geometry_memory import require_memory
    if not valid_surface(folder,surface):raise ValueError('Карты выбранной грани недоступны. Запустите Rugosity для её пересчёта.')
    if min(repeats)<1:raise ValueError('Повторы t₁/t₂ должны быть положительными.')
    r=surface['samples'][index];file=relative(relative(folder,surface['directory']),r['array_file'])
    with np.load(file,allow_pickle=False) as data:p={k:data[k] for k in data.files}
    require_memory(p['height_a'].size*int(np.prod(repeats))*1024,'Отображение карты Rugosity')
    z=np.tile(p['height_a'],repeats);lattice=p['lattice_a']*np.asarray(repeats)[:,None];frame=p['frame'];nx,ny=z.shape;uv=np.stack(np.meshgrid(np.arange(nx+1)/nx,np.arange(ny+1)/ny,indexing='ij'),-1)@lattice;zz=np.pad(z,((0,1),(0,1)),mode='wrap');points=np.concatenate([uv,zz[...,None]],axis=-1)@frame.T
    tri=np.concatenate([np.stack([points[:-1,:-1],points[1:,:-1],points[1:,1:]],-2).reshape(-1,3,3),np.stack([points[:-1,:-1],points[1:,1:],points[:-1,1:]],-2).reshape(-1,3,3)])
    slab=miller_slab(crystal,tuple(map(int,key.split())),layers=int(round(r['metadata']['thickness_a']/r['metadata']['interplanar_spacing_a'])),termination=r['offset']);elements=[];coordinates=[];bonds=[];offset=0
    for i in range(repeats[0]):
        for j in range(repeats[1]):
            if cancel is not None and cancel.is_set():raise InterruptedError('Отменено.')
            shift=np.r_[np.asarray([i,j])@p['lattice_a'],0.]@frame.T
            for ident,points_m in slab.molecules:
                if (points_m@frame)[:,2].max()<z.min()-5:continue
                es=crystal.species[crystal.instances[ident].species].elements;elements.extend(es);coordinates.extend(points_m+shift);bonds.extend(find_bonds(es,points_m)+offset);offset+=len(es)
    d=empty_document();d['guest']=(elements,np.asarray(coordinates).reshape(-1,3),np.empty((0,2),int) if mode=='Топография' else np.asarray(bonds,int).reshape(-1,2));d['style']['molecule_style']='wire' if mode=='Топография' else 'ball_stick';height=(tri@frame)[:,:,2].mean(1);colors=colormaps['viridis']((height-z.min())/max(float(np.ptp(z)),1e-10));colors[:,3]=.72 if mode=='Совмещённый' else 1.;d['mesh']=(tri,colors)
    cut=r['cut_height_a'];corners=np.asarray([[0,0,cut],[*lattice[0],cut],[*(lattice[0]+lattice[1]),cut],[*lattice[1],cut]])@frame.T;segments=[[point,corners[(i+1)%4]] for i,point in enumerate(corners)];center=corners.mean(0);segments.append([center,center+frame[:,2]*3]);d['world_lines']=lines(segments,['#455c70']*4+['#258a4c'],[1.]*4+[2.]);return prepare(d,cancel=cancel),uv,zz,r
