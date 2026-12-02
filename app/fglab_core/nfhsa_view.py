"""Pure-data scene preparation, safe to run off the Tk thread."""
from pathlib import Path
import numpy as np
from .memory_budget import load_npz_array,full as managed_full
from .models import InputError
from .cube import Cube,isosurface
from .nci_fields import sample

STAGES=['Сфера контактов','HS окружения','HS центральной молекулы','RDG до фильтрации','RDG после фильтрации','Внутренние HS','Проекция димера','Проекция OR','HS · local projection']

def scene(folder,summary,stage,pair_id=None,component=None,show_normals=False):
    from matplotlib import colormaps
    from matplotlib.colors import to_rgba
    folder=Path(folder);settings=summary['settings'];spheres=summary.get('sphere',[]);row=next((r for r in spheres if r['id']==pair_id),None);pair=next((r for r in summary.get('pairs',[]) if r['id']==pair_id),None)
    elements=list(summary['central_elements']);xyz=np.asarray(summary['central_xyz_a'],float);triangles=[];colors=[];mesh_normals=[];lines=[];line_colors=[]
    records=summary.get('surface_records',{});central=summary['central'];level=settings['nf_rdg_level'];message='';probe=None
    if stage in ('Сфера контактов','HS окружения'):
        for r in spheres:
            record=records[str(r['instance'])];elements+=record['elements'];xyz=np.vstack([xyz,np.array(record['xyz_a'])+r['translation_a']]);color='#288269' if r['retained'] else '#cf5353'
            lines.append([summary['sphere_center_a'],r['center_a']]);line_colors.append(to_rgba(color))
            if stage=='HS окружения':
                with np.load(folder/record['file'],allow_pickle=False) as m:t=m['vertices_a'][m['faces']]+r['translation_a'];nn=m['vertex_normals'][m['faces']]
                mesh_normals.append(nn)
                triangles.append(t);rgba=np.tile(to_rgba(color),(len(t),1));rgba[:,3]=.16;colors.append(rgba)
        if stage=='HS окружения':
            with np.load(folder/'central_hs.npz',allow_pickle=False) as m:t=m['vertices_a'][m['faces']];nn=m['vertex_normals'][m['faces']]
            mesh_normals.append(nn)
            triangles.append(t);rgba=np.tile(to_rgba('#3e8bba'),(len(t),1));rgba[:,3]=.35;colors.append(rgba)
        message=f"Сфера COM R={settings['nf_radius_a']:g} Å: {summary['screening']['initial']} соседей до экранирования; {summary['screening']['retained']} оставлено, {summary['screening']['excluded']} исключено. Зелёные линии — оставленные, красные — экранированные."
    elif stage in ('RDG до фильтрации','RDG после фильтрации','Внутренние HS'):
        if row is None:raise InputError('Выберите димер.')
        record=records[str(row['instance'])];elements+=record['elements'];xyz=np.vstack([xyz,np.array(record['xyz_a'])+row['translation_a']])
        if stage=='Внутренние HS':
            for j,shift,color in ((central,np.zeros(3),'#4a91bd'),(row['instance'],row['translation_a'],'#cb8b3c')):
                file=records[str(j)].get('inner_file')
                if not file:raise InputError('Внутренние HS доступны после полного этапа.')
                with np.load(folder/file,allow_pickle=False) as m:t=m['vertices_a'][m['faces']]+shift;nn=m['vertex_normals'][m['faces']]
                mesh_normals.append(nn)
                triangles.append(t);rgba=np.tile(to_rgba(color),(len(t),1));rgba[:,3]=.3;colors.append(rgba)
            message=f"Внутренние области w ≥ {settings['nf_inner_weight']:g}; промолекулярный знаменатель — кристалл."
        else:
            if pair is None:raise InputError('Поля этого димера ещё не рассчитаны или димер экранирован.')
            path=folder/pair['folder'];file=path/('rdg_nci.cube' if stage=='RDG до фильтрации' else 'rdg_filtered.cube')
            from .cube import read_cube
            if file.is_file():cube=read_cube(file)
            elif stage=='RDG до фильтрации':
                with np.load(path/'fields.npz',allow_pickle=False) as f:origin,axes=f['origin'],f['axes']
                fields={key:load_npz_array(path/'fields.npz',key) for key in ('rho','rdg','signed','valid')}
                v=managed_full(fields['rho'].shape,100.)
                for start in range(0,v.size,65536):
                    q=slice(start,start+65536);r=fields['rho'].reshape(-1)[q];signed=fields['signed'].reshape(-1)[q]
                    ok=fields['valid'].reshape(-1)[q]&(r>=settings['nf_rho_min'])&(r<=settings['nf_rho_max'])&(signed>=settings['nf_signed_min'])&(signed<=settings['nf_signed_max'])
                    v.reshape(-1)[q]=np.where(ok,fields['rdg'].reshape(-1)[q],100.)
                cube=Cube(elements,xyz,origin,axes,v);del fields
            else:raise InputError('Фильтрация этого димера ещё не завершена.')
            if component:
                labels=load_npz_array(path/'volumes.npz','labels');retained=load_npz_array(path/'volumes.npz','retained')
                present=False
                for start in range(0,labels.size,65536):
                    q=slice(start,start+65536);lab=labels.reshape(-1)[q];part=cube.values.reshape(-1)[q]
                    part[(lab>0)&(lab!=int(component))]=100.
                    present=present or np.any((lab==int(component))&retained.reshape(-1)[q])
                if stage=='RDG после фильтрации' and not present:cube.values[:]=100.
            from .orbital_mesh import mesh
            t,nn=mesh(cube,level);t=t[:,[0,2,1]];nn=-nn[:,[0,2,1]]
            if len(t):
                with np.load(path/'fields.npz',allow_pickle=False) as f:origin,axes=f['origin'],f['axes']
                signed=load_npz_array(path/'fields.npz','signed');values=sample(origin,axes,signed,t.reshape(-1,3));del signed
                bound=max(abs(settings['nf_signed_min']),abs(settings['nf_signed_max']),1e-12);rgba=colormaps['bwr'](np.clip((values/bound+1)/2,0,1));
                # Green at zero, blue negative, red positive; avoid implying energy.
                ratio=np.clip(np.abs(values)/bound,0,1);neutral=np.array([.2,.78,.35]);rgba[:,:3]=neutral*(1-ratio[:,None])+np.where((values<0)[:,None],np.array([.1,.25,.95]),np.array([.95,.16,.12]))*ratio[:,None];rgba[:,3]=.8
                triangles.append(t);colors.append(rgba.reshape(-1,3,4));mesh_normals.append(nn)
                probe={'values':values.reshape(-1,3),'units':'e/bohr³'}
            message=f"RDG ≤ {level:g}; sign(λ₂)ρ в а.е.: синий < 0, зелёный ≈ 0, красный > 0. Компонент {component or 'все'}. "+('Пустая область при текущих отсечках.' if not len(t) else '')
    else:
        with np.load(folder/'central_hs.npz',allow_pickle=False) as m:vertices=m['vertices_a'];faces=m['faces'];t=vertices[faces];nn=m['vertex_normals'][faces]
        mesh_normals.append(nn)
        if stage=='HS центральной молекулы':
            with np.load(folder/'environment.npz',allow_pickle=False) as e:external=e['xyz_a'];external_elements=e['elements'].tolist()
            from .surface_mesh import contact_distances
            values=contact_distances(t.reshape(-1,3),elements,xyz,external_elements,external);rgba=colormaps['bwr_r'](np.clip((values+.4)/1.2,0,1)).reshape(-1,3,4);rgba[:,:,3]=.8;message='Классическая HS w=0.5 · d_norm · исходная полная поверхность.'
            probe={'values':values.reshape(-1,3),'units':'d_norm'}
        else:
            if stage=='Проекция димера':
                if pair is None:raise InputError('Выберите рассчитанный димер.')
                file=folder/pair['folder']/'projection_main.npz';message='NVI одного димера: зелёное — активная доля, серое — неактивная.'
            else:file=folder/'projection_union.npz';message='OR всех димеров: пересечения считаются один раз на общей квадратуре.'
            with np.load(file,allow_pickle=False) as m:fraction=m['face_fraction']
            probe={'values':fraction,'units':''}
            rgba=np.tile([.72,.75,.77,.6],(len(t),1));rgba[:,:3]=rgba[:,:3]*(1-fraction[:,None])+np.array([.08,.7,.3])*fraction[:,None];rgba[:,3]=.45+.45*fraction
            if stage=='HS · local projection':
                with np.load(file,allow_pickle=False) as m:
                    if 'face_q' not in m:raise InputError('Выберите весовую функцию local projection и повторите NVI.')
                    face_q=m['face_q']
                probe={'values':face_q,'units':'e/bohr³'}
                bound=max(float(np.max(abs(face_q))),1e-30);rgba=colormaps['bwr'](np.clip((face_q/bound+1)/2,0,1));rgba[:,3]=.45+.45*fraction
                message=f'Local projection · Σq по димерам; синий < 0, красный > 0. Масштаб ±{bound:.4g} e/bohr³. Не энергия.'
            if show_normals:
                with np.load(folder/'surface_samples.npz',allow_pickle=False) as q:p=q['points_a'];n=q['normals']
                with np.load(file,allow_pickle=False) as q:hit=q['active']
                stride=max(1,int(np.ceil(len(p)/400)));p=p[::stride];n=n[::stride];hit=hit[::stride];delta=settings['nf_delta_a'];lines=list(np.stack([p-delta*n,p+delta*n],axis=1));line_colors=[to_rgba('#11964c' if active else '#b7b7b7') for active in hit];message+=' Показано до 400 нормальных отрезков; расчёт использует все точки.'
        triangles.append(t);colors.append(rgba)
    # A single mesh can have face or vertex colors, normalize both to vertex RGBA.
    final=[]
    for t,c in zip(triangles,colors):final.append(np.repeat(c[:,None,:],3,axis=1) if c.ndim==2 else c)
    return {'elements':elements,'xyz_a':xyz,'triangles':np.concatenate(triangles) if triangles else np.empty((0,3,3)),'colors':np.concatenate(final) if final else np.empty((0,3,4)),'normals':np.concatenate(mesh_normals) if mesh_normals else np.empty((0,3,3)),'lines':np.asarray(lines).reshape(-1,2,3),'line_colors':np.asarray(line_colors).reshape(-1,4),'message':message,'probe':probe}
