"""GUI-independent signed scalar colour mapping."""
import numpy as np

def rgba(values,style,alpha):
    from matplotlib.colors import LinearSegmentedColormap
    low,high=style['minimum'],style['maximum'];v=np.asarray(values);position=np.where(v<0,.5-.5*np.clip(-v/max(-low,1e-30),0,1),.5+.5*np.clip(v/max(high,1e-30),0,1));out=LinearSegmentedColormap.from_list('surface_scalar',[style['negative'],style.get('neutral','#ffffff'),style['positive']])(position);out[...,3]=alpha;return out
