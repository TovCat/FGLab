"""Exact space-group orbits of unordered periodic molecular pairs.

Only operations present in the CIF and verified against every whole molecule
are used. Species and element identities are preserved; equal distances alone
never establish equivalence. all_contacts remains unchanged for transport.
"""
import numpy as np
from scipy.spatial import cKDTree
from .contacts import canonical


def molecule_maps(crystal,tolerance_a=1e-4):
    import gemmi
    cell=np.asarray(crystal.cell);inv=np.linalg.inv(cell);maps=[]
    for triplet in getattr(crystal,'symmetry_operations',[]):
        op=gemmi.Op(triplet);rotation=np.asarray(op.rot,dtype=float)/op.DEN
        lattice_rotation=np.rint(rotation).astype(int)
        cart=inv@rotation.T@cell
        if not np.allclose(rotation,lattice_rotation,atol=1e-10) or not np.allclose(cart@cart.T,np.eye(3),atol=1e-5):continue
        mapping=[]
        for instance in crystal.instances:
            transformed=(np.asarray(instance.xyz)@inv@rotation.T+np.asarray(op.tran)/op.DEN)@cell
            elements=crystal.species[instance.species].elements;matches=[]
            for j,target in enumerate(crystal.instances):
                if target.species!=instance.species:continue
                shift=np.rint((transformed.mean(axis=0)-target.xyz.mean(axis=0))@inv).astype(int)
                shifted=transformed-shift@cell
                if np.linalg.norm(shifted.mean(axis=0)-target.xyz.mean(axis=0))>tolerance_a:continue
                good=True
                for element in set(elements):
                    ids=np.flatnonzero(np.asarray(elements)==element)
                    distance,indices=cKDTree(target.xyz[ids]).query(shifted[ids])
                    if np.max(distance)>tolerance_a or len(set(indices.tolist()))!=len(ids):good=False;break
                if good:matches.append((j,shift))
            if len(matches)!=1:break
            mapping.append(matches[0])
        if len(mapping)==len(crystal.instances) and len({j for j,_ in mapping})==len(mapping):maps.append((lattice_rotation,mapping))
    return maps


def pair_orbits(crystal,pairs):
    """Return representative/member indices, retaining every original edge."""
    lookup={tuple(p['key']):i for i,p in enumerate(pairs)};parents=list(range(len(pairs)))
    def find(i):
        while parents[i]!=i:parents[i]=parents[parents[i]];i=parents[i]
        return i
    for rotation,mapping in molecule_maps(crystal):
        for index,pair in enumerate(pairs):
            i,ni=mapping[pair['i']];j,nj=mapping[pair['j']]
            shift=nj+np.asarray(pair['shift'])@rotation.T-ni
            other=lookup.get(canonical(i,j,shift))
            if other is not None:
                a,b=find(index),find(other);parents[max(a,b)]=min(a,b)
    groups={}
    for i in range(len(pairs)):groups.setdefault(find(i),[]).append(i)
    return [{'representative':members[0],'members':members} for members in groups.values()]
