"""One signed-density value per HS point and dimer, at the nearest NCI entry.

Point inside retained NCI: q at the HS point. Otherwise refine the first entry
on EACH side of its normal and choose the nearest in absolute distance. Sum
between dimers only; components of one dimer never multiply its contribution.
"""
import math
import numpy as np
from .memory_budget import full as managed_full
from scipy.ndimage import map_coordinates
from .models import InputError

class VolumeSampler:
    def __init__(self,origin,axes,fields,labels,retained,settings):
        self.origin=np.asarray(origin);self.inverse=np.linalg.inv(axes);self.fields=fields;self.labels=labels;self.shape=np.array(labels.shape);self.s=settings
        self.keep=np.zeros(int(labels.max())+1,bool)
        for start in range(0,labels.size,65536):
            lab=labels.reshape(-1)[start:start+65536];mask=retained.reshape(-1)[start:start+65536];self.keep[np.unique(lab[mask])]=True
        self.keep[0]=False
    def at(self,p):
        p=np.asarray(p);coord=np.einsum('pi,ij->pj',p-self.origin,self.inverse,optimize=False)
        def value(key,output=None,cval=np.nan):return map_coordinates(self.fields[key],coord.T,order=1,mode='constant',cval=cval,prefilter=False,output=output)
        rho=value('rho');rdg=value('rdg');q=value('signed');valid=value('valid',np.float32,0)>1-1e-7;s=self.s
        active=valid&np.isfinite(q)&(rho>=s['nf_rho_min'])&(rho<=s['nf_rho_max'])&(rdg<=s['nf_rdg_level'])&(q>=s['nf_signed_min'])&(q<=s['nf_signed_max'])
        selected=np.zeros(len(p),np.int64);best=np.zeros(len(p));base=np.floor(np.where(np.isfinite(coord),coord,0)).astype(np.int64);fraction=coord-base
        for offset in np.ndindex(2,2,2):
            node=base+offset;inside=((node>=0)&(node<self.shape)).all(1)&active;ids=np.zeros(len(p),np.int64);ids[inside]=self.labels[tuple(node[inside].T)]
            weight=np.prod(np.where(np.asarray(offset),fraction,1-fraction),axis=1);good=self.keep[ids]&(weight>1e-12)&(weight>best)
            selected[good]=ids[good];best[good]=weight[good]
        active &= selected>0
        return active,np.where(active,q,0.),selected


def local_projection(origin,axes,fields,labels,retained,points,normals,settings,hit,delta=None,normal_step=None):
    p=np.asarray(points);n=np.asarray(normals);hit=np.asarray(hit,bool);q=managed_full(len(p),0.);distance=managed_full(len(p),np.nan);component=managed_full(len(p),0,np.int64)
    delta=float(settings['nf_delta_a'] if delta is None else delta);requested=float(settings['nf_normal_step_a'] if normal_step is None else normal_step);step=min(requested,min(np.linalg.norm(axes,axis=1))/3)
    intervals=int(math.floor(delta/step+1e-10));offsets=np.unique(np.r_[np.arange(1,intervals+1)*step,delta]);offsets=offsets[offsets>0]
    sampler=VolumeSampler(origin,axes,fields,labels,retained,settings);indices=np.flatnonzero(hit);block=max(1,65536//max(1,len(offsets)))
    for first in range(0,len(indices),block):
        ids=indices[first:first+block];inside,here,which=sampler.at(p[ids]);q[ids[inside]]=here[inside];distance[ids[inside]]=0.;component[ids[inside]]=which[inside]
        ids=ids[~inside]
        if not len(ids):continue
        candidates=[]
        for sign in (1.,-1.):
            best_distance=np.full(len(ids),np.inf);best_q=np.zeros(len(ids));best_component=np.zeros(len(ids),np.int64)
            if len(offsets):
                world=(p[ids,None,:]+sign*n[ids,None,:]*offsets[None,:,None]).reshape(-1,3)
                active,_,_=sampler.at(world);active=active.reshape(len(ids),-1);found=active.any(1);found_ids=np.flatnonzero(found)
                if len(found_ids):
                    index=np.argmax(active[found],axis=1);upper=offsets[index].copy();lower=np.where(index>0,offsets[np.maximum(index-1,0)],0.)
                    # The upper end stays active; lower is the preceding sample.
                    for _ in range(16):
                        middle=(lower+upper)*.5;use=ids[found_ids];ok,_,_=sampler.at(p[use]+sign*n[use]*middle[:,None]);upper=np.where(ok,middle,upper);lower=np.where(ok,lower,middle)
                    use=ids[found_ids];ok,values,components=sampler.at(p[use]+sign*n[use]*upper[:,None])
                    if not ok.all():raise InputError('Не удалось уточнить пересечение NVI для local projection.')
                    best_distance[found_ids]=upper;best_q[found_ids]=values;best_component[found_ids]=components
            candidates.append((best_distance,best_q,best_component))
        choose_positive=candidates[0][0]<=candidates[1][0]+1e-12
        d=np.where(choose_positive,candidates[0][0],-candidates[1][0]);values=np.where(choose_positive,candidates[0][1],candidates[1][1]);comp=np.where(choose_positive,candidates[0][2],candidates[1][2])
        if not np.isfinite(d).all():raise InputError('Точка NVI активна, но ближайшее пересечение не найдено.')
        q[ids]=values;distance[ids]=d;component[ids]=comp
    return {'q':q,'signed_distance_a':distance,'component':component,'rule':'q at HS point if inside retained NCI; else closest entry along both normal directions; one q per dimer; positive direction wins exact distance ties','q_units':'e/bohr^3','intersection_refinements':16,'distance_tolerance_a':step/65536}
