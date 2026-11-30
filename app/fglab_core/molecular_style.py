"""Scientific molecular display constants; no GUI toolkit dependencies."""
import numpy as np

MODES={'Атомы / связи':'ball_stick','Каркас':'wire','Spacefill (ВДВ)':'spacefill'}
RADII={'H':.26,'C':.37,'N':.34,'O':.33,'S':.4,'P':.4,'F':.32,'Cl':.39,'Br':.41,'I':.44}

def atom_radii(elements,mode='ball_stick',scale=1.):
    if mode=='wire':return np.zeros(len(elements))
    if mode=='spacefill':
        import gemmi
        return np.array([gemmi.Element(e).vdw_r for e in elements])
    return np.array([RADII.get(e,.38)*float(scale) for e in elements])

