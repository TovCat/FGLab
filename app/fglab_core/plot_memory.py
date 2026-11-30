"""Account for numeric geometry as well as scalar images before cloning figures."""
import numpy as np
from matplotlib.lines import Line2D

def figure_bytes(figure):
    seen=set();total=0
    def count(value):
        nonlocal total
        if value is None:return
        a=np.asanyarray(value)
        if id(a) in seen:return
        seen.add(id(a));total+=a.nbytes
    for artist in figure.findobj():
        if isinstance(artist,Line2D):count(artist.get_xdata());count(artist.get_ydata())
        if hasattr(artist,'get_array'):count(artist.get_array())
        if hasattr(artist,'get_offsets'):count(artist.get_offsets())
        if hasattr(artist,'get_sizes'):count(artist.get_sizes())
        if hasattr(artist,'get_paths'):
            for path in artist.get_paths():count(path.vertices);count(path.codes)
    return total
