"""Automatic molecular termination from periodic gaps between atomic planes.

CrystalExplorer delegates suggested cuts to OCC Surface::possible_cuts:
project onto the surface basis, merge equal heights (1e-6), use cyclic gap
midpoints. Its current 'auto' label does not rank these cuts. We rank those
candidates by whole-molecule crossings, then by the size of the empty gap.
No molecules or atoms are deleted and no input coordinates are modified.
"""
import numpy as np
from .surfaces import normalized_hkl

def best_cut(crystal,hkl):
    hkl=np.asarray(normalized_hkl(*hkl));inv=np.linalg.inv(crystal.cell)
    projected=[m.xyz@inv@hkl for m in crystal.instances]
    heights=np.sort(np.mod(np.concatenate(projected),1.))
    unique=[float(heights[0])]
    for value in heights[1:]:
        if value-unique[-1]>=1e-6:unique.append(float(value))
    records=[]
    for i,low in enumerate(unique):
        high=unique[(i+1)%len(unique)]+(1. if i==len(unique)-1 else 0.)
        phase=float(np.round(((low+high)*.5)%1,6))%1
        crossed=sum(int(np.ceil(p.min()-phase+1e-9)<=np.floor(p.max()-phase-1e-9)) for p in projected)
        records.append({'termination':phase,'crossed_molecules':crossed,'empty_gap_fraction':high-low})
    selected=min(records,key=lambda r:(r['crossed_molecules'],-r['empty_gap_fraction'],r['termination']))
    return {**selected,'hkl':hkl.tolist(),'policy':'periodic atomic-gap midpoints; fewest molecular crossings, widest gap','candidate_count':len(records)}

def indices(settings):
    return {'ab':(0,0,1),'ac':(0,1,0),'bc':(1,0,0)}.get(settings.surface,(settings.h,settings.k,settings.l))
