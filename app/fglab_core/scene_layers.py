"""Geometry overlay assembly, separate from scientific surface samples."""
import numpy as np

def append_missing_contacts(elements,xyz,contact_elements,contacts):
    """Element-aware overlap test, allowing neutron-normalised H positions.

    Heavy nuclei: 0.001 Å. H: 0.25 Å accommodates source CIF X–H distances
    versus the neutron distances used by the surface; never merges elements.
    Contacts are appended unbonded and cannot alter base molecular topology.
    """
    from scipy.spatial import cKDTree
    elements=list(elements);xyz=np.asarray(xyz,float);contacts=np.asarray(contacts,float).reshape(-1,3)
    trees={e:cKDTree(xyz[np.array(elements)==e]) for e in set(elements)};added=[];new=[]
    for e,p in zip(contact_elements,contacts):
        tolerance=.25 if e=='H' else .001
        if e in trees and trees[e].query(p)[0]<=tolerance:continue
        if any(e==old and np.linalg.norm(p-q)<=tolerance for old,q in zip(added,new)):continue
        added.append(e);new.append(p)
    return elements+added,np.vstack([xyz,np.asarray(new).reshape(-1,3)]),len(added)
