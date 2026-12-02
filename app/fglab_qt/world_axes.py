"""Cartesian axes anchored in world coordinates, shared by CPU and GPU."""
import numpy as np

AXIS_COLORS=('#b73045','#08704f','#235ca5')
def layers(half_height):
    length=max(1e-6,float(half_height)*.6)
    points=np.eye(3)*length
    from matplotlib.colors import to_rgba
    lines=np.stack((np.zeros((3,3)),points),axis=1)
    return (lines,np.array([to_rgba(c) for c in AXIS_COLORS]),np.full(3,2.)),[(p,t,c) for p,t,c in zip(points,'XYZ',AXIS_COLORS)]

def merged(lines,labels,half_height):
    axes,marks=layers(half_height)
    return (tuple(np.concatenate((a,b)) for a,b in zip(lines,axes)) if lines is not None else axes),[*labels,*marks]
