"""Display palette for sampled interaction energies in the Surface workbench."""
from functools import lru_cache
@lru_cache(maxsize=1)
def energy_palette():
    from matplotlib.colors import LinearSegmentedColormap
    cmap=LinearSegmentedColormap.from_list('fglab_surface_energy',('#1b6a70','#deeac7','#b8673d'))
    cmap.set_bad('#e4e9e7')
    return cmap
