"""Display editing of a rigid docking pose about the guest's geometric center."""
from dataclasses import asdict
import warnings
import numpy as np
from .docking import Pose

def keep_center(previous,proposed,molecule):
    if molecule is None:return proposed.validate()
    height=float(previous.transformed(molecule)[:,2].mean())
    centered=molecule.xyz-molecule.xyz.mean(axis=0)
    bottom=float((centered@proposed.rotation().T)[:,2].min())
    proposed.gap_a=max(0.,min(100.,height+bottom))
    return proposed.validate()

def with_rotation(previous,molecule,rotation):
    from scipy.spatial.transform import Rotation
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',UserWarning)
        angles=Rotation.from_matrix(rotation).as_euler('xyz',degrees=True)
    proposed=Pose(**asdict(previous))
    proposed.rx_deg,proposed.ry_deg,proposed.rz_deg=map(float,angles)
    return keep_center(previous,proposed,molecule)
