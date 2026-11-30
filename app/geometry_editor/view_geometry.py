"""Toolkit-independent geometry shared by Tk and Qt editor hosts."""
import numpy as np
from fglab_core.colors import PALETTE

def bond_lines(m,camera,*,hide_hydrogens=False):
    """Parallel bond cylinders in the screen-facing plane; graph stays exact."""
    lines=[]; colors=[];atoms={a.id:a for a in m.atoms if not hide_hydrogens or a.element!='H'};positions={ident:np.asarray(a.xyz) for ident,a in atoms.items()}
    neighbours={ident:[] for ident in atoms};bonds=[b for b in m.bonds if b.a in atoms and b.b in atoms]
    for b in bonds:neighbours[b.a].append(b.b);neighbours[b.b].append(b.a)
    for b in bonds:
        p,q=positions[b.a],positions[b.b]; d=q-p
        if np.linalg.norm(d)<1e-8: continue
        side=None
        for i in neighbours[b.a]:
            if i==b.b:continue
            v=positions[i]-p;candidate=v-d*(v@d)/(d@d)
            if np.linalg.norm(candidate)>1e-8:side=candidate;break
        if side is None:side=np.cross(d,np.eye(3)[np.argmin(abs(d))])
        side=side/np.linalg.norm(side)*.16
        offsets={1:[0],2:[-.5,.5],3:[-1,0,1]}[b.order]
        for off in offsets:
            a=p+off*side; z=q+off*side; middle=(a+z)*.5
            lines.extend([[a,middle],[middle,z]])
            colors.extend([PALETTE.get(atoms[b.a].element,'#a174c2'),PALETTE.get(atoms[b.b].element,'#a174c2')])
    return np.asarray(lines).reshape(-1,2,3),colors

def mass_center(m):
    import gemmi
    if not m.atoms:return np.zeros(3)
    masses=np.array([gemmi.Element(a.element).weight for a in m.atoms],float)
    return np.average(m.xyz,axis=0,weights=masses)

