"""Reuse exact completed Hirshfeld requests within the current project's results."""
from pathlib import Path
from .file_hash import sha256_file
import hashlib,json,zipfile
import numpy as np
from .catalog import basis_name

def identity(data,crystal=None):
    from .crystal import read_crystal
    source=Path(data['cif']);settings=data['settings'];c=crystal or read_crystal(source,data.get('block',''))
    index=int(data.get('central',0));step=float(settings.get('hirshfeld_step_a',.2));model=settings.get('hirshfeld_density','thakkar')
    if not 0<=index<len(c.instances) or not np.isfinite(step) or step<=0:raise ValueError('Некорректные параметры поверхности.')
    if model not in ('thakkar','hf'):raise ValueError('Неизвестная модель атомной плотности.')
    instance=c.instances[index];elements=c.species[instance.species].elements
    return {'schema':1,'source_sha256':sha256_file(source),'block':c.block,'central':index,
            'geometry_sha256':hashlib.sha256(json.dumps(elements).encode()+np.ascontiguousarray(instance.xyz,dtype='<f8').tobytes()).hexdigest(),
            'step_a':step,'density':model,'normalize_h':bool(settings.get('hirshfeld_normalize_h',True)),
            'atomic_basis':basis_name(settings.get('basis','def2-svp')) if model=='hf' else None}

def valid_mesh(folder):
    with np.load(Path(folder)/'hirshfeld.npz',allow_pickle=False) as d:
        for name in ('d_i','d_e','d_norm','area_a2','inner_atom','outer_atom','external_xyz_a'):
            if name not in d or not np.isfinite(d[name]).all():return False
        if not len(d['area_a2']) or any(len(d[n])!=len(d['area_a2']) for n in ('d_i','d_e','d_norm','inner_atom','outer_atom')):return False
        if all(n in d for n in ('vertices_a','faces','vertex_normals','vertex_d_norm')):
            v,f,n,field=(d[k] for k in ('vertices_a','faces','vertex_normals','vertex_d_norm'))
            return v.ndim==2 and v.shape[1]==3 and len(v)>0 and f.ndim==2 and f.shape[1]==3 and len(f)>0 and np.issubdtype(f.dtype,np.integer) and f.min()>=0 and f.max()<len(v) and n.shape==v.shape and field.shape==(len(v),) and all(np.isfinite(a).all() for a in (v,n,field))
        tri=d['triangles_a'];return tri.ndim==3 and tri.shape[1:]==(3,3) and len(tri)>0 and np.isfinite(tri).all()

def find_latest(data,folders=None,crystal=None):
    expected=identity(data,crystal);root=Path(data['settings']['output']).resolve()
    if folders is None:folders=list(root.iterdir()) if root.is_dir() else []
    matches=[]
    for candidate in folders:
        folder=Path(candidate).resolve()
        # Reuse is local to the current project's configured result root.
        if folder.parent!=root:continue
        try:
            if (folder/'STATUS.txt').read_text().strip()!='COMPLETE':continue
            summary=json.loads((folder/'summary.json').read_text(encoding='utf8'))
            if summary.get('mode')!='hirshfeld' or summary.get('source_cif_sha256')!=expected['source_sha256']:continue
            request=folder/'hirshfeld-request.json'
            if request.is_file():actual=json.loads(request.read_text(encoding='utf8'))
            else:
                h=summary['hirshfeld'];settings=dict(summary['settings'])
                # Historical results must identify their density model explicitly.
                if 'hirshfeld_density' not in settings:
                    density=h.get('atomic_density','')
                    if density.startswith('OCC Thakkar'):settings['hirshfeld_density']='thakkar'
                    elif density.startswith('spherical free-atom HF'):settings['hirshfeld_density']='hf'
                    else:continue
                if 'hirshfeld_normalize_h' not in settings:
                    if 'hydrogen_normalization' not in h:continue
                    settings['hirshfeld_normalize_h']=h['hydrogen_normalization']['enabled']
                block=''
                try:block=json.loads((folder/'input.json').read_text(encoding='utf8')).get('block','')
                except (OSError,ValueError):pass
                actual=identity({'cif':data['cif'],'central':summary['central'],'block':block,'settings':settings})
            if actual!=expected:continue
            h=summary['hirshfeld'];source=np.asarray(h.get('source_geometry_a',h.get('geometry_a')),float)
            from .crystal import read_crystal
            c=crystal or read_crystal(data['cif'],data.get('block',''));instance=c.instances[expected['central']]
            if h['elements']!=c.species[instance.species].elements or source.shape!=instance.xyz.shape or not np.allclose(source,instance.xyz,atol=1e-8,rtol=0):continue
            if not valid_mesh(folder):continue
            matches.append(((folder/'summary.json').stat().st_mtime_ns,folder))
        except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile,EOFError):continue
    return max(matches,key=lambda v:v[0])[1] if matches else None
