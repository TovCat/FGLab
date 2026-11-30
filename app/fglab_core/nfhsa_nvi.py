"""Area quadrature and Normal-Volume Intersection, with OR at sample level."""
import math,itertools
import numpy as np
from scipy.ndimage import label,generate_binary_structure,maximum_filter,find_objects
from .models import InputError,integer_value
from .geometry_memory import require_memory
from .memory_budget import empty as managed_empty,full as managed_full
from .nci_fields import sample

class TruncatedNCIError(InputError):
    """A retained component reaches an unknown/outside part of the grid."""


def criteria(fields,s):
    out=managed_empty(fields['rho'].shape,bool);flat=out.reshape(-1)
    arrays={k:np.asarray(v).reshape(-1) for k,v in fields.items()}
    for start in range(0,out.size,65536):
        q=slice(start,start+65536);v={k:a[q] for k,a in arrays.items()}
        flat[q]=v['valid']&(v['rho']>=s['nf_rho_min'])&(v['rho']<=s['nf_rho_max'])&(v['rdg']<=s['nf_rdg_level'])&(v['signed']>=s['nf_signed_min'])&(v['signed']<=s['nf_signed_max'])
    return out

def components(origin,axes,fields,settings,inside_weights):
    """Only wholly internal components are removed; one-cell guard is conservative.

    A one-cell support halo checks the interpolation cell as well as its node.
    Mixed/borderline components remain, rather than deleting inter-molecular
    material because its centroid happens to be inside a molecule.
    """
    shape=fields['rho'].shape;dtype=np.int64 if math.prod(shape)>np.iinfo(np.int32).max else np.int32
    require_memory(32*1024**2,'Рабочий блок областей NCI')
    mask=criteria(fields,settings);labels=managed_empty(shape,dtype)
    count=label(mask,generate_binary_structure(3,1),output=labels)
    boundary=np.unique(np.concatenate([labels[0].ravel(),labels[-1].ravel(),labels[:,0].ravel(),labels[:,-1].ravel(),labels[:,:,0].ravel(),labels[:,:,-1].ravel()]));boundary=boundary[boundary>0]
    for start in itertools.product(*(range(0,n,48) for n in shape)):
        target=tuple(slice(i,min(n,i+48)) for i,n in zip(start,shape))
        halo=tuple(slice(max(0,q.start-1),min(shape[d],q.stop+1)) for d,q in enumerate(target))
        crop=tuple(slice(q.start-h.start,q.stop-h.start) for q,h in zip(target,halo))
        untrusted=(~np.asarray(fields['valid'][halo],bool))&(fields['rho'][halo]>=settings['nf_rho_min'])&(fields['rho'][halo]<=settings['nf_rho_max'])
        if untrusted.any():boundary=np.union1d(boundary,np.unique(labels[target][mask[target]&maximum_filter(untrusted,size=3)[crop]]));boundary=boundary[boundary>0]
    del untrusted,mask
    keep=np.ones(count+1,bool);keep[0]=False;records=[];voxel_volume=abs(np.linalg.det(axes))
    boxes=find_objects(labels)
    for ident in range(1,count+1):
        box=tuple(slice(max(0,b.start-1),min(labels.shape[i],b.stop+1)) for i,b in enumerate(boxes[ident-1]))
        contained=np.ones(len(inside_weights),bool);nodes=0
        # A winding component may span the entire grid. Never gather its full
        # support coordinates; dilate bounded tiles with a one-node halo.
        for start in itertools.product(*(range(b.start,b.stop,48) for b in box)):
            target=tuple(slice(i,min(i+48,b.stop)) for i,b in zip(start,box))
            nodes+=int(np.count_nonzero(labels[target]==ident))
            if not contained.any():continue
            halo=tuple(slice(max(0,q.start-1),min(labels.shape[d],q.stop+1)) for d,q in enumerate(target))
            crop=tuple(slice(q.start-h.start,q.stop-h.start) for q,h in zip(target,halo))
            support=maximum_filter(labels[halo]==ident,size=3,mode='constant')[crop]
            ids=np.column_stack(np.where(support))+np.array(start)
            for first in range(0,len(ids),32768):
                p=np.asarray(origin)+np.einsum('pi,ij->pj',ids[first:first+32768],axes,optimize=False)
                for molecule in np.flatnonzero(contained):
                    if not np.all(inside_weights[molecule](p)>=settings['nf_inner_weight']+1e-8):contained[molecule]=False
                if not contained.any():break
        deleted_by=np.flatnonzero(contained).tolist();keep[ident]=not bool(deleted_by)
        records.append({'id':ident,'nodes':nodes,'volume_grid_a3':float(nodes*voxel_volume),'retained':bool(keep[ident]),'inside_molecules':deleted_by})
    if np.any(keep[boundary]):raise TruncatedNCIError('Область NCI достигает границы сетки. Увеличьте отступ плотности; частичный объём не используется для площадей.')
    retained=managed_empty(shape,bool)
    for start in range(0,labels.size,65536):retained.reshape(-1)[start:start+65536]=keep[labels.reshape(-1)[start:start+65536]]
    return labels,retained,records

def quadrature(vertices,faces,normals,subdivisions=2):
    n=integer_value(subdivisions,'Подразделение NVI')
    if n<1:raise InputError('NVI: подразделение должно быть положительным.')
    require_memory(n*n*128+min(len(faces),1024)*n*n*128,'Рабочий блок квадратуры NVI')
    bary=[]
    for i in range(n):
        for j in range(n-i):
            a=np.array([i,j],float)/n;b=a+[1/n,0];c=a+[0,1/n];bary.append((a+b+c)/3)
            if i+j<n-1:
                d=a+[1/n,1/n];bary.append((b+c+d)/3)
    xy=np.asarray(bary);bary=np.column_stack([1-xy.sum(1),xy]);count=len(faces)*n*n
    p=managed_empty((count,3));normal=managed_empty((count,3));weights=managed_empty(count);face=managed_empty(count,np.int64)
    for start in range(0,len(faces),1024):
        stop=min(len(faces),start+1024);q=slice(start*n*n,stop*n*n);tri=np.asarray(vertices)[faces[start:stop]]
        p[q]=np.einsum('qj,fjk->fqk',bary,tri).reshape(-1,3)
        nn=np.einsum('qj,fjk->fqk',bary,np.asarray(normals)[faces[start:stop]]).reshape(-1,3)
        nn/=np.maximum(np.linalg.norm(nn,axis=1)[:,None],1e-30);normal[q]=nn
        area=np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)/2
        weights[q]=np.repeat(area/(n*n),n*n);face[q]=np.repeat(np.arange(start,stop),n*n)
    return p,normal,weights,face

def project(origin,axes,fields,labels,retained,p,normals,settings,delta=None,normal_step=None):
    """Trilinear physical fields; retained component IDs from active cell corners.

    Output pairs (surface sample, component) preserve multiple encounters, while
    the boolean hit mask counts each surface sample once.
    """
    p=np.asarray(p);normals=np.asarray(normals)
    if p.shape!=normals.shape or p.ndim!=2 or p.shape[1]!=3 or not np.isfinite(p).all() or not np.isfinite(normals).all():raise InputError('Некорректные точки/нормали NVI.')
    if not np.allclose(np.linalg.norm(normals,axis=1),1,atol=1e-5):raise InputError('Нормали NVI должны быть единичными.')
    delta=float(settings['nf_delta_a'] if delta is None else delta);requested=float(settings['nf_normal_step_a'] if normal_step is None else normal_step)
    if not np.isfinite([delta,requested]).all() or delta<0 or requested<=0:raise InputError('Некорректный отрезок/шаг NVI.')
    step=min(requested,min(np.linalg.norm(axes,axis=1))/3)
    require_memory((2*math.floor(delta/step)+3)*160,'Выборки нормали NVI')
    steps=max(1,int(math.ceil(delta/step))) if delta else 0
    t=np.unique(np.r_[np.arange(-int(math.floor(delta/step+1e-10)),int(math.floor(delta/step+1e-10))+1)*step,-delta,delta]) if delta else np.array([0.]);hits=managed_full(len(p),False,bool);encounters=[];shape=np.array(labels.shape);inv=np.linalg.inv(axes)
    from scipy.ndimage import map_coordinates
    from .compute_blocks import worker_count,bounded_map
    block=max(1,65536//len(t));component_keep=np.zeros(int(labels.max())+1,bool)
    # Avoid labels[retained], an unbounded gathered copy of the entire volume.
    for start in range(0,labels.size,65536):
        lab=labels.reshape(-1)[start:start+65536];keep=retained.reshape(-1)[start:start+65536]
        component_keep[np.unique(lab[keep])]=True
    component_keep[0]=False
    def project_block(start):
        end=min(len(p),start+block)
        world=(p[start:end,None,:]+normals[start:end,None,:]*t[None,:,None]).reshape(-1,3)
        coord=np.einsum('pi,ij->pj',world-origin,inv,optimize=False)
        def interpolate(values,where,cval=np.nan,output=None):
            return map_coordinates(values,where.T,order=1,mode='constant',cval=cval,prefilter=False,output=output)
        # RDG rejects most normal samples. Other fields need only those points.
        rdg=interpolate(fields['rdg'],coord)
        indices=np.flatnonzero(np.isfinite(rdg)&(rdg<=settings['nf_rdg_level']))
        if not len(indices):return np.empty((0,2),dtype=np.int64)
        coord=coord[indices]
        rho=interpolate(fields['rho'],coord);signed=interpolate(fields['signed'],coord)
        # Float OUTPUT preserves fractional validity without a full-grid float copy.
        valid=interpolate(fields['valid'],coord,cval=0,output=np.float32)>1-1e-7
        active=valid&(rho>=settings['nf_rho_min'])&(rho<=settings['nf_rho_max'])&(signed>=settings['nf_signed_min'])&(signed<=settings['nf_signed_max'])
        coord=coord[active];indices=indices[active];base=np.floor(coord).astype(np.int64);fraction=coord-base
        block_pairs=[]
        for offset in np.ndindex(2,2,2):
            corner_weight=np.prod(np.where(np.asarray(offset),fraction,1-fraction),axis=1)
            node=base+offset;in_grid=((node>=0)&(node<shape)).all(1)
            ids=np.zeros(len(node),np.int64);ids[in_grid]=labels[tuple(node[in_grid].T)];good=component_keep[ids]&(corner_weight>1e-12)
            if good.any():block_pairs.append(np.column_stack([start+indices[good]//len(t),ids[good]]))
        return np.unique(np.concatenate(block_pairs),axis=0) if block_pairs else np.empty((0,2),np.int64)
    workers=worker_count(settings.get('cores',1),32*1024**2,jobs=math.ceil(len(p)/block),memory_gb=settings.get('memory_gb'))
    for pairs in bounded_map(project_block,range(0,len(p),block),workers):
        if len(pairs):
            hits[pairs[:,0]]=True;encounters.append(pairs)
    # Blocks contain disjoint sample indices, already unique and sorted.
    pairs=np.concatenate(encounters) if encounters else np.empty((0,2),np.int64)
    return hits,pairs,{'workers':workers,'normal_samples':len(t),'normal_actual_step_a':float(np.max(np.diff(t))) if len(t)>1 else 0.,'delta_a':delta,'interpolation':'trilinear rho, RDG, signed density; retained component labels at cell corners; strict valid halo'}

def compare(weights,codes,types,hit,q_values=None):
    weights=np.asarray(weights,float);codes=np.asarray(codes,int);hit=np.asarray(hit,bool)
    if weights.shape!=hit.shape or codes.shape!=hit.shape or not np.isfinite(weights).all() or (weights<0).any():raise InputError('Несовместимые выборки площади NVI.')
    total=float(weights.sum());active=float(weights[hit].sum());classic=np.bincount(codes,weights=weights,minlength=len(types));new=np.bincount(codes[hit],weights=weights[hit],minlength=len(types))
    q=None if q_values is None else np.asarray(q_values,float)
    if q is not None and (q.shape!=hit.shape or not np.isfinite(q).all()):raise InputError('Некорректные значения local projection.')
    integral=None if q is None else np.bincount(codes,weights=weights*np.where(hit,q,0.),minlength=len(types))
    weighted_total=None if integral is None else float(integral.sum());absolute_total=None if q is None else float(np.sum(weights*abs(np.where(hit,q,0.))))
    normalized=weighted_total is not None and abs(weighted_total)>max(1e-30,1e-12*absolute_total)
    rows=[]
    for i,name in enumerate(types):
        old_pct=100*classic[i]/total if total else 0.;new_pct=100*new[i]/active if active else None
        rows.append({'contact':str(name),'classical_area_a2':float(classic[i]),'classical_percent':float(old_pct),'nci_area_a2':float(new[i]),'nci_percent_active':float(new_pct) if new_pct is not None else None,'nci_percent_total':float(100*new[i]/total) if total else 0.,'difference_pp':float(new_pct-old_pct) if new_pct is not None else None})
        rows[-1].update(weighted_integral=None if integral is None else float(integral[i]),weighted_percent=None if not normalized else float(100*integral[i]/weighted_total))
    return {'weighted_integral':weighted_total,'weighted_absolute_integral':absolute_total,'weighted_percent_defined':bool(normalized),'weighted_units':'angstrom^2 * e/bohr^3' if q is not None else None,'total_area_a2':total,'active_area_a2':active,'coverage_percent':100*active/total if total else 0.,'contacts':rows,'empty_active_area':active==0,'denominators':{'classical_percent':'whole HS area','nci_percent_active':'OR-union active HS area','nci_percent_total':'whole HS area'}}
